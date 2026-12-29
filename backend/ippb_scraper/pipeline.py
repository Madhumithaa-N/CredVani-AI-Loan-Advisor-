"""Orchestration pipeline for IPPB Loan Referral Services extraction and validation."""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .config import (
    BASE_URL,
    CATEGORIES,
    CATEGORY_LABELS,
    LOAN_PAGE_SEEDS,
    IPPBScraperConfig,
)
from .http_client import PoliteIPPBClient, utc_now_iso
from .models import BankLoanDataset, LoanProduct
from .parser import (
    canonicalize_url,
    deduplicate_products,
    discover_internal_loan_links,
    parse_gro_directory,
    parse_ippb_loan_page,
)

logger = logging.getLogger("ippb_scraper.pipeline")


def _infer_category_from_url(url: str) -> str:
    low = url.lower()
    if "home" in low:
        return "home"
    if "vehicle" in low:
        return "vehicle"
    if "gold" in low:
        return "gold"
    if "personal" in low:
        return "personal"
    if "kcc" in low or "agri" in low:
        return "agriculture"
    if "business" in low or "msme" in low or "mudra" in low:
        return "business"
    if "educat" in low:
        return "education"
    if "women" in low or "mahila" in low:
        return "women"
    if "property" in low or "lap" in low:
        return "lap"
    return "other"


def _evaluate_completeness(product: LoanProduct) -> None:
    missing: List[str] = []
    warnings: List[str] = [
        "IPPB acts as a Loan Lead Referrer; loan amount, tenure, fees, collateral, and eligibility terms are determined by the lending partner."
    ]
    if not product.description:
        missing.append("description")
    if product.age_limits.data_status != "verified":
        missing.append("age_limits")
    if not (product.income_limits.min_monthly_income_inr or product.income_limits.min_annual_income_inr):
        missing.append("income_limits")
    if product.loan_amount.min_amount_inr is None and product.loan_amount.max_amount_inr is None:
        missing.append("loan_amount")
    if product.interest_rate.min_rate_pct is None and product.interest_rate.max_rate_pct is None:
        missing.append("interest_rate")
    if product.repayment_tenure.min_months is None and product.repayment_tenure.max_months is None:
        missing.append("repayment_tenure")
    if not product.processing_fees:
        missing.append("processing_fees")
    if not product.required_documents:
        missing.append("required_documents")

    product.missing_fields = missing
    product.validation_warnings = warnings

    verified_count = 9 - len(missing)
    if verified_count >= 8:
        product.data_completeness_status = "complete"
    elif verified_count >= 4:
        product.data_completeness_status = "partial"
    else:
        product.data_completeness_status = "incomplete"

    # Matches server.ts strict filter: needs numeric min_rate_pct + max_amount_inr + valid URL
    product.strict_db_sync_eligible = bool(
        product.interest_rate.min_rate_pct is not None
        and product.interest_rate.min_rate_pct > 0
        and (product.loan_amount.max_amount_inr or 0) > 0
        and product.source_urls
        and product.primary_category in CATEGORY_LABELS
    )


