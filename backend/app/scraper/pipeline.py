"""End-to-end Canara Bank scraping pipeline covering all 11 CredVaniAI loan categories."""

from __future__ import annotations

import hashlib
import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.scraper.config import (
    CANARA_BASE_URL,
    CATEGORY_LABELS,
    CHARGE_PAGE_URLS,
    CREDVANIAI_CATEGORIES,
    CURATED_SEEDS,
    DISCOVERY_INDEX_URLS,
    GLOBAL_BOILERPLATE_PATTERNS,
    RATE_PAGE_URLS,
    SITEMAP_URL,
    SeedSource,
    URL_CATEGORY_KEYWORDS,
)
from app.scraper.dedup import canonicalize_url, merge_duplicate_products_with_stats
from app.scraper.html_parser import (
    parse_age_limits,
    parse_canara_product_html,
    parse_income_limits,
    parse_interest_from_lines,
    parse_loan_amount,
    parse_repayment_tenure,
)
from app.scraper.http_client import CanaraHttpClient, is_allowed_host
from app.scraper.models import (
    CategoryReportEntry,
    IncompleteRecordEntry,
    IncompleteRecordsSummary,
    LoanProductRecord,
    ScrapeErrorRecord,
    ScraperOutput,
    ValidationReport,
    utc_now_iso,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.rate_extractor import CanaraRateRegistry, build_rate_registry, match_rate_for_product
from app.scraper.validator import (
    record_rate_conflict_if_any,
    validate_loan_record,
    validate_scraper_output,
)

logger = logging.getLogger(__name__)

SHARED_RATE_AND_CHARGE_URLS = {
    canonicalize_url(u)
    for u in list(RATE_PAGE_URLS.values()) + list(CHARGE_PAGE_URLS.values())
}


def classify_url_categories(url: str) -> List[str]:
    lower = url.lower()
    return [
        cat
        for cat, keywords in URL_CATEGORY_KEYWORDS.items()
        if any(kw in lower for kw in keywords)
    ]


class CanaraBankScraper:
    """Modular BeautifulSoup + PDF scraper for Canara Bank official loan products."""

    def __init__(
        self,
        client: Optional[CanaraHttpClient] = None,
        categories_filter: Optional[Sequence[str]] = None,
        discover_from_sitemap: bool = True,
        fetch_product_pdfs: bool = True,
        skip_urls: Optional[Sequence[str]] = None,
        rate_registry: Optional[CanaraRateRegistry] = None,
    ) -> None:
        self.client = client or CanaraHttpClient()
        self.categories_filter = set(categories_filter) if categories_filter else None
        self.discover_from_sitemap = discover_from_sitemap
        self.fetch_product_pdfs = fetch_product_pdfs
        self.skip_urls = {canonicalize_url(u) for u in skip_urls} if skip_urls else set()
        self.rate_registry = rate_registry
        self.errors: List[Dict[str, Any]] = []
        self._pdf_text_cache: Dict[str, Tuple[str, Optional[str]]] = {}

    def discover_sources(self) -> List[SeedSource]:
        """Combine curated seeds with dynamic URL discovery from sitemap.xml and scheme index pages."""
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]] = {}

        curated_canon_urls = {canonicalize_url(s.url) for s in CURATED_SEEDS}
        non_product_hub_urls = (
            {canonicalize_url(u) for u in DISCOVERY_INDEX_URLS}
            | {canonicalize_url(u) for u in RATE_PAGE_URLS.values()}
            | {canonicalize_url(u) for u in CHARGE_PAGE_URLS.values()}
        ) - curated_canon_urls

        for seed in CURATED_SEEDS:
            canon = canonicalize_url(seed.url)
            cats = list(seed.categories)
            if canon in url_map:
                existing_cats, stype, ftitle = url_map[canon]
                url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or seed.fallback_title)
            else:
                url_map[canon] = (cats, seed.source_type, seed.fallback_title)

        if self.discover_from_sitemap:
            self._discover_from_sitemap(url_map, non_product_hub_urls)
            self._discover_from_index_pages(url_map, non_product_hub_urls)

        # Round-robin interleave across primary categories so every category is probed early
        buckets: Dict[str, List[SeedSource]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        extra_bucket: List[SeedSource] = []
        for url, (cats, stype, ftitle) in url_map.items():
            if self.categories_filter and not (set(cats) & self.categories_filter):
                continue
            if self.skip_urls and canonicalize_url(url) in self.skip_urls:
                continue
            seed_obj = SeedSource(
                url=url,
                categories=tuple(cats),
                source_type=stype,
                fallback_title=ftitle,
            )
            primary = cats[0] if cats else ""
            if primary in buckets:
                buckets[primary].append(seed_obj)
            else:
                extra_bucket.append(seed_obj)

        seeds: List[SeedSource] = []
        max_len = max((len(v) for v in buckets.values()), default=0)
        for idx in range(max_len):
            for cat in CREDVANIAI_CATEGORIES:
                if idx < len(buckets[cat]):
                    seeds.append(buckets[cat][idx])
        seeds.extend(extra_bucket)
        return seeds

    def _discover_from_sitemap(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hub_urls: Optional[set] = None,
    ) -> None:
        res = self.client.fetch(SITEMAP_URL, allow_js_fallback=False)
        if not res.text:
            if res.error:
                self.errors.append({"url": SITEMAP_URL, "stage": "sitemap", "status_code": res.status_code, "error": res.error})
            return

        hubs = non_product_hub_urls or set()
        try:
            root = ET.fromstring(res.text)
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            for loc in root.findall(".//sm:loc", ns):
                if not loc.text:
                    continue
                canon = canonicalize_url(loc.text.strip())
                if canon in hubs or canon.rstrip("/").endswith("/credit-cards"):
                    continue
                if any(pat in canon.lower() for pat in GLOBAL_BOILERPLATE_PATTERNS):
                    continue
                cats = classify_url_categories(canon)
                if not cats:
                    continue
                if "/nri-banking/" in canon.lower() or "current-account" in canon.lower():
                    continue
                if canon in url_map:
                    existing_cats, stype, ftitle = url_map[canon]
                    url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle)
                else:
                    url_map[canon] = (cats, "html", None)
        except ET.ParseError as exc:
            self.errors.append({"url": SITEMAP_URL, "stage": "sitemap", "status_code": res.status_code, "error": f"XML parse error: {exc}"})

    def _discover_from_index_pages(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hub_urls: Optional[set] = None,
    ) -> None:
        hubs = non_product_hub_urls or set()
        for idx_url in DISCOVERY_INDEX_URLS:
            res = self.client.fetch(idx_url)
            if not res.text:
                if res.error:
                    self.errors.append({"url": idx_url, "stage": "discovery_index", "status_code": res.status_code, "error": res.error})
                continue

            soup = BeautifulSoup(res.text, "html.parser")
            for chrome in soup.select("header, nav.canara-navigation, footer, .cp-footer"):
                chrome.decompose()

            for a in soup.find_all("a", href=True):
                href = html.unescape(a["href"].strip())
                if not href or href.startswith("#") or href.lower().startswith("javascript"):
                    continue
                full = canonicalize_url(urljoin(CANARA_BASE_URL, href))
                if full in hubs or full.rstrip("/").endswith("/credit-cards"):
                    continue
                if not is_allowed_host(full):
                    continue
                if any(pat in full.lower() for pat in GLOBAL_BOILERPLATE_PATTERNS):
                    continue
                if "/nri-banking/" in full.lower() or "current-account" in full.lower() or "debit-card" in full.lower():
                    continue
                cats = classify_url_categories(full)
                if not cats:
                    continue
                is_pdf = full.lower().endswith(".pdf") or "/documents/d/" in full.lower()
                if idx_url.endswith("/download-centers") and not is_pdf:
                    continue
                if is_pdf and idx_url.endswith("/download-centers") and full not in url_map:
                    continue
                if full not in url_map:
                    label = " ".join(a.get_text(" ", strip=True).split()) or None
                    url_map[full] = (cats, "pdf" if is_pdf else "html", label)

    def _scrape_pdf_seed(self, seed: SeedSource, verified_at: str) -> Optional[LoanProductRecord]:
        res = self.client.fetch(seed.url, allow_js_fallback=False)
        if res.error or not res.raw_bytes:
            self.errors.append(
                {
                    "url": seed.url,
                    "stage": "product_pdf",
                    "status_code": res.status_code,
                    "error": res.error or "Empty PDF payload",
                }
            )
            return None

        extracted = extract_pdf_content(res.raw_bytes)
        if extracted.error and not extracted.text:
            self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": extracted.error})
            return None

        text = re.sub(r"\s+", " ", extracted.text).strip()
        title = seed.fallback_title or urlparse(seed.url).path.rsplit("/", 1)[-1].replace("-", " ").title()
        lines = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]

        elig_lines = [ln for ln in lines if re.search(r"eligib|applicant|citizen|cibil|credit score|borrower", ln, re.I)][:6]
        doc_lines = [ln for ln in lines if re.search(r"kyc|aadhaar|pan\b|passport|salary slip|itr|document|statement|title deed", ln, re.I)][:8]
        fee_lines = [ln for ln in lines if re.search(r"processing\s+(?:fee|charge)|annual\s+fee|joining\s+fee|enrol?ment\s+fee|service\s+charge", ln, re.I)][:4]
        quantum_lines = [ln for ln in lines if re.search(r"quantum|limit|maximum|minimum|lakh|crore|rs\.|₹", ln, re.I)][:6]
        repay_lines = [ln for ln in lines if re.search(r"repayment|tenure|months|years|moratorium|prepayment", ln, re.I)][:5]
        rate_lines = [ln for ln in lines if re.search(r"interest|rllr|mclr|%|p\.a\.", ln, re.I)][:5]

        pdf_digest = hashlib.sha1(seed.url.encode("utf-8")).hexdigest()[:10]
        rec = LoanProductRecord(
            product_id=f"canara-pdf-{pdf_digest}",
            loan_name=title,
            primary_category=seed.categories[0],
            category_tags=list(seed.categories),
            description=" ".join(lines[:3])[:650] if lines else None,
            loan_purpose=" ".join(lines[:2])[:400] if lines else None,
            eligibility_criteria=elig_lines or None,
            age_limits=parse_age_limits(text, source_url=res.final_url),
            income_limits=parse_income_limits(text),
            loan_amount=parse_loan_amount(quantum_lines, text),
            interest_rate=parse_interest_from_lines(rate_lines),
            repayment_tenure=parse_repayment_tenure(repay_lines),
            processing_fees=" | ".join(fee_lines)[:400] if fee_lines else None,
            special_benefits=None,
            required_documents=doc_lines or None,
            application_links=[seed.url] if "application" in title.lower() else [],
            source_urls=[res.final_url],
            source_pdfs=[res.final_url],
            field_sources={"basic_info": res.final_url},
            extraction_method=f"pdf_{extracted.parser_used}",
            published_effective_date=parse_pdf_effective_date(text),
            verified_at=verified_at,
        )
        if rec.age_limits.data_status == "verified":
            rec.field_sources["age_limits"] = res.final_url
        rec.compute_missing_fields()
        return rec

    def _enrich_product_with_pdfs_and_rates(
        self,
        record: LoanProductRecord,
        registry: CanaraRateRegistry,
        all_conflicts: List[Dict[str, Any]],
    ) -> None:
        # 1. Enrich from centralized official rate tables (RLLR / Fixed / MSME / Gold / Agri PDF)
        matched_rate = match_rate_for_product(record.loan_name, record.category_tags, registry)
        if matched_rate:
            conflict = record_rate_conflict_if_any(
                record=record,
                page_min=record.interest_rate.min_rate_pct,
                page_max=record.interest_rate.max_rate_pct,
                table_min=matched_rate.min_rate_pct,
                table_max=matched_rate.max_rate_pct,
                table_source_url=matched_rate.source_urls[0] if matched_rate.source_urls else None,
                table_eff_date=matched_rate.effective_date,
            )
            if conflict:
                all_conflicts.append(conflict)
                # Prefer latest centralized rate table cleanly while preserving conflict metadata
                record.interest_rate.min_rate_pct = matched_rate.min_rate_pct
                record.interest_rate.max_rate_pct = matched_rate.max_rate_pct
            else:
                if record.interest_rate.min_rate_pct is None:
                    record.interest_rate.min_rate_pct = matched_rate.min_rate_pct
                if record.interest_rate.max_rate_pct is None:
                    record.interest_rate.max_rate_pct = matched_rate.max_rate_pct

            if matched_rate.rate_type:
                record.interest_rate.rate_type = matched_rate.rate_type
            if not record.interest_rate.benchmark:
                record.interest_rate.benchmark = matched_rate.benchmark
            if not record.interest_rate.spread_pct:
                record.interest_rate.spread_pct = matched_rate.spread_pct
            if record.interest_rate.women_concession_pct is None:
                record.interest_rate.women_concession_pct = matched_rate.women_concession_pct
            if matched_rate.category_concessions:
                for cc in matched_rate.category_concessions:
                    if cc not in record.interest_rate.category_concessions:
                        record.interest_rate.category_concessions.append(cc)
            if not record.interest_rate.effective_date:
                record.interest_rate.effective_date = matched_rate.effective_date
            if (
                not record.interest_rate.raw_text
                or "click here" in (record.interest_rate.raw_text or "").lower()
                or "processing charge" in (record.interest_rate.raw_text or "").lower()
                or "processing fee" in (record.interest_rate.raw_text or "").lower()
            ):
                record.interest_rate.raw_text = matched_rate.raw_text
            if matched_rate.slabs and not record.interest_rate.rate_slabs:
                record.interest_rate.rate_slabs = matched_rate.slabs
            for u in matched_rate.source_urls:
                if u not in record.source_urls:
                    record.source_urls.append(u)
            if matched_rate.source_urls:
                record.field_sources["interest_rate"] = matched_rate.source_urls[0]
            if not record.published_effective_date and matched_rate.effective_date:
                record.published_effective_date = matched_rate.effective_date
            if "rate_table" not in record.extraction_method:
                record.extraction_method = f"{record.extraction_method}+rate_table"

        # 2. Credit card MITC PDF & Service Charges related to Cards enrichment (retail credit cards only, exclude KCC)
        low_name = record.loan_name.lower()
        is_retail_card = (
            "credit card" in low_name
            and "kisan" not in low_name
            and "agriculture" not in record.category_tags
        )
        if is_retail_card:
            if registry.credit_card_mitc:
                mitc = registry.credit_card_mitc
                if record.interest_rate.min_rate_pct is None:
                    record.interest_rate.min_rate_pct = mitc.get("min_rate_pct")
                if record.interest_rate.max_rate_pct is None:
                    record.interest_rate.max_rate_pct = mitc.get("max_rate_pct")
                if not record.interest_rate.raw_text and mitc.get("finance_charge_raw"):
                    record.interest_rate.raw_text = mitc["finance_charge_raw"]
                    record.field_sources.setdefault("interest_rate", RATE_PAGE_URLS["credit_card_mitc_pdf"])
                if not record.processing_fees and mitc.get("fees_raw"):
                    record.processing_fees = mitc["fees_raw"]
                    record.charges.processing_fees = mitc["fees_raw"]
                    record.field_sources.setdefault("processing_fees", RATE_PAGE_URLS["credit_card_mitc_pdf"])
                if mitc.get("interest_free_period_raw") and not record.repayment_tenure.raw_text:
                    record.repayment_tenure.raw_text = mitc["interest_free_period_raw"]
                if mitc.get("terms_raw") and not record.special_features.terms_and_conditions:
                    record.special_features.terms_and_conditions = mitc["terms_raw"]

            if registry.card_charges:
                matched_card_fee = None
                for vkey, vtext in registry.card_charges.items():
                    if vkey != "summary" and vkey in low_name:
                        matched_card_fee = vtext
                        break
                if matched_card_fee:
                    if not record.processing_fees:
                        record.processing_fees = matched_card_fee[:400]
                    record.charges.other_charges = matched_card_fee[:300]
                    record.field_sources.setdefault("processing_fees", CHARGE_PAGE_URLS["card_charges"])

        # 3. Gold Loan Service Charges enrichment
        if "gold" in record.category_tags and registry.gold_charges:
            low_name = record.loan_name.lower()
            gold_fee = None
            if "agriculture" in record.category_tags:
                gold_fee = registry.gold_charges.get("agri_gold")
            elif "swarna loan" in low_name or low_name.strip() == "swarna":
                gold_fee = registry.gold_charges.get("swarna_loan")
            elif any(k in low_name for k in ("express", "overdraft", "monthly")):
                gold_fee = registry.gold_charges.get("swarna_other") or registry.gold_charges.get("swarna_loan")
            if gold_fee:
                if not record.processing_fees:
                    record.processing_fees = gold_fee[:400]
                record.charges.processing_fees = record.charges.processing_fees or gold_fee[:400]
                record.field_sources.setdefault("processing_fees", CHARGE_PAGE_URLS["gold_charges"])
            if registry.gold_charges.get("safe_keeping") and not record.charges.other_charges:
                record.charges.other_charges = registry.gold_charges["safe_keeping"]

        # 4. Centralized Penal Charges & Branch Contact Info enrichment
        if registry.penal_charges_summary and not record.charges.penal_charges:
            record.charges.penal_charges = registry.penal_charges_summary[:300]
        if registry.credit_charges_summary and not record.charges.documentation_charges:
            m_doc_ch = re.search(
                r"documentation\s+charges?\s*[:\-–|]\s*([^|\n]{8,220})",
                registry.credit_charges_summary,
                re.I,
            )
            if m_doc_ch:
                record.charges.documentation_charges = m_doc_ch.group(0).strip()[:260]
        if registry.bank_contact_info and not record.application_info.branch_and_contact:
            record.application_info.branch_and_contact = registry.bank_contact_info

        # 5. Tag women / disability ONLY with verified evidence in official bank text or rate concessions
        combined_text = " ".join(
            [
                record.loan_name,
                record.description or "",
                record.loan_purpose or "",
                " ".join(record.eligibility_criteria or []),
                " ".join(record.special_benefits or []),
                " ".join(record.special_features.women_concessions or []),
                " ".join(record.special_features.disability_benefits or []),
                record.loan_amount.margin_requirement or "",
                record.repayment_tenure.raw_text or "",
            ]
        ).lower()

        if any(
            kw in combined_text
            for kw in (
                "women",
                "mahila",
                "stree shakti",
                "girl student",
                "women entrepreneur",
                "women borrower",
                "wshg",
                "widow",
            )
        ) or record.interest_rate.women_concession_pct is not None:
            if "women" not in record.category_tags:
                record.category_tags.append("women")

        cleaned_for_disab = re.sub(r"divyangjan\s+accessible\s+cent(?:er|re)s?", "", combined_text)
        if any(
            kw in cleaned_for_disab
            for kw in (
                "divyang",
                "differently abled",
                "differently-abled",
                "persons with disabilit",
                "person with disabilit",
                "physically handicapped",
            )
        ):
            if "disability" not in record.category_tags:
                record.category_tags.append("disability")

        # 6. Follow linked scheme PDFs to fill missing or partial age/income/documents/charges without inventing data
        if self.fetch_product_pdfs and record.source_pdfs:
            for pdf_url in record.source_pdfs[:2]:
                if pdf_url in self._pdf_text_cache:
                    final_pdf_url, pdf_text = self._pdf_text_cache[pdf_url]
                else:
                    pdf_res = self.client.fetch(pdf_url, allow_js_fallback=False)
                    if not pdf_res.is_pdf or not pdf_res.raw_bytes:
                        self._pdf_text_cache[pdf_url] = (pdf_url, None)
                        continue
                    extracted = extract_pdf_content(pdf_res.raw_bytes)
                    final_pdf_url = pdf_res.final_url
                    pdf_text = extracted.text or None
                    self._pdf_text_cache[pdf_url] = (final_pdf_url, pdf_text)

                if pdf_text:
                    if not record.published_effective_date:
                        record.published_effective_date = parse_pdf_effective_date(pdf_text)
                    if "pdf" not in record.extraction_method:
                        record.extraction_method = f"{record.extraction_method}+pdf"

                    parsed_age = parse_age_limits(pdf_text, source_url=final_pdf_url)
                    if parsed_age.data_status == "verified":
                        if record.age_limits.data_status != "verified":
                            record.age_limits = parsed_age
                            record.field_sources["age_limits"] = final_pdf_url
                        else:
                            if record.age_limits.min_age_years is None and parsed_age.min_age_years is not None:
                                record.age_limits.min_age_years = parsed_age.min_age_years
                            if record.age_limits.max_age_years is None and parsed_age.max_age_years is not None:
                                record.age_limits.max_age_years = parsed_age.max_age_years
                            if record.age_limits.age_at_loan_maturity is None and parsed_age.age_at_loan_maturity is not None:
                                record.age_limits.age_at_loan_maturity = parsed_age.age_at_loan_maturity
                            if parsed_age.category_age_conditions:
                                seen_conds = {
                                    (c.get("applicant_category"), c.get("condition_text"))
                                    for c in record.age_limits.category_age_conditions
                                }
                                for cond in parsed_age.category_age_conditions:
                                    k = (cond.get("applicant_category"), cond.get("condition_text"))
                                    if k not in seen_conds:
                                        seen_conds.add(k)
                                        record.age_limits.category_age_conditions.append(cond)
                            record.field_sources.setdefault("age_limits", final_pdf_url)

                    if not record.income_limits.raw_text:
                        parsed_inc = parse_income_limits(pdf_text)
                        if parsed_inc.raw_text:
                            record.income_limits = parsed_inc
                            record.field_sources.setdefault("income_limits", final_pdf_url)

        record.compute_missing_fields()

    @staticmethod
    def _is_transient_waf_error(status_code: Optional[int], error_msg: Optional[str]) -> bool:
        if status_code in {0, 429, 500, 502, 503, 504}:
            return True
        if error_msg and "captcha" in error_msg.lower():
            return True
        return False

    def run(self) -> ScraperOutput:
        verified_at = utc_now_iso()
        self.errors = []
        self._pdf_text_cache = {}
        all_conflicts: List[Dict[str, Any]] = []

        registry = self.rate_registry or build_rate_registry(self.client, self.errors)
        seeds = self.discover_sources()

        attempted_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        accessible_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        inaccessible_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}

        for seed in seeds:
            for c in seed.categories:
                if c in attempted_urls_by_cat and seed.url not in attempted_urls_by_cat[c]:
                    attempted_urls_by_cat[c].append(seed.url)

        raw_records: List[LoanProductRecord] = []
        transient_retry_seeds: List[SeedSource] = []

        def _process_seed(seed: SeedSource, allow_defer_retry: bool) -> None:
            if seed.source_type == "pdf":
                err_before = len(self.errors)
                pdf_rec = self._scrape_pdf_seed(seed, verified_at)
                if pdf_rec:
                    self._enrich_product_with_pdfs_and_rates(pdf_rec, registry, all_conflicts)
                    raw_records.append(pdf_rec)
                    for c in set(seed.categories) | set(pdf_rec.category_tags):
                        if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                            accessible_urls_by_cat[c].append(seed.url)
                elif len(self.errors) > err_before:
                    last_err = self.errors[-1]
                    if allow_defer_retry and self._is_transient_waf_error(last_err.get("status_code"), last_err.get("error")):
                        self.errors.pop()
                        transient_retry_seeds.append(seed)
                    else:
                        for c in seed.categories:
                            if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                                inaccessible_urls_by_cat[c].append(seed.url)
                return

            res = self.client.fetch(seed.url, allow_js_fallback=True)
            if res.error or not res.text:
                if res.is_pdf and res.raw_bytes:
                    pdf_seed = SeedSource(url=res.final_url, categories=seed.categories, source_type="pdf", fallback_title=seed.fallback_title)
                    pdf_rec = self._scrape_pdf_seed(pdf_seed, verified_at)
                    if pdf_rec:
                        self._enrich_product_with_pdfs_and_rates(pdf_rec, registry, all_conflicts)
                        raw_records.append(pdf_rec)
                        for c in set(seed.categories) | set(pdf_rec.category_tags):
                            if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                                accessible_urls_by_cat[c].append(seed.url)
                        return
                if allow_defer_retry and self._is_transient_waf_error(res.status_code, res.error):
                    transient_retry_seeds.append(seed)
                    return
                self.errors.append(
                    {
                        "url": seed.url,
                        "stage": "product_html",
                        "status_code": res.status_code,
                        "error": res.error or "Empty HTML response",
                    }
                )
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            rec = parse_canara_product_html(
                html=res.text,
                url=res.final_url,
                categories=list(seed.categories),
                verified_at=verified_at,
                is_js_rendered=res.is_js_rendered,
                fallback_title=seed.fallback_title,
            )
            has_core_content = any(
                [
                    bool(rec.description),
                    bool(rec.eligibility_criteria),
                    bool(rec.loan_amount.raw_text or rec.loan_amount.max_amount_inr or rec.loan_amount.no_upper_limit),
                    bool(rec.repayment_tenure.raw_text or rec.repayment_tenure.max_months),
                    bool(rec.required_documents),
                ]
            )
            if not has_core_content:
                if allow_defer_retry:
                    transient_retry_seeds.append(seed)
                    return
                self.errors.append(
                    {
                        "url": seed.url,
                        "stage": "product_html",
                        "status_code": res.status_code,
                        "error": "HTML page returned without product/portlet content (empty shell)",
                    }
                )
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            self._enrich_product_with_pdfs_and_rates(rec, registry, all_conflicts)
            raw_records.append(rec)
            for c in set(seed.categories) | set(rec.category_tags):
                if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                    accessible_urls_by_cat[c].append(seed.url)

        consecutive_waf = 0
        for seed in seeds:
            before_retry_len = len(transient_retry_seeds)
            _process_seed(seed, allow_defer_retry=True)
            if len(transient_retry_seeds) > before_retry_len:
                consecutive_waf += 1
                if consecutive_waf >= 3:
                    self.client.rewarm_session(cooldown_seconds=2.5)
                    consecutive_waf = 0
            else:
                consecutive_waf = 0

        # Second-pass polite WAF recovery after cooling off and resetting session cookies
        # Prioritize categories with 0 accessible URLs so no category is missed due to transient throttling
        if transient_retry_seeds:
            priority_retries = [
                s for s in transient_retry_seeds
                if any(not accessible_urls_by_cat.get(c) for c in s.categories)
            ]
            other_retries = [
                s for s in transient_retry_seeds
                if s not in priority_retries
            ]
            ordered_retries = priority_retries + other_retries[:25]
            self.client.rewarm_session(cooldown_seconds=3.5)
            for idx_r, retry_seed in enumerate(ordered_retries):
                if idx_r > 0 and idx_r % 12 == 0:
                    self.client.rewarm_session(cooldown_seconds=2.0)
                _process_seed(retry_seed, allow_defer_retry=False)
            for skipped_seed in other_retries[25:]:
                self.errors.append(
                    {
                        "url": skipped_seed.url,
                        "stage": "product_html",
                        "status_code": 200,
                        "error": "WAF reCAPTCHA challenge deferred beyond retry budget",
                    }
                )
                for c in skipped_seed.categories:
                    if c in inaccessible_urls_by_cat and skipped_seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(skipped_seed.url)

        deduped, duplicates_merged = merge_duplicate_products_with_stats(raw_records)
        return _assemble_scraper_output(
            verified_at=verified_at,
            deduped=deduped,
            duplicates_merged=duplicates_merged,
            attempted_urls_by_cat=attempted_urls_by_cat,
            accessible_urls_by_cat=accessible_urls_by_cat,
            inaccessible_urls_by_cat=inaccessible_urls_by_cat,
            errors=self.errors,
            rate_benchmarks={
                "rllr_pct": registry.rllr_pct,
                "rllr_effective_date": registry.rllr_effective_date,
                "one_yr_mclr_pct": registry.one_yr_mclr_pct,
                "mclr_effective_date": registry.mclr_effective_date,
                "agri_kcc_upto_3lakh_pct": registry.agri_rates.get("kcc_upto_3lakh_pct"),
                "agri_effective_date": registry.agri_rates.get("effective_date"),
            },
            rate_sources=list(dict.fromkeys(registry.rate_sources)),
            all_conflicts=all_conflicts,
            categories_filter=self.categories_filter,
        )


