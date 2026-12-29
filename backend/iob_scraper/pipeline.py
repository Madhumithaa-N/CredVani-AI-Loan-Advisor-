"""End-to-end orchestration pipeline for extracting, validating, and saving IOB loan products."""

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
    DIRECTORY_ONLY_SLUGS,
    HUB_SEED_URLS,
    PRODUCT_SEED_URLS,
    RATE_SCHEDULE_URLS,
    IOBScraperConfig,
)
from .http_client import PoliteHttpClient, utc_now_iso
from .models import BankLoanDataset, LoanProduct
from .normalizer import deduplicate_products
from .parser import (
    canonicalize_url,
    discover_internal_links,
    enrich_product_with_rate_schedule,
    parse_benchmark_rates,
    parse_lending_interest_rate_schedule,
    parse_loan_product_page,
    url_slug,
)

logger = logging.getLogger("iob_scraper.pipeline")

CORE_REQUIRED_FIELDS = (
    "description",
    "eligibility_criteria",
    "age_limits",
    "income_limits",
    "loan_amount",
    "interest_rate",
    "repayment_tenure",
    "processing_fees",
    "required_documents",
)


def _evaluate_completeness(product: LoanProduct) -> None:
    missing: List[str] = []
    warnings: List[str] = []

    if not product.description:
        missing.append("description")
    if not product.eligibility_criteria:
        missing.append("eligibility_criteria")
    if product.age_limits.data_status != "verified":
        missing.append("age_limits")
    if not (product.income_limits.min_monthly_income_inr or product.income_limits.min_annual_income_inr or product.income_limits.max_annual_income_inr):
        missing.append("income_limits")
    if product.loan_amount.min_amount_inr is None and product.loan_amount.max_amount_inr is None and not product.loan_amount.no_upper_limit:
        missing.append("loan_amount")
    if product.interest_rate.min_rate_pct is None:
        missing.append("interest_rate")
    if product.repayment_tenure.min_months is None and product.repayment_tenure.max_months is None:
        missing.append("repayment_tenure")
    if not product.processing_fees:
        missing.append("processing_fees")
    if not product.required_documents:
        missing.append("required_documents")

    if product.is_js_rendered:
        warnings.append("Page appears JS-rendered; verify dynamically loaded terms manually.")
    if product.interest_rate.conflicts:
        warnings.append("Rate difference resolved between product page and official rate schedule.")

    product.missing_fields = missing
    product.validation_warnings = warnings

    verified_count = len(CORE_REQUIRED_FIELDS) - len(missing)
    if verified_count >= 8:
        product.data_completeness_status = "complete"
    elif verified_count >= 4:
        product.data_completeness_status = "partial"
    else:
        product.data_completeness_status = "incomplete"

    # Strict CredVaniAI DB sync eligibility matches server.ts requirements
    product.strict_db_sync_eligible = bool(
        product.interest_rate.min_rate_pct is not None
        and product.interest_rate.min_rate_pct > 0
        and (product.loan_amount.max_amount_inr or 0) > 0
        and product.source_urls
        and product.primary_category in CATEGORY_LABELS
    )


