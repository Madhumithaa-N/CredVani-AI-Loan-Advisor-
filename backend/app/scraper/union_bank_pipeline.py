"""End-to-end Union Bank of India loan data extraction pipeline for CredVaniAI."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.dedup import _merge_lists, _normalize_loan_key
from app.scraper.hdfc_pipeline import RobotsTxtPolicy, save_error_log_json
from app.scraper.http_client import CanaraHttpClient
from app.scraper.models import LoanProductRecord, ScraperOutput, utc_now_iso
from app.scraper.pipeline import _assemble_scraper_output, save_output_json
from app.scraper.union_bank_config import (
    UBI_ALLOWED_HOSTS,
    UBI_ALLOWED_SUFFIXES,
    UBI_BANK_NAME,
    UBI_BASE_URL,
    UBI_CURATED_SEEDS,
    UBI_DISCOVERY_INDEX_URLS,
    UBI_RATE_PAGE_URLS,
    UBI_ROBOTS_URLS,
    UBI_SITEMAP_URLS,
)
from app.scraper.union_bank_parser import (
    UbiRateAndChargeRegistry,
    enrich_ubi_product,
    extract_ubi_pagination_links,
    is_ubi_boilerplate_url,
    is_ubi_subpage_url,
    is_ubi_waf_or_captcha,
    merge_ubi_pdf_into_product,
    merge_ubi_subpage_into_product,
    parse_ubi_product_html,
    parse_ubi_rate_page_html,
    ubi_canonicalize_url,
)

logger = logging.getLogger(__name__)

UBI_SHARED_RATE_URLS = {ubi_canonicalize_url(u) for u in UBI_RATE_PAGE_URLS.values()}
UBI_BOT_USER_AGENT = "CredVaniAI-Scraper/1.0"


def classify_ubi_url_categories(url: str) -> List[str]:
    low = url.lower()
    cats: List[str] = []

    def _add(c: str) -> None:
        if c in CREDVANIAI_CATEGORIES and c not in cats:
            cats.append(c)

    if any(k in low for k in ("union-mortgage", "reverse-mortgage", "loan-against-property")):
        _add("lap")
    if any(k in low for k in ("kisan-credit", "kisan-pushpak", "krishi-kamdhenu", "union-dairy", "union-shg", "agriculture")):
        _add("agriculture")
    if any(k in low for k in ("swarna-shakti", "gold-loan", "krishi-kamdhenu")):
        _add("gold")
    if any(k in low for k in ("union-home", "union-awas", "union-ashiyana", "pradhan-mantri-awas")):
        if "lap" not in cats:
            _add("home")
    if any(k in low for k in ("union-education", "skill-loan", "education-loan")):
        _add("education")
    if any(k in low for k in ("union-miles", "green-miles", "vehicle-loan", "two-wheeler", "used-car", "kisan-pushpak")):
        _add("vehicle")
    if any(k in low for k in ("nari-shakti", "women", "stand-up-india", "shg")):
        _add("women")
    if any(k in low for k in ("msme", "yuva-shakti", "contractor", "mudra", "pmegp", "cgtmse", "nari-shakti", "stand-up-india")):
        _add("business")
    if any(k in low for k in ("overdraft", "mortgage-sod", "loan-against-securities")):
        _add("credit_line")
    if any(k in low for k in ("union-personal", "digital-personal", "union-ashiyana", "overdraft-against-deposits", "loan-against-securities")):
        _add("personal")
    if any(k in low for k in ("disability", "divyang", "pwd-loan")):
        _add("disability")

    return cats or ["personal"]


def deduplicate_ubi_products(records: List[LoanProductRecord]) -> Tuple[List[LoanProductRecord], int]:
    """Deduplicate by canonical URL and (normalized_name, primary_category)."""
    merged: Dict[Tuple[str, str], LoanProductRecord] = {}
    url_to_key: Dict[str, Tuple[str, str]] = {}
    duplicates_merged = 0

    for rec in records:
        canon_urls = [ubi_canonicalize_url(u) for u in rec.source_urls if u]
        identity_urls = [u for u in canon_urls if u not in UBI_SHARED_RATE_URLS]
        matched_key = next((url_to_key[u] for u in identity_urls if u in url_to_key), None)
        norm_name = _normalize_loan_key(rec.loan_name, strip_prefix_pattern=r"^(union\s+bank\s+of\s+india\s+|union\s+bank\s+|union\s+)")
        key = matched_key or (norm_name or (identity_urls[0] if identity_urls else rec.product_id), rec.primary_category)

        if key not in merged:
            rec.category_tags = list(dict.fromkeys(rec.category_tags))
            rec.source_urls = list(dict.fromkeys(canon_urls))
            rec.source_pdfs = list(dict.fromkeys(ubi_canonicalize_url(u) for u in rec.source_pdfs if u))
            rec.application_links = list(dict.fromkeys(rec.application_links))
            rec.compute_missing_fields()
            merged[key] = rec
            for u in identity_urls:
                url_to_key[u] = key
            continue

        duplicates_merged += 1
        existing = merged[key]
        existing.category_tags = list(dict.fromkeys(existing.category_tags + rec.category_tags))
        existing.source_urls = list(dict.fromkeys(existing.source_urls + canon_urls))
        for u in identity_urls:
            url_to_key[u] = key
        existing.source_pdfs = list(dict.fromkeys(existing.source_pdfs + [ubi_canonicalize_url(u) for u in rec.source_pdfs if u]))
        existing.application_links = list(dict.fromkeys(existing.application_links + rec.application_links))
        for fk, fv in rec.field_sources.items():
            existing.field_sources.setdefault(fk, fv)

        if not existing.description and rec.description:
            existing.description = rec.description
        if not existing.loan_purpose and rec.loan_purpose:
            existing.loan_purpose = rec.loan_purpose
        if not existing.processing_fees and rec.processing_fees:
            existing.processing_fees = rec.processing_fees
        if not existing.credit_score_requirement and rec.credit_score_requirement:
            existing.credit_score_requirement = rec.credit_score_requirement
        if not existing.published_effective_date and rec.published_effective_date:
            existing.published_effective_date = rec.published_effective_date

        existing.target_customers = _merge_lists(existing.target_customers, rec.target_customers)
        existing.employment_types = _merge_lists(existing.employment_types, rec.employment_types)
        existing.eligibility_criteria = _merge_lists(existing.eligibility_criteria, rec.eligibility_criteria)
        existing.special_benefits = _merge_lists(existing.special_benefits, rec.special_benefits)
        existing.required_documents = _merge_lists(existing.required_documents, rec.required_documents)

        if existing.age_limits.min_age_years is None:
            existing.age_limits.min_age_years = rec.age_limits.min_age_years
        if existing.age_limits.max_age_years is None:
            existing.age_limits.max_age_years = rec.age_limits.max_age_years
        if existing.age_limits.data_status != "verified" and rec.age_limits.data_status == "verified":
            existing.age_limits.data_status = "verified"
            existing.age_limits.raw_text = existing.age_limits.raw_text or rec.age_limits.raw_text
            existing.age_limits.source_url = existing.age_limits.source_url or rec.age_limits.source_url

        if existing.income_limits.min_monthly_income_inr is None:
            existing.income_limits.min_monthly_income_inr = rec.income_limits.min_monthly_income_inr
        if existing.income_limits.min_annual_income_inr is None:
            existing.income_limits.min_annual_income_inr = rec.income_limits.min_annual_income_inr
        if existing.loan_amount.min_amount_inr is None:
            existing.loan_amount.min_amount_inr = rec.loan_amount.min_amount_inr
        if existing.loan_amount.max_amount_inr is None:
            existing.loan_amount.max_amount_inr = rec.loan_amount.max_amount_inr
        if existing.interest_rate.min_rate_pct is None:
            existing.interest_rate.min_rate_pct = rec.interest_rate.min_rate_pct
        if existing.interest_rate.max_rate_pct is None:
            existing.interest_rate.max_rate_pct = rec.interest_rate.max_rate_pct
        if not existing.interest_rate.benchmark:
            existing.interest_rate.benchmark = rec.interest_rate.benchmark
        if existing.interest_rate.women_concession_pct is None:
            existing.interest_rate.women_concession_pct = rec.interest_rate.women_concession_pct
        existing.compute_missing_fields()

    out_records = list(merged.values())
    seen_ids: Dict[str, int] = {}
    for rec in out_records:
        cnt = seen_ids.get(rec.product_id, 0) + 1
        seen_ids[rec.product_id] = cnt
        if cnt > 1:
            rec.product_id = f"{rec.product_id}-{cnt}"
    return out_records, duplicates_merged


def build_ubi_registry(
    client: CanaraHttpClient,
    errors: List[Dict[str, Any]],
    robots_policy: Optional[RobotsTxtPolicy] = None,
) -> UbiRateAndChargeRegistry:
    registry = UbiRateAndChargeRegistry()
    for key, url in UBI_RATE_PAGE_URLS.items():
        if robots_policy and not robots_policy.can_fetch(url):
            errors.append({"url": url, "stage": "robots_disallowed", "status_code": 0, "error": "Disallowed by robots.txt"})
            continue
        res = client.fetch(url, allow_js_fallback=False)
        if res.error or not res.text or is_ubi_waf_or_captcha(res.text):
            errors.append({"url": url, "stage": "rate_html", "status_code": res.status_code, "error": res.error or "waf_or_empty_response"})
            continue
        entries, benchmarks, eff = parse_ubi_rate_page_html(res.text, res.final_url or url, key)
        for bk, bv in benchmarks.items():
            if bv is not None and getattr(registry, bk, None) is None:
                setattr(registry, bk, bv)
        if eff and not registry.effective_date:
            registry.effective_date = eff
        for ek, ev in entries.items():
            if ek not in registry.entries:
                registry.entries[ek] = ev
            else:
                cur = registry.entries[ek]
                if ev.min_rate_pct is not None:
                    cur.min_rate_pct = ev.min_rate_pct if cur.min_rate_pct is None else min(cur.min_rate_pct, ev.min_rate_pct)
                if ev.max_rate_pct is not None:
                    cur.max_rate_pct = ev.max_rate_pct if cur.max_rate_pct is None else max(cur.max_rate_pct, ev.max_rate_pct)
                if not cur.processing_fees and ev.processing_fees:
                    cur.processing_fees = ev.processing_fees
                if not cur.prepayment_rules and ev.prepayment_rules:
                    cur.prepayment_rules = ev.prepayment_rules
                if not cur.foreclosure_charges and ev.foreclosure_charges:
                    cur.foreclosure_charges = ev.foreclosure_charges
                if cur.women_concession_pct is None and ev.women_concession_pct is not None:
                    cur.women_concession_pct = ev.women_concession_pct
                cur.slabs.extend(ev.slabs)
    return registry


class UnionBankScraper:
    def __init__(
        self,
        *,
        client: Optional[CanaraHttpClient] = None,
        categories_filter: Optional[List[str]] = None,
        discover_from_sitemap: bool = True,
        discover_from_navigation: bool = False,
        respect_robots_txt: bool = True,
        fetch_subpages: bool = False,
        fetch_product_pdfs: bool = False,
        rate_registry: Optional[UbiRateAndChargeRegistry] = None,
    ) -> None:
        self.client = client or CanaraHttpClient(
            delay_seconds=0.5,
            timeout_seconds=20,
            max_retries=2,
            base_url=UBI_BASE_URL,
            allowed_hosts=UBI_ALLOWED_HOSTS,
            allowed_suffixes=UBI_ALLOWED_SUFFIXES,
        )
        self.categories_filter = {c.strip().lower() for c in categories_filter} if categories_filter else None
        self.discover_from_sitemap = discover_from_sitemap
        self.discover_from_navigation = discover_from_navigation
        self.respect_robots_txt = respect_robots_txt
        self.fetch_subpages = fetch_subpages
        self.fetch_product_pdfs = fetch_product_pdfs
        self.rate_registry = rate_registry
        self.errors: List[Dict[str, Any]] = []
        self.robots = RobotsTxtPolicy(user_agent=UBI_BOT_USER_AGENT)

    def _load_robots(self) -> None:
        if not self.respect_robots_txt:
            return
        for r_url in UBI_ROBOTS_URLS:
            self.robots.ensure_host_loaded(self.client, r_url, self.errors)
        delay = self.robots.get_crawl_delay(UBI_BASE_URL)
        if delay > self.client.delay_seconds:
            self.client.delay_seconds = delay

    def _discover_sitemap_urls(self) -> List[str]:
        found: List[str] = []
        seen: Set[str] = set()
        for sm_url in UBI_SITEMAP_URLS:
            if self.respect_robots_txt and not self.robots.can_fetch(sm_url):
                continue
            res = self.client.fetch(sm_url, allow_js_fallback=False)
            if res.error or not res.text:
                self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": res.status_code, "error": res.error or "empty_response"})
                continue
            for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", res.text):
                canon = ubi_canonicalize_url(loc)
                if not canon or canon in seen or is_ubi_boilerplate_url(canon) or is_ubi_subpage_url(canon):
                    continue
                if "/en/details/" in canon.lower() and any(
                    k in canon.lower()
                    for k in ("loan", "home", "awas", "ashiyana", "miles", "swarna", "kamdhenu", "mortgage", "nari-shakti", "msme", "mudra", "kisan", "pmegp", "cgtmse")
                ):
                    seen.add(canon)
                    found.append(canon)
        return found

    def _discover_nav_urls(self) -> List[str]:
        found: List[str] = []
        seen: Set[str] = set()
        for hub_url in UBI_DISCOVERY_INDEX_URLS:
            queue = [hub_url]
            visited_hubs: Set[str] = set()
            while queue and len(visited_hubs) < 6:
                cur = queue.pop(0)
                if cur in visited_hubs:
                    continue
                visited_hubs.add(cur)
                if self.respect_robots_txt and not self.robots.can_fetch(cur):
                    continue
                res = self.client.fetch(cur, allow_js_fallback=False)
                if res.error or not res.text or is_ubi_waf_or_captcha(res.text):
                    self.errors.append({"url": cur, "stage": "navigation_hub", "status_code": res.status_code, "error": res.error or "waf_or_empty_response"})
                    continue
                for nxt in extract_ubi_pagination_links(res.text, cur):
                    if nxt not in visited_hubs:
                        queue.append(nxt)
                soup = BeautifulSoup(res.text, "html.parser")
                for a in soup.find_all("a", href=True):
                    full = ubi_canonicalize_url(urljoin(cur, str(a["href"]).strip()))
                    if not full or full in seen or is_ubi_boilerplate_url(full) or is_ubi_subpage_url(full):
                        continue
                    if "/en/details/" in full.lower() and any(
                        k in full.lower()
                        for k in ("loan", "home", "awas", "ashiyana", "miles", "swarna", "kamdhenu", "mortgage", "nari-shakti", "msme", "mudra", "kisan", "pmegp", "cgtmse")
                    ):
                        seen.add(full)
                        found.append(full)
        return found

    def run(self) -> ScraperOutput:
        verified_at = utc_now_iso()
        self._load_robots()
        registry = self.rate_registry or build_ubi_registry(self.client, self.errors, self.robots)

        candidate_map: Dict[str, List[str]] = {}
        for url, cats in UBI_CURATED_SEEDS:
            canon = ubi_canonicalize_url(url)
            if not canon or is_ubi_boilerplate_url(canon):
                continue
            if self.categories_filter and not any(c in self.categories_filter for c in cats):
                continue
            candidate_map[canon] = list(dict.fromkeys(cats))

        if self.discover_from_sitemap:
            for url in self._discover_sitemap_urls():
                if url not in candidate_map:
                    cats = classify_ubi_url_categories(url)
                    if not self.categories_filter or any(c in self.categories_filter for c in cats):
                        candidate_map[url] = cats

        if self.discover_from_navigation:
            for url in self._discover_nav_urls():
                if url not in candidate_map:
                    cats = classify_ubi_url_categories(url)
                    if not self.categories_filter or any(c in self.categories_filter for c in cats):
                        candidate_map[url] = cats

        raw_products: List[LoanProductRecord] = []
        attempted_by_cat: Dict[str, List[str]] = {c: [] for c in CREDVANIAI_CATEGORIES}
        accessible_by_cat: Dict[str, List[str]] = {c: [] for c in CREDVANIAI_CATEGORIES}
        inaccessible_by_cat: Dict[str, List[str]] = {c: [] for c in CREDVANIAI_CATEGORIES}
        all_conflicts: List[Dict[str, Any]] = []

        for url, cats in candidate_map.items():
            if is_ubi_subpage_url(url):
                continue
            for c in cats:
                if url not in attempted_by_cat[c]:
                    attempted_by_cat[c].append(url)

            if self.respect_robots_txt and not self.robots.can_fetch(url):
                self.errors.append({"url": url, "stage": "robots_disallowed", "status_code": 0, "error": "Disallowed by robots.txt"})
                for c in cats:
                    if url not in inaccessible_by_cat[c]:
                        inaccessible_by_cat[c].append(url)
                continue

            res = self.client.fetch(url, allow_js_fallback=False)
            if res.error or not res.text:
                for c in cats:
                    if url not in inaccessible_by_cat[c]:
                        inaccessible_by_cat[c].append(url)
                self.errors.append({"url": url, "stage": "product_fetch", "status_code": res.status_code, "error": res.error or "empty_response"})
                continue
            if is_ubi_waf_or_captcha(res.text):
                for c in cats:
                    if url not in inaccessible_by_cat[c]:
                        inaccessible_by_cat[c].append(url)
                self.errors.append({"url": url, "stage": "waf_or_captcha", "status_code": res.status_code, "error": "WAF or captcha challenge detected"})
                continue

            for c in cats:
                if url not in accessible_by_cat[c]:
                    accessible_by_cat[c].append(url)

            rec = parse_ubi_product_html(res.text, res.final_url or url, cats, verified_at)
            if rec is None:
                continue

            if self.fetch_subpages:
                for suf in ("/interest-rates", "/service-charges", "/eligibility", "/documents"):
                    sub_url = url.rstrip("/") + suf
                    if self.respect_robots_txt and not self.robots.can_fetch(sub_url):
                        continue
                    sub_res = self.client.fetch(sub_url, allow_js_fallback=False)
                    if not sub_res.error and sub_res.text and not is_ubi_waf_or_captcha(sub_res.text):
                        merge_ubi_subpage_into_product(rec, sub_res.text, sub_res.final_url or sub_url, all_conflicts)

            if self.fetch_product_pdfs:
                for pdf_url in list(rec.source_pdfs)[:3]:
                    if self.respect_robots_txt and not self.robots.can_fetch(pdf_url):
                        continue
                    pdf_res = self.client.fetch_bytes(pdf_url)
                    if not pdf_res.error and pdf_res.content:
                        merge_ubi_pdf_into_product(rec, pdf_res.content, pdf_url)

            enrich_ubi_product(rec, registry, all_conflicts)
            raw_products.append(rec)

        deduped, merged_count = deduplicate_ubi_products(raw_products)

        rate_benchmarks = {
            "eblr_pct": registry.eblr_pct,
            "mclr_overnight_pct": registry.mclr_overnight_pct,
            "mclr_1m_pct": registry.mclr_1m_pct,
            "mclr_3m_pct": registry.mclr_3m_pct,
            "mclr_6m_pct": registry.mclr_6m_pct,
            "mclr_1yr_pct": registry.mclr_1yr_pct,
            "mclr_2yr_pct": registry.mclr_2yr_pct,
            "mclr_3yr_pct": registry.mclr_3yr_pct,
            "base_rate_pct": registry.base_rate_pct,
            "bplr_pct": registry.bplr_pct,
            "effective_date": registry.effective_date,
        }
        rate_sources = sorted({e.source_url for e in registry.entries.values() if e.source_url})
        not_listed = frozenset({"disability"}) if not attempted_by_cat["disability"] else frozenset()
        notes = {"disability": "No standalone disability loan product page listed on official Union Bank of India websites."} if "disability" in not_listed else {}

        return _assemble_scraper_output(
            verified_at=verified_at,
            deduped=deduped,
            duplicates_merged=merged_count,
            attempted_urls_by_cat=attempted_by_cat,
            accessible_urls_by_cat=accessible_by_cat,
            inaccessible_urls_by_cat=inaccessible_by_cat,
            errors=self.errors,
            rate_benchmarks=rate_benchmarks,
            rate_sources=rate_sources,
            all_conflicts=all_conflicts,
            categories_filter=self.categories_filter,
            bank_label=UBI_BANK_NAME,
            base_url=UBI_BASE_URL,
            shared_rate_charge_urls=UBI_SHARED_RATE_URLS,
            canonicalize_fn=ubi_canonicalize_url,
            allowed_hosts=UBI_ALLOWED_HOSTS,
            allowed_suffixes=UBI_ALLOWED_SUFFIXES,
            not_listed_categories=not_listed,
            category_notes_overrides=notes,
        )


def run_union_bank_scrape(
    output_path: Path,
    error_log_path: Optional[Path] = None,
    *,
    categories: Optional[List[str]] = None,
    discover_from_sitemap: bool = False,
    discover_from_navigation: bool = False,
    fetch_subpages: bool = False,
    fetch_product_pdfs: bool = False,
    timeout: int = 15,
    retries: int = 1,
    delay: float = 0.35,
) -> Tuple[ScraperOutput, List[Dict[str, Any]]]:
    client = CanaraHttpClient(
        delay_seconds=delay,
        timeout_seconds=timeout,
        max_retries=retries,
        base_url=UBI_BASE_URL,
        allowed_hosts=UBI_ALLOWED_HOSTS,
        allowed_suffixes=UBI_ALLOWED_SUFFIXES,
    )
    scraper = UnionBankScraper(
        client=client,
        categories_filter=categories,
        discover_from_sitemap=discover_from_sitemap,
        discover_from_navigation=discover_from_navigation,
        respect_robots_txt=True,
        fetch_subpages=fetch_subpages,
        fetch_product_pdfs=fetch_product_pdfs,
    )
    output = scraper.run()
    save_output_json(output, output_path)
    if error_log_path is not None:
        save_error_log_json(scraper.errors, error_log_path, bank=UBI_BANK_NAME)
    return output, scraper.errors