def _assemble_scraper_output(
    *,
    verified_at: str,
    deduped: List[LoanProductRecord],
    duplicates_merged: int,
    attempted_urls_by_cat: Dict[str, List[str]],
    accessible_urls_by_cat: Dict[str, List[str]],
    inaccessible_urls_by_cat: Dict[str, List[str]],
    errors: List[Dict[str, Any]],
    rate_benchmarks: Dict[str, Any],
    rate_sources: List[str],
    all_conflicts: List[Dict[str, Any]],
    categories_filter: Optional[set] = None,
    attempted_count_overrides: Optional[Dict[str, int]] = None,
    accessible_count_overrides: Optional[Dict[str, int]] = None,
    bank_label: str = "Canara Bank",
    base_url: str = CANARA_BASE_URL,
    shared_rate_charge_urls: Optional[set] = None,
    canonicalize_fn: Callable[[str], str] = canonicalize_url,
    allowed_hosts: Optional[FrozenSet[str]] = None,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
    not_listed_categories: Optional[FrozenSet[str]] = None,
    category_notes_overrides: Optional[Dict[str, str]] = None,
) -> ScraperOutput:
    resolved_shared_urls = (
        shared_rate_charge_urls if shared_rate_charge_urls is not None else SHARED_RATE_AND_CHARGE_URLS
    )
    resolved_not_listed = not_listed_categories or frozenset()
    invalid_app_links_report: List[Dict[str, str]] = []
    for prod in deduped:
        validate_loan_record(prod, allowed_hosts=allowed_hosts, allowed_suffixes=allowed_suffixes)
        for inv in prod.application_info.invalid_application_links:
            entry = {"product_id": prod.product_id, "loan_name": prod.loan_name, **inv}
            invalid_app_links_report.append(entry)

    categories_covered: Dict[str, int] = {cat: 0 for cat in CREDVANIAI_CATEGORIES}
    primary_counts: Dict[str, int] = {cat: 0 for cat in CREDVANIAI_CATEGORIES}
    cat_products: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
    missing_by_cat: Dict[str, Dict[str, int]] = {cat: {} for cat in CREDVANIAI_CATEGORIES}

    for prod in deduped:
        if prod.primary_category in primary_counts:
            primary_counts[prod.primary_category] += 1
        for tag in prod.category_tags:
            if tag in categories_covered:
                categories_covered[tag] += 1
                cat_products[tag].append(prod.loan_name)
                for mf in prod.missing_fields:
                    missing_by_cat[tag][mf] = missing_by_cat[tag].get(mf, 0) + 1

    category_notes: Dict[str, str] = {}
    if bank_label == "Canara Bank":
        disability_accessible = (
            len(accessible_urls_by_cat.get("disability", [])) > 0
            or (accessible_count_overrides or {}).get("disability", 0) > 0
        )
        if categories_covered.get("disability", 0) > 0:
            category_notes["disability"] = (
                "Includes official Canara Bank loan schemes with verified special-category / "
                "differently-abled provisions on official scheme pages. Standalone NHFDC Divyangjan "
                "loan schemes are not published as separate product pages on canarabank.bank.in."
            )
        elif disability_accessible:
            category_notes["disability"] = (
                "Searched official Canara Bank scheme pages/indexes; no standalone disability-only "
                "loan product page was found on canarabank.bank.in."
            )
        else:
            category_notes["disability"] = (
                "Category URLs/sources could not be accessed cleanly during crawl (see errors/inaccessible_categories)."
            )
    if category_notes_overrides:
        category_notes.update(category_notes_overrides)

    category_report: Dict[str, CategoryReportEntry] = {}
    missing_categories: List[str] = []
    searched_categories: List[str] = []
    zero_product_categories: List[str] = []
    inaccessible_categories: List[str] = []
    not_listed_categories_out: List[str] = []

    for cat in CREDVANIAI_CATEGORIES:
        cnt = categories_covered.get(cat, 0)
        pcnt = primary_counts.get(cat, 0)

        acc_list: List[str] = []
        seen_acc = set()
        for au in accessible_urls_by_cat.get(cat, []):
            cau = canonicalize_fn(au)
            if cau in resolved_shared_urls or cau in seen_acc:
                continue
            seen_acc.add(cau)
            acc_list.append(cau)

        inacc_list: List[str] = []
        seen_inacc = set()
        for iu in inaccessible_urls_by_cat.get(cat, []):
            ciu = canonicalize_fn(iu)
            if ciu in seen_acc or ciu in seen_inacc:
                continue
            seen_inacc.add(ciu)
            inacc_list.append(iu)

        accessible = len(acc_list)
        inaccessible = len(inacc_list)
        attempted = accessible + inaccessible

        if cnt == 0:
            status = "missing"
            missing_categories.append(cat)
            if cat in resolved_not_listed and inaccessible == 0:
                search_status = "not_listed"
                not_listed_categories_out.append(cat)
            elif inaccessible > 0 and accessible == 0:
                search_status = "inaccessible"
                inaccessible_categories.append(cat)
            elif accessible > 0:
                search_status = "searched_zero_products"
                searched_categories.append(cat)
                zero_product_categories.append(cat)
            else:
                if categories_filter and cat not in categories_filter:
                    search_status = "searched_zero_products"
                elif attempted == 0 and any(e.get("stage") in {"sitemap", "discovery_index"} for e in errors):
                    search_status = "inaccessible"
                    inaccessible_categories.append(cat)
                else:
                    search_status = "searched_zero_products"
                    searched_categories.append(cat)
                    zero_product_categories.append(cat)
        elif pcnt == 0 or cnt <= 2:
            status = "limited"
            search_status = "searched_with_products"
            searched_categories.append(cat)
        else:
            status = "covered"
            search_status = "searched_with_products"
            searched_categories.append(cat)

        category_report[cat] = CategoryReportEntry(
            category=cat,
            label=CATEGORY_LABELS[cat],
            products_tagged_in_category=cnt,
            primary_category_count=pcnt,
            status=status,
            search_status=search_status,
            attempted_urls_count=attempted,
            accessible_urls_count=accessible,
            inaccessible_urls_count=inaccessible,
            accessible_urls=acc_list,
            inaccessible_urls=inacc_list,
            product_names=cat_products[cat],
            missing_fields_count=missing_by_cat[cat],
            note=category_notes.get(cat),
        )

    incomplete_records: List[IncompleteRecordEntry] = []
    by_missing_field: Dict[str, int] = {}
    complete_count = 0
    partial_count = 0

    verified_age_count = 0
    not_applicable_age_count = 0
    missing_age_products: List[Dict[str, Any]] = []
    incomplete_eligibility_products: List[Dict[str, Any]] = []
    app_status_counts: Dict[str, int] = {
        "online_application_available": 0,
        "branch_application_required": 0,
        "not_disclosed": 0,
        "not_found": 0,
        "not_applicable": 0,
    }
    strict_db_sync_candidate_ids: List[str] = []

    for prod in deduped:
        prod.compute_missing_fields()
        st = prod.application_info.application_status
        app_status_counts[st] = app_status_counts.get(st, 0) + 1
        if prod.strict_db_sync_eligible:
            strict_db_sync_candidate_ids.append(prod.product_id)

        if prod.age_limits.data_status == "verified":
            verified_age_count += 1
        elif prod.age_limits.data_status == "not_applicable":
            not_applicable_age_count += 1
        else:
            missing_age_products.append(
                {
                    "product_id": prod.product_id,
                    "loan_name": prod.loan_name,
                    "primary_category": prod.primary_category,
                    "data_status": prod.age_limits.data_status,
                    "source_url": prod.age_limits.source_url or (prod.source_urls[0] if prod.source_urls else None),
                }
            )

        elig_gaps: List[str] = []
        if not prod.eligibility_criteria:
            elig_gaps.append("eligibility_criteria")
        if prod.age_limits.data_status in {"not_found", "not_disclosed"}:
            elig_gaps.append(f"age_limits:{prod.age_limits.data_status}")
        if "income_limits" in prod.missing_fields:
            elig_gaps.append("income_limits")
        if elig_gaps:
            incomplete_eligibility_products.append(
                {
                    "product_id": prod.product_id,
                    "loan_name": prod.loan_name,
                    "primary_category": prod.primary_category,
                    "missing_eligibility_fields": elig_gaps,
                    "source_url": prod.source_urls[0] if prod.source_urls else None,
                }
            )

        if prod.missing_fields:
            if prod.data_completeness_status == "partial":
                partial_count += 1
            for mf in prod.missing_fields:
                by_missing_field[mf] = by_missing_field.get(mf, 0) + 1
            incomplete_records.append(
                IncompleteRecordEntry(
                    product_id=prod.product_id,
                    loan_name=prod.loan_name,
                    primary_category=prod.primary_category,
                    data_completeness_status=prod.data_completeness_status,
                    missing_fields=list(prod.missing_fields),
                    source_urls=list(prod.source_urls),
                )
            )
        else:
            complete_count += 1

    unique_accessible_urls = {
        cau
        for e in category_report.values()
        for cau in e.accessible_urls
    }
    for prod in deduped:
        if prod.source_urls:
            cu0 = canonicalize_fn(prod.source_urls[0])
            if cu0 not in resolved_shared_urls:
                unique_accessible_urls.add(cu0)

    unique_inaccessible_urls = {
        canonicalize_fn(iu)
        for e in category_report.values()
        for iu in e.inaccessible_urls
    }
    for err in errors:
        if err.get("stage") in {"product_html", "product_pdf"} and err.get("url"):
            unique_inaccessible_urls.add(canonicalize_fn(err["url"]))
    unique_inaccessible_urls -= unique_accessible_urls

    unique_accessible_count = len(unique_accessible_urls)
    unique_inaccessible_count = len(unique_inaccessible_urls)
    unique_attempted_count = unique_accessible_count + unique_inaccessible_count
    cat_tagged_inacc_sum = sum(e.inaccessible_urls_count for e in category_report.values())
    total_cat_tags = sum(categories_covered.values())

    reconciliation_note = (
        f"{unique_inaccessible_count} unique inaccessible product URLs account for "
        f"{cat_tagged_inacc_sum} category-wise inaccessible URL counts because multi-category "
        f"schemes appear under multiple CredVaniAI categories. Similarly, {len(deduped)} unique "
        f"products produce {total_cat_tags} category-tagged memberships. Both per-category and global "
        f"unique URL totals satisfy attempted = accessible + inaccessible."
    )

    incomplete_summary = IncompleteRecordsSummary(
        total_incomplete=len(incomplete_records),
        partial_count=partial_count,
        complete_count=complete_count,
        by_missing_field=dict(sorted(by_missing_field.items(), key=lambda kv: (-kv[1], kv[0]))),
        by_category_missing=missing_by_cat,
        records=incomplete_records,
    )

    validation_report = ValidationReport(
        total_products_extracted=len(deduped),
        total_unique_products=len(deduped),
        total_category_product_tags=total_cat_tags,
        total_verified_complete=complete_count,
        total_partial=partial_count,
        total_incomplete=len(incomplete_records),
        strict_db_sync_candidates_count=len(strict_db_sync_candidate_ids),
        strict_db_sync_candidate_ids=strict_db_sync_candidate_ids,
        application_status_counts=app_status_counts,
        missing_fields_by_category=missing_by_cat,
        invalid_application_links=invalid_app_links_report,
        duplicate_records_merged=duplicates_merged,
        conflicting_interest_rates=all_conflicts,
        inaccessible_sources_count=len(errors),
        unique_attempted_urls_count=unique_attempted_count,
        unique_accessible_urls_count=unique_accessible_count,
        unique_inaccessible_urls_count=unique_inaccessible_count,
        category_tagged_inaccessible_urls_sum=cat_tagged_inacc_sum,
        url_count_reconciliation_note=reconciliation_note,
        searched_categories=searched_categories,
        zero_product_categories=zero_product_categories,
        inaccessible_categories=inaccessible_categories,
        not_listed_categories=not_listed_categories_out,
        verified_age_limits_count=verified_age_count,
        not_applicable_age_limits_count=not_applicable_age_count,
        missing_age_limits_count=len(missing_age_products),
        missing_age_limits_products=missing_age_products,
        incomplete_eligibility_products=incomplete_eligibility_products,
    )

    output = ScraperOutput(
        bank=bank_label,
        base_url=base_url,
        generated_at=verified_at,
        total_products=len(deduped),
        total_unique_products=len(deduped),
        total_category_product_tags=total_cat_tags,
        categories_covered=categories_covered,
        category_report=category_report,
        missing_categories=missing_categories,
        searched_categories=searched_categories,
        zero_product_categories=zero_product_categories,
        inaccessible_categories=inaccessible_categories,
        not_listed_categories=not_listed_categories_out,
        category_notes=category_notes,
        incomplete_records_summary=incomplete_summary,
        validation_report=validation_report,
        rate_benchmarks=rate_benchmarks,
        rate_sources=rate_sources,
        errors=[ScrapeErrorRecord(**e) for e in errors],
        products=deduped,
    )
    output.validation_report.dataset_validation_errors = validate_scraper_output(
        output,
        allowed_hosts=allowed_hosts,
        allowed_suffixes=allowed_suffixes,
    )
    return output