class IOBLoanScraperPipeline:
    """Runs respectful discovery, extraction, normalization, Pydantic validation, and JSON export."""

    def __init__(self, config: IOBScraperConfig | None = None) -> None:
        self.config = config or IOBScraperConfig()
        self.client = PoliteHttpClient(self.config)

    def run(self) -> BankLoanDataset:
        generated_at = utc_now_iso()
        logger.info("Starting IOB Loan Data Extraction against %s", self.config.base_url)

        # 1. Load robots.txt
        self.client.load_robots_txt()

        # 2. Fetch official benchmark & lending rate schedules
        benchmarks: Dict[str, Any] = {}
        schedule_entries: List[Dict[str, Any]] = []
        rate_sources: List[str] = []

        for rate_url in RATE_SCHEDULE_URLS:
            fetched = self.client.fetch(rate_url, stage="rate_schedule")
            if not fetched:
                continue
            final_url, html = fetched
            rate_sources.append(final_url)
            if "lending-rates-mclr" in final_url.lower():
                benchmarks = parse_benchmark_rates(html, final_url)
            else:
                entries, eff_date = parse_lending_interest_rate_schedule(html, final_url, benchmarks)
                schedule_entries.extend(entries)
                if eff_date and not benchmarks.get("effective_date"):
                    benchmarks["effective_date"] = eff_date

        logger.info("Loaded %d official rate schedule blocks; RLLR=%s, 1Y MCLR=%s", len(schedule_entries), benchmarks.get("rllr_pct"), benchmarks.get("mclr_1yr_pct"))

        # 3. Seed candidate product URLs & crawl hub pages (+ pagination)
        candidate_queue: Dict[str, str] = {}
        for url, cat in PRODUCT_SEED_URLS:
            candidate_queue[canonicalize_url(url)] = cat

        visited_hubs: Set[str] = set()
        hub_queue: List[Tuple[str, str, int]] = [(canonicalize_url(u), c, 1) for u, c in HUB_SEED_URLS]

        if self.config.follow_discovered_links:
            while hub_queue:
                hub_url, hub_cat, page_num = hub_queue.pop(0)
                if hub_url in visited_hubs:
                    continue
                visited_hubs.add(hub_url)

                fetched = self.client.fetch(hub_url, stage="hub_discovery")
                if not fetched:
                    continue
                final_url, html = fetched
                discovered_products, pagination_urls = discover_internal_links(html, final_url)

                for p_url in discovered_products:
                    if p_url not in candidate_queue:
                        candidate_queue[p_url] = hub_cat

                if page_num < self.config.max_pagination_pages:
                    for next_url in pagination_urls:
                        if next_url not in visited_hubs:
                            hub_queue.append((next_url, hub_cat, page_num + 1))

        logger.info("Discovered %d unique candidate IOB loan URLs", len(candidate_queue))

        # 4. Fetch & parse every loan product page (respecting max_pages cap)
        raw_products: List[LoanProduct] = []
        processed_urls: Set[str] = set()

        for url, seed_cat in list(candidate_queue.items())[: self.config.max_pages]:
            if url in processed_urls:
                continue
            processed_urls.add(url)

            slug = url_slug(url)
            if slug in DIRECTORY_ONLY_SLUGS:
                continue

            fetched = self.client.fetch(url, stage="product_fetch")
            if not fetched:
                continue
            final_url, html = fetched
            processed_urls.add(canonicalize_url(final_url))

            try:
                product = parse_loan_product_page(html, final_url, seed_cat, benchmarks, generated_at)
            except Exception as exc:
                self.client._log_error(final_url, "parse_product", 200, str(exc))
                continue

            if not product:
                continue

            # 5. Enrich with official rate schedules
            enrich_product_with_rate_schedule(product, schedule_entries, benchmarks)
            raw_products.append(product)

        logger.info("Parsed %d raw IOB loan records before deduplication", len(raw_products))

        # 6. Deduplicate by (loan_name, primary_category)
        deduped_products, duplicates_merged = deduplicate_products(raw_products)

        # 7. Evaluate completeness & re-validate each record strictly through Pydantic
        validated_products: List[LoanProduct] = []
        dataset_validation_errors: List[Dict[str, str]] = []
        for prod in deduped_products:
            try:
                _evaluate_completeness(prod)
                validated = LoanProduct.model_validate(prod.model_dump())
                validated_products.append(validated)
            except Exception as exc:
                dataset_validation_errors.append({"product_id": prod.product_id, "error": str(exc)})

        validated_products.sort(key=lambda p: (p.primary_category, p.loan_name.lower()))

        # 8. Build category coverage, incomplete summary, and validation report matching CredVaniAI schema
        cat_counts: Dict[str, int] = {slug: 0 for slug, _ in CATEGORIES}
        primary_counts: Dict[str, int] = {slug: 0 for slug, _ in CATEGORIES}
        cat_products: Dict[str, List[str]] = defaultdict(list)
        cat_missing: Dict[str, Counter] = defaultdict(Counter)
        cat_urls: Dict[str, Set[str]] = defaultdict(set)

        by_missing_field: Counter = Counter()
        incomplete_records: List[Dict[str, Any]] = []
        status_counts: Counter = Counter()
        app_status_counts: Counter = Counter()
        strict_ids: List[str] = []
        conflicts_total = 0

        for p in validated_products:
            primary_counts[p.primary_category] = primary_counts.get(p.primary_category, 0) + 1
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
            conflicts_total += len(p.interest_rate.conflicts)

        category_report: Dict[str, Any] = {}
        zero_cats: List[str] = []
        searched_cats = [slug for slug, _ in CATEGORIES]
        for slug, label in CATEGORIES:
            tagged = cat_counts.get(slug, 0)
            if tagged == 0:
                zero_cats.append(slug)
            category_report[slug] = {
                "category": slug,
                "label": label,
                "products_tagged_in_category": tagged,
                "primary_category_count": primary_counts.get(slug, 0),
                "status": "covered" if tagged > 0 else "not_listed_on_portal",
                "search_status": "searched_with_products" if tagged > 0 else "searched_zero_products",
                "accessible_urls_count": len(cat_urls.get(slug, set())),
                "inaccessible_urls_count": 0,
                "accessible_urls": sorted(cat_urls.get(slug, set())),
                "product_names": cat_products.get(slug, []),
                "missing_fields_count": dict(cat_missing.get(slug, {})),
            }

        category_notes: Dict[str, str] = {}
        if "disability" in zero_cats:
            category_notes["disability"] = "No dedicated standalone loan page for persons with disabilities was published on iob.bank.in/en/ during this crawl; verify government-linked schemes at branch."

        dataset = BankLoanDataset(
            bank="Indian Overseas Bank",
            base_url=BASE_URL,
            generated_at=generated_at,
            total_products=len(validated_products),
            total_unique_products=len(validated_products),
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
                "total_unique_products": len(validated_products),
                "total_category_product_tags": sum(cat_counts.values()),
                "total_verified_complete": status_counts.get("complete", 0),
                "total_partial": status_counts.get("partial", 0),
                "total_incomplete": status_counts.get("incomplete", 0),
                "strict_db_sync_candidates_count": len(strict_ids),
                "strict_db_sync_candidate_ids": strict_ids,
                "application_status_counts": dict(app_status_counts),
                "missing_fields_by_category": {k: dict(v) for k, v in cat_missing.items()},
                "duplicate_records_merged": duplicates_merged,
                "conflicting_interest_rates": conflicts_total,
                "inaccessible_sources_count": len(self.client.inaccessible_urls),
                "unique_attempted_urls_count": len(self.client.attempted_urls),
                "unique_accessible_urls_count": len(self.client.accessible_urls),
                "unique_inaccessible_urls_count": len(self.client.inaccessible_urls),
                "searched_categories": searched_cats,
                "zero_product_categories": zero_cats,
                "dataset_validation_errors": dataset_validation_errors,
            },
            rate_benchmarks=benchmarks,
            rate_sources=rate_sources,
            errors=self.client.errors,
            products=validated_products,
        )

        # 9. Persist validated dataset and separate error log
        self._save_json(self.config.output_path, dataset.model_dump())
        self._save_json(
            self.config.errors_output_path,
            {
                "bank": "Indian Overseas Bank",
                "generated_at": generated_at,
                "total_errors": len(self.client.errors),
                "inaccessible_urls": sorted(self.client.inaccessible_urls),
                "errors": [e.model_dump() for e in self.client.errors],
            },
        )
        logger.info("Saved %d validated IOB products to %s", len(validated_products), self.config.output_path)
        logger.info("Saved %d error records to %s", len(self.client.errors), self.config.errors_output_path)
        return dataset

    @staticmethod
    def _save_json(path: Path, payload: Dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