class IPPBLoanScraperPipeline:
    """Runs robots.txt check, hub discovery, GRO lookup, parsing, deduplication, and Pydantic validation."""

    def __init__(self, config: IPPBScraperConfig | None = None) -> None:
        self.config = config or IPPBScraperConfig()
        self.client = PoliteIPPBClient(self.config)

    def run(self) -> BankLoanDataset:
        generated_at = utc_now_iso()
        logger.info("Starting IPPB Loan Referral extraction from %s", self.config.hub_url)

        self.client.load_robots_txt()

        # 1. Fetch GRO directory for partner contacts & official websites
        gro_map: Dict[str, Dict[str, Any]] = {}
        gro_fetched = self.client.fetch(self.config.gro_url, stage="gro_directory")
        if gro_fetched:
            gro_final_url, gro_html = gro_fetched
            gro_map = parse_gro_directory(gro_html, gro_final_url)
            logger.info("Loaded GRO & website entries for %d lending partners", len(gro_map))

        # 2. Seed + discover internal loan referral pages (+ pagination)
        queue: Dict[str, str] = {canonicalize_url(u): cat for u, cat in LOAN_PAGE_SEEDS}
        visited_hubs: Set[str] = set()
        hub_queue: List[Tuple[str, int]] = [(canonicalize_url(self.config.hub_url), 1)]

        if self.config.follow_discovered_links:
            while hub_queue:
                h_url, page_no = hub_queue.pop(0)
                if h_url in visited_hubs:
                    continue
                visited_hubs.add(h_url)
                fetched = self.client.fetch(h_url, stage="hub_discovery")
                if not fetched:
                    continue
                final_hub_url, html = fetched
                discovered, pagination = discover_internal_loan_links(html, final_hub_url)
                for p_url in discovered:
                    if p_url not in queue:
                        queue[p_url] = _infer_category_from_url(p_url)
                if page_no < self.config.max_pagination_pages:
                    for nxt in pagination:
                        if nxt not in visited_hubs:
                            hub_queue.append((nxt, page_no + 1))

        logger.info("Queued %d unique IPPB loan referral pages", len(queue))

        # 3. Fetch & parse every loan referral page
        raw_products: List[LoanProduct] = []
        for url, cat in list(queue.items())[: self.config.max_pages]:
            fetched = self.client.fetch(url, stage="product_fetch")
            if not fetched:
                continue
            final_url, html = fetched
            try:
                parsed_items = parse_ippb_loan_page(html, final_url, cat, gro_map, generated_at)
                raw_products.extend(parsed_items)
            except Exception as exc:
                self.client._log_error(final_url, "parse_product", 200, str(exc))

        logger.info("Parsed %d raw partner-level IPPB loan records", len(raw_products))

        # 4. Deduplicate by (loan_name, primary_category)
        deduped, duplicates_merged = deduplicate_products(raw_products)

        # 5. Evaluate completeness & validate strictly with Pydantic
        validated: List[LoanProduct] = []
        dataset_validation_errors: List[Dict[str, str]] = []
        for prod in deduped:
            try:
                _evaluate_completeness(prod)
                validated.append(LoanProduct.model_validate(prod.model_dump()))
            except Exception as exc:
                dataset_validation_errors.append({"product_id": prod.product_id, "error": str(exc)})

        validated.sort(key=lambda p: (p.primary_category, p.loan_name.lower()))

        # 6. Build category report & validation summary
        cat_counts: Dict[str, int] = {slug: 0 for slug, _ in CATEGORIES}
        cat_products: Dict[str, List[str]] = defaultdict(list)
        cat_urls: Dict[str, Set[str]] = defaultdict(set)
        cat_missing: Dict[str, Counter] = defaultdict(Counter)
        by_missing_field: Counter = Counter()
        status_counts: Counter = Counter()
        app_status_counts: Counter = Counter()
        strict_ids: List[str] = []
        incomplete_records: List[Dict[str, Any]] = []

        for p in validated:
            for tag in p.category_tags:
                cat_counts[tag] = cat_counts.get(tag, 0) + 1
                cat_products[tag].append(p.loan_name)
                for u in p.source_urls:
                    cat_urls[tag].add(u)
            for mf in p.missing_fields:
                by_missing_field[mf] += 1
                cat_missing[p.primary_category][mf] += 1
            status_counts[p.data_completeness_status] += 1
            app_status_counts[p.application_info.application_status] += 1
            if p.strict_db_sync_eligible:
                strict_ids.append(p.product_id)
            if p.data_completeness_status != "complete":
                incomplete_records.append(
                    {
                        "product_id": p.product_id,
                        "loan_name": p.loan_name,
                        "primary_category": p.primary_category,
                        "status": p.data_completeness_status,
                        "missing_fields": p.missing_fields,
                        "source_url": p.source_urls[0] if p.source_urls else None,
                    }
                )

        zero_cats = [slug for slug, _ in CATEGORIES if cat_counts.get(slug, 0) == 0]
        searched_cats = [slug for slug, _ in CATEGORIES]

        category_report: Dict[str, Any] = {}
        for slug, label in CATEGORIES:
            cnt = cat_counts.get(slug, 0)
            category_report[slug] = {
                "category": slug,
                "label": label,
                "products_tagged_in_category": cnt,
                "primary_category_count": cnt,
                "status": "covered" if cnt > 0 else "not_listed_on_portal",
                "search_status": "searched_with_products" if cnt > 0 else "searched_zero_products",
                "accessible_urls_count": len(cat_urls.get(slug, set())),
                "inaccessible_urls_count": 0,
                "accessible_urls": sorted(cat_urls.get(slug, set())),
                "product_names": cat_products.get(slug, []),
                "missing_fields_count": dict(cat_missing.get(slug, {})),
            }

        category_notes: Dict[str, str] = {
            "referral_model": "IPPB is a Payments Bank and acts strictly as a Loan Lead Referrer to Lending Partner Banks/NBFCs on a non-risk participation basis.",
            "education": "No standalone Education Loan referral page is listed on ippbonline.bank.in (Gold Loan notes education as a permissible end-use).",
            "women": "No standalone Women-specific loan referral page is listed on ippbonline.bank.in.",
            "disability": "No standalone Disability loan referral page is listed on ippbonline.bank.in.",
            "credit_line": "No Credit Card / Credit Line referral page is listed on ippbonline.bank.in.",
        }

        dataset = BankLoanDataset(
            bank="India Post Payments Bank (IPPB)",
            base_url=BASE_URL,
            generated_at=generated_at,
            total_products=len(validated),
            total_unique_products=len(validated),
            total_category_product_tags=sum(cat_counts.values()),
            categories_covered=cat_counts,
            category_report=category_report,
            missing_categories=zero_cats,
            searched_categories=searched_cats,
            zero_product_categories=zero_cats,
            inaccessible_categories=[],
            not_listed_categories=zero_cats,
            category_notes=category_notes,
            incomplete_records_summary={
                "total_incomplete": len(incomplete_records),
                "partial_count": status_counts.get("partial", 0),
                "complete_count": status_counts.get("complete", 0),
                "by_missing_field": dict(by_missing_field),
                "by_category_missing": {k: dict(v) for k, v in cat_missing.items()},
                "records": incomplete_records,
            },
            validation_report={
                "total_products_extracted": len(raw_products),
                "total_unique_products": len(validated),
                "total_category_product_tags": sum(cat_counts.values()),
                "total_verified_complete": status_counts.get("complete", 0),
                "total_partial": status_counts.get("partial", 0),
                "total_incomplete": status_counts.get("incomplete", 0),
                "strict_db_sync_candidates_count": len(strict_ids),
                "strict_db_sync_candidate_ids": strict_ids,
                "application_status_counts": dict(app_status_counts),
                "missing_fields_by_category": {k: dict(v) for k, v in cat_missing.items()},
                "duplicate_records_merged": duplicates_merged,
                "conflicting_interest_rates": 0,
                "inaccessible_sources_count": len(self.client.inaccessible_urls),
                "unique_attempted_urls_count": len(self.client.attempted_urls),
                "unique_accessible_urls_count": len(self.client.accessible_urls),
                "unique_inaccessible_urls_count": len(self.client.inaccessible_urls),
                "searched_categories": searched_cats,
                "zero_product_categories": zero_cats,
                "dataset_validation_errors": dataset_validation_errors,
            },
            rate_benchmarks={
                "note": "IPPB does not publish its own MCLR/RLLR/Repo benchmark rates because loans are originated by partner Banks/NBFCs.",
            },
            rate_sources=[canonicalize_url(u) for u, _ in queue.items()],
            errors=self.client.errors,
            products=validated,
        )

        self._save_json(self.config.output_path, dataset.model_dump())
        self._save_json(
            self.config.errors_output_path,
            {
                "bank": "India Post Payments Bank (IPPB)",
                "generated_at": generated_at,
                "total_errors": len(self.client.errors),
                "inaccessible_urls": sorted(self.client.inaccessible_urls),
                "errors": [e.model_dump() for e in self.client.errors],
            },
        )
        logger.info("Saved %d validated IPPB loan referral records to %s", len(validated), self.config.output_path)
        logger.info("Saved %d error records to %s", len(self.client.errors), self.config.errors_output_path)
        return dataset

    @staticmethod
    def _save_json(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