def merge_scraper_outputs(
    existing: ScraperOutput,
    update: ScraperOutput,
    update_categories_filter: Optional[Sequence[str]] = None,
) -> ScraperOutput:
    """Merge a category-targeted or recovery ScraperOutput into an existing ScraperOutput cleanly."""
    deduped, extra_dups = merge_duplicate_products_with_stats(list(existing.products) + list(update.products))
    total_duplicates = (
        existing.validation_report.duplicate_records_merged
        + update.validation_report.duplicate_records_merged
        + extra_dups
    )
    succeeded_urls = {
        canonicalize_url(u)
        for p in deduped
        for u in (p.source_urls or [])
        if canonicalize_url(u) not in SHARED_RATE_AND_CHARGE_URLS
    }

    if update_categories_filter:
        updated_cats = set(update_categories_filter)
    else:
        updated_cats = {
            cat
            for cat in CREDVANIAI_CATEGORIES
            if (
                update.category_report.get(cat) is not None
                and (
                    update.category_report[cat].attempted_urls_count > 0
                    or update.category_report[cat].products_tagged_in_category > 0
                )
            )
        }

    # Merge rate benchmarks & sources preferring fresh non-null values from update
    merged_benchmarks = dict(existing.rate_benchmarks or {})
    for k, v in (update.rate_benchmarks or {}).items():
        if v is not None:
            merged_benchmarks[k] = v
    merged_rate_sources = list(dict.fromkeys(list(existing.rate_sources or []) + list(update.rate_sources or [])))
    update_rate_source_canons = {canonicalize_url(u) for u in (update.rate_sources or [])}

    # Merge errors: drop stale errors whose URL succeeded now or whose category/stage was cleanly refreshed
    raw_update_errors = [e.model_dump() for e in update.errors]
    update_err_keys = {(canonicalize_url(e["url"]), e["stage"]) for e in raw_update_errors}
    update_err_urls = {canonicalize_url(e["url"]) for e in raw_update_errors}
    update_has_sitemap_err = any(e["stage"] == "sitemap" for e in raw_update_errors)

    merged_err_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for err_obj in existing.errors:
        e = err_obj.model_dump()
        cu = canonicalize_url(e["url"])
        stage = e["stage"]
        if cu in succeeded_urls:
            continue
        if stage == "rate_registry" and (
            cu in update_rate_source_canons or merged_benchmarks.get("rllr_pct") is not None
        ):
            if (cu, stage) not in update_err_keys:
                continue
        if stage == "sitemap" and not update_has_sitemap_err:
            continue
        if stage == "discovery_index" and not any(
            ue["stage"] == "discovery_index" and canonicalize_url(ue["url"]) == cu
            for ue in raw_update_errors
        ):
            if any(canonicalize_url(u) for u in (update.rate_sources or [])) or update.total_products > 0:
                continue
        if stage in {"product_html", "product_pdf"}:
            url_cats = set(classify_url_categories(cu))
            for uc in updated_cats:
                ex_cat = existing.category_report.get(uc)
                if ex_cat and any(canonicalize_url(iu) == cu for iu in ex_cat.inaccessible_urls):
                    url_cats.add(uc)
            if (url_cats & updated_cats) and cu not in update_err_urls:
                continue
        merged_err_map[(cu, stage)] = e

    for e in raw_update_errors:
        cu = canonicalize_url(e["url"])
        if cu in succeeded_urls:
            continue
        merged_err_map[(cu, e["stage"])] = e

    merged_errors = list(merged_err_map.values())

    # Rebuild category URL tracking cleanly (excluding shared centralized rate/charge URLs!)
    prod_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
    for prod in deduped:
        product_own_urls = [
            canonicalize_url(u)
            for u in (prod.source_urls or [])
            if canonicalize_url(u) not in SHARED_RATE_AND_CHARGE_URLS
        ]
        if not product_own_urls and prod.source_urls:
            product_own_urls = [canonicalize_url(prod.source_urls[0])]
        for tag in prod.category_tags:
            if tag in prod_urls_by_cat:
                for cu in product_own_urls:
                    if cu not in prod_urls_by_cat[tag]:
                        prod_urls_by_cat[tag].append(cu)

    attempted_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
    accessible_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
    inaccessible_urls_by_cat: Dict[str, List[str]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}

    for cat in CREDVANIAI_CATEGORIES:
        ex_rep = existing.category_report.get(cat)
        up_rep = update.category_report.get(cat)
        acc_list = list(prod_urls_by_cat[cat])
        accessible_urls_by_cat[cat] = acc_list

        if cat in updated_cats and up_rep is not None:
            raw_inacc = list(up_rep.inaccessible_urls)
        else:
            raw_inacc = list(ex_rep.inaccessible_urls if ex_rep else []) + list(
                up_rep.inaccessible_urls if up_rep else []
            )

        clean_inacc: List[str] = []
        seen_inacc = set()
        for iu in raw_inacc:
            ciu = canonicalize_url(iu)
            if ciu in succeeded_urls or ciu in seen_inacc:
                continue
            seen_inacc.add(ciu)
            clean_inacc.append(iu)
        inaccessible_urls_by_cat[cat] = clean_inacc
        attempted_urls_by_cat[cat] = list(dict.fromkeys(acc_list + clean_inacc))

    # Deduplicate rate conflicts
    conflict_seen = set()
    merged_conflicts: List[Dict[str, Any]] = []
    for conflict in (
        list(existing.validation_report.conflicting_interest_rates or [])
        + list(update.validation_report.conflicting_interest_rates or [])
    ):
        ckey = (
            conflict.get("product_name"),
            conflict.get("rate_source"),
            str(conflict.get("product_page_range")),
            str(conflict.get("rate_page_range")),
        )
        if ckey not in conflict_seen:
            conflict_seen.add(ckey)
            merged_conflicts.append(conflict)

    return _assemble_scraper_output(
        verified_at=update.generated_at or utc_now_iso(),
        deduped=deduped,
        duplicates_merged=total_duplicates,
        attempted_urls_by_cat=attempted_urls_by_cat,
        accessible_urls_by_cat=accessible_urls_by_cat,
        inaccessible_urls_by_cat=inaccessible_urls_by_cat,
        errors=merged_errors,
        rate_benchmarks=merged_benchmarks,
        rate_sources=merged_rate_sources,
        all_conflicts=merged_conflicts,
        categories_filter=None,
    )


def load_output_json(output_path: Path) -> ScraperOutput:
    return ScraperOutput.model_validate_json(output_path.read_text(encoding="utf-8"))


def save_output_json(output: ScraperOutput, output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(".tmp")
    tmp_path.write_text(
        json.dumps(output.model_dump(mode="json"), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp_path.replace(output_path)
    return output_path


def run_canara_scrape(
    output_path: Optional[Path] = None,
    categories_filter: Optional[Sequence[str]] = None,
    enable_playwright_fallback: bool = False,
    discover_from_sitemap: bool = True,
    fetch_product_pdfs: bool = True,
    merge_existing: bool = False,
    skip_urls: Optional[Sequence[str]] = None,
    rate_registry: Optional[CanaraRateRegistry] = None,
) -> ScraperOutput:
    client = CanaraHttpClient(enable_playwright_fallback=enable_playwright_fallback)
    scraper = CanaraBankScraper(
        client=client,
        categories_filter=categories_filter,
        discover_from_sitemap=discover_from_sitemap,
        fetch_product_pdfs=fetch_product_pdfs,
        skip_urls=skip_urls,
        rate_registry=rate_registry,
    )
    output = scraper.run()
    if merge_existing and output_path is not None and output_path.exists():
        existing = load_output_json(output_path)
        output = merge_scraper_outputs(existing, output, update_categories_filter=categories_filter)
    if output_path is not None:
        save_output_json(output, output_path)
    return output


def sync_scraped_to_db(output: ScraperOutput) -> int:
    """Upsert scraped Canara Bank products into CredVaniAI_DB (`LoanCategories` + `LoanProducts`)."""
    from datetime import datetime, timezone
    from app.db.database import SessionLocal
    from app.models.models import LoanCategory, LoanProduct

    db = SessionLocal()
    upserted = 0
    try:
        cat_map: Dict[str, LoanCategory] = {}
        for slug in CREDVANIAI_CATEGORIES:
            cat = db.query(LoanCategory).filter_by(category_slug=slug).first()
            if not cat:
                cat = LoanCategory(
                    category_slug=slug,
                    category_name=CATEGORY_LABELS[slug],
                    description=f"Official {CATEGORY_LABELS[slug]} offerings.",
                    icon="Landmark",
                    status="active",
                )
                db.add(cat)
                db.flush()
            cat_map[slug] = cat

        for item in output.products:
            if item.interest_rate.min_rate_pct is None or item.loan_amount.max_amount_inr is None:
                continue
            cat_obj = cat_map.get(item.primary_category)
            if not cat_obj:
                continue

            existing = (
                db.query(LoanProduct)
                .filter_by(lender_name="Canara Bank", loan_name=item.loan_name[:180])
                .first()
            )
            min_amt = item.loan_amount.min_amount_inr or 0.0
            max_amt = item.loan_amount.max_amount_inr
            max_tenure = item.repayment_tenure.max_months or 0
            elig = "; ".join(item.eligibility_criteria or [])[:2000] or "Published on official Canara Bank page"
            fee = (item.processing_fees or "Refer official portal")[:120]
            src_url = item.source_urls[0][:500]

            if existing:
                existing.category_id = cat_obj.category_id
                existing.interest_rate = item.interest_rate.min_rate_pct
                existing.minimum_amount = min_amt
                existing.maximum_amount = max_amt
                existing.maximum_tenure = max_tenure
                existing.eligibility_criteria = elig
                existing.processing_fee = fee
                existing.official_source_url = src_url
                existing.last_verified_at = datetime.now(timezone.utc)
            else:
                db.add(
                    LoanProduct(
                        category_id=cat_obj.category_id,
                        lender_name="Canara Bank",
                        loan_name=item.loan_name[:180],
                        interest_rate=item.interest_rate.min_rate_pct,
                        minimum_amount=min_amt,
                        maximum_amount=max_amt,
                        maximum_tenure=max_tenure,
                        eligibility_criteria=elig,
                        processing_fee=fee,
                        official_source_url=src_url,
                    )
                )
            upserted += 1

        db.commit()
        return upserted
    finally:
        db.close()
