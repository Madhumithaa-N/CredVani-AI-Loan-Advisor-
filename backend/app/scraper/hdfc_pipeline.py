"""End-to-end HDFC Bank BeautifulSoup + PDF scraping pipeline with robots.txt, pagination, dedup, and error logging."""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from app.scraper.config import CREDVANIAI_CATEGORIES, SeedSource
from app.scraper.dedup import _merge_lists, _normalize_loan_key
from app.scraper.hdfc_config import (
    HDFC_ALLOWED_HOSTS,
    HDFC_ALLOWED_SUFFIXES,
    HDFC_APPLICATION_ONLY_HOSTS,
    HDFC_BANK_NAME,
    HDFC_BASE_URL,
    HDFC_CHARGE_PAGE_URLS,
    HDFC_CURATED_SEEDS,
    HDFC_DISCOVERY_INDEX_URLS,
    HDFC_HOMELOANS_BASE_URL,
    HDFC_RATE_PAGE_URLS,
    HDFC_ROBOTS_URLS,
    HDFC_SITEMAP_URLS,
    HDFC_URL_CATEGORY_KEYWORDS,
)
from app.scraper.hdfc_parser import (
    HdfcRateAndChargeRegistry,
    _date_sort_key,
    enrich_hdfc_product,
    extract_pagination_links,
    hdfc_canonicalize_url,
    is_hdfc_boilerplate_url,
    is_hdfc_subpage_url,
    is_hdfc_waf_or_captcha,
    merge_hdfc_subpage_into_product,
    parse_hdfc_product_html,
    parse_hdfc_product_pdf,
    parse_hdfc_rate_page_html,
    resolve_hdfc_parent_product_url,
    sanitize_hdfc_field_sources,
)
from app.scraper.html_parser import _clean_text
from app.scraper.http_client import CanaraHttpClient, is_allowed_host, is_js_rendered_shell
from app.scraper.models import LoanProductRecord, ScraperOutput, utc_now_iso
from app.scraper.pipeline import _assemble_scraper_output, load_output_json, save_output_json

logger = logging.getLogger(__name__)

HDFC_SHARED_RATE_CHARGE_URLS = {
    hdfc_canonicalize_url(u)
    for u in list(HDFC_RATE_PAGE_URLS.values()) + list(HDFC_CHARGE_PAGE_URLS.values())
}

HDFC_BOT_USER_AGENT = "CredVaniAI-Scraper/1.0"


class RobotsTxtPolicy:
    """Fetches and caches robots.txt per host and enforces Allow/Disallow + Crawl-delay."""

    def __init__(self, user_agent: str = HDFC_BOT_USER_AGENT, default_allow_on_error: bool = True) -> None:
        self.user_agent = user_agent
        self.default_allow_on_error = default_allow_on_error
        self._parsers: Dict[str, Optional[RobotFileParser]] = {}
        self.crawl_delays: Dict[str, float] = {}
        self.loaded_urls: List[str] = []

    def load_from_text(self, host: str, robots_text: str, source_url: Optional[str] = None) -> None:
        parser = RobotFileParser()
        parser.parse(robots_text.splitlines())
        self._parsers[host.lower()] = parser
        delay = parser.crawl_delay(self.user_agent) or parser.crawl_delay("*")
        if delay is None:
            m_delay = re.search(r"(?im)^\s*crawl-delay\s*:\s*(\d+(?:\.\d+)?)\s*$", robots_text)
            if m_delay:
                delay = float(m_delay.group(1))
        if delay is not None:
            try:
                self.crawl_delays[host.lower()] = max(0.0, float(delay))
            except (TypeError, ValueError):
                pass
        if source_url:
            self.loaded_urls.append(source_url)

    def ensure_host_loaded(self, client: CanaraHttpClient, url: str, errors: List[Dict[str, Any]]) -> None:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not host or host in self._parsers:
            return
        robots_url = f"{parsed.scheme or 'https'}://{host}/robots.txt"
        res = client.fetch(robots_url, allow_js_fallback=False)
        if res.status_code == 200 and res.text:
            self.load_from_text(host, res.text, source_url=robots_url)
            logger.info("Loaded robots.txt for %s (crawl_delay=%s)", host, self.crawl_delays.get(host))
            return
        # Mark host as checked so we do not hammer robots.txt repeatedly
        self._parsers[host] = None
        if res.status_code not in {404, 410}:
            errors.append(
                {
                    "url": robots_url,
                    "stage": "robots_txt",
                    "status_code": res.status_code,
                    "error": res.error or f"HTTP {res.status_code} fetching robots.txt",
                }
            )

    def can_fetch(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        parser = self._parsers.get(host)
        if parser is None:
            return self.default_allow_on_error
        return bool(parser.can_fetch(self.user_agent, url))

    def get_crawl_delay(self, url: str) -> float:
        host = (urlparse(url).hostname or "").lower()
        return self.crawl_delays.get(host, 0.0)


def classify_hdfc_url_categories(url: str) -> List[str]:
    low = url.lower()
    cats = [
        cat
        for cat, keywords in HDFC_URL_CATEGORY_KEYWORDS.items()
        if any(kw in low for kw in keywords)
    ]
    # Keep LAP distinct from generic home loans
    if "lap" in cats and "home" in cats and any(
        tok in low for tok in ("loan-against-property", "commercial-property-loans", "overdraft-loan-against-property")
    ):
        cats = [c for c in cats if c != "home"]
    # Keep Gold distinct from agri/business when path is strictly /gold-loan
    if "/gold-loan" in low and "gold" in cats:
        cats = ["gold"] + [c for c in cats if c != "gold"]
    # Keep tractor-loan primary agriculture
    if "tractor-loan" in low and "agriculture" in cats:
        cats = ["agriculture"] + [c for c in cats if c != "agriculture"]
    if "nri-banking/loans" in low and not cats:
        cats.append("home")
    return cats


def deduplicate_hdfc_products(records: List[LoanProductRecord]) -> Tuple[List[LoanProductRecord], int]:
    """
    Deduplicate HDFC loan records by canonical URL AND (normalized product_name, primary_category),
    preserving distinct products that share a generic name in different categories (e.g., Top-Up Loan).
    """
    merged: Dict[Tuple[str, str], LoanProductRecord] = {}
    url_to_key: Dict[str, Tuple[str, str]] = {}
    duplicates_merged = 0

    for rec in records:
        canon_urls = [hdfc_canonicalize_url(u) for u in rec.source_urls if u]
        identity_urls = [u for u in canon_urls if u not in HDFC_SHARED_RATE_CHARGE_URLS]
        matched_key = next((url_to_key[u] for u in identity_urls if u in url_to_key), None)
        norm_name = _normalize_loan_key(rec.loan_name, strip_prefix_pattern=r"^(hdfc\s+bank\s+|hdfc\s+)")
        key = matched_key or (norm_name or (identity_urls[0] if identity_urls else rec.product_id), rec.primary_category)

        if key not in merged:
            rec.category_tags = list(dict.fromkeys(rec.category_tags))
            rec.source_urls = list(dict.fromkeys(canon_urls))
            rec.source_pdfs = list(dict.fromkeys(hdfc_canonicalize_url(u) for u in rec.source_pdfs if u))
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
        existing.source_pdfs = list(dict.fromkeys(existing.source_pdfs + [hdfc_canonicalize_url(u) for u in rec.source_pdfs if u]))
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
        if existing.age_limits.age_at_loan_maturity is None:
            existing.age_limits.age_at_loan_maturity = rec.age_limits.age_at_loan_maturity
        if existing.age_limits.data_status != "verified" and rec.age_limits.data_status == "verified":
            existing.age_limits.data_status = "verified"
            existing.age_limits.raw_text = existing.age_limits.raw_text or rec.age_limits.raw_text
            existing.age_limits.source_url = existing.age_limits.source_url or rec.age_limits.source_url

        if existing.income_limits.min_monthly_income_inr is None:
            existing.income_limits.min_monthly_income_inr = rec.income_limits.min_monthly_income_inr
        if existing.income_limits.min_annual_income_inr is None:
            existing.income_limits.min_annual_income_inr = rec.income_limits.min_annual_income_inr
        if existing.income_limits.max_annual_income_inr is None:
            existing.income_limits.max_annual_income_inr = rec.income_limits.max_annual_income_inr

        if existing.loan_amount.min_amount_inr is None:
            existing.loan_amount.min_amount_inr = rec.loan_amount.min_amount_inr
        if existing.loan_amount.max_amount_inr is None:
            existing.loan_amount.max_amount_inr = rec.loan_amount.max_amount_inr
        if not existing.loan_amount.margin_requirement:
            existing.loan_amount.margin_requirement = rec.loan_amount.margin_requirement

        if existing.interest_rate.min_rate_pct is None:
            existing.interest_rate.min_rate_pct = rec.interest_rate.min_rate_pct
        if existing.interest_rate.max_rate_pct is None:
            existing.interest_rate.max_rate_pct = rec.interest_rate.max_rate_pct
        if not existing.interest_rate.benchmark:
            existing.interest_rate.benchmark = rec.interest_rate.benchmark
        if not existing.interest_rate.spread_pct:
            existing.interest_rate.spread_pct = rec.interest_rate.spread_pct
        if not existing.interest_rate.rate_type:
            existing.interest_rate.rate_type = rec.interest_rate.rate_type
        if not existing.interest_rate.rate_slabs and rec.interest_rate.rate_slabs:
            existing.interest_rate.rate_slabs = rec.interest_rate.rate_slabs

        if existing.repayment_tenure.min_months is None:
            existing.repayment_tenure.min_months = rec.repayment_tenure.min_months
        if existing.repayment_tenure.max_months is None:
            existing.repayment_tenure.max_months = rec.repayment_tenure.max_months
        if not existing.repayment_tenure.moratorium_period:
            existing.repayment_tenure.moratorium_period = rec.repayment_tenure.moratorium_period
        if not existing.repayment_tenure.repayment_frequency:
            existing.repayment_tenure.repayment_frequency = rec.repayment_tenure.repayment_frequency
        if not existing.repayment_tenure.prepayment_rules:
            existing.repayment_tenure.prepayment_rules = rec.repayment_tenure.prepayment_rules
        if not existing.repayment_tenure.foreclosure_charges:
            existing.repayment_tenure.foreclosure_charges = rec.repayment_tenure.foreclosure_charges

        if existing.collateral_requirements.is_collateral_required is None:
            existing.collateral_requirements.is_collateral_required = rec.collateral_requirements.is_collateral_required
        if not existing.collateral_requirements.raw_text:
            existing.collateral_requirements.raw_text = rec.collateral_requirements.raw_text

        existing.compute_missing_fields()

    out_records = list(merged.values())
    seen_ids: Dict[str, int] = {}
    for rec in out_records:
        cnt = seen_ids.get(rec.product_id, 0) + 1
        seen_ids[rec.product_id] = cnt
        if cnt > 1:
            rec.product_id = f"{rec.product_id}-{cnt}"
    return out_records, duplicates_merged


def save_error_log_json(errors: Sequence[Dict[str, Any]], error_log_path: Path, *, bank: str = HDFC_BANK_NAME) -> None:
    """Persist failed URLs and extraction errors into a dedicated JSON log file."""
    error_log_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "bank": bank,
        "generated_at": utc_now_iso(),
        "total_errors": len(errors),
        "failed_urls": sorted({str(e.get("url")) for e in errors if e.get("url")}),
        "errors": list(errors),
    }
    error_log_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _is_valid_html_response(content_type: str, text: Optional[str]) -> bool:
    if not text:
        return False
    ct = (content_type or "").lower()
    if ct and "html" not in ct and "xhtml" not in ct and "xml" not in ct:
        return False
    return not is_hdfc_waf_or_captcha(text)


def build_hdfc_registry(
    client: CanaraHttpClient,
    errors: List[Dict[str, Any]],
    robots_policy: Optional[RobotsTxtPolicy] = None,
) -> HdfcRateAndChargeRegistry:
    """Fetch official HDFC Bank rate schedules & benchmark pages while honoring robots.txt."""
    reg = HdfcRateAndChargeRegistry()
    best_eff_key = (0, 0, 0)

    for key, url in HDFC_RATE_PAGE_URLS.items():
        if robots_policy and not robots_policy.can_fetch(url):
            errors.append({"url": url, "stage": "robots_disallowed", "status_code": 0, "error": "Disallowed by robots.txt"})
            continue
        res = client.fetch(url, allow_js_fallback=False)
        if res.error or not res.text or is_hdfc_waf_or_captcha(res.text):
            errors.append(
                {
                    "url": url,
                    "stage": "rate_html",
                    "status_code": res.status_code,
                    "error": res.error or "Empty/blocked rate HTML",
                }
            )
            continue

        entry, repo_pct, mclr_pct, rplr_pct = parse_hdfc_rate_page_html(res.text, res.final_url or url, key)
        if repo_pct is not None and reg.repo_rate_pct is None:
            reg.repo_rate_pct = repo_pct
        if mclr_pct is not None and reg.mclr_1yr_pct is None:
            reg.mclr_1yr_pct = mclr_pct
        if rplr_pct is not None and reg.rplr_pct is None:
            reg.rplr_pct = rplr_pct
        if entry:
            reg.scheme_rates[key] = entry
            ek = _date_sort_key(entry.effective_date)
            if ek > best_eff_key:
                best_eff_key = ek
                reg.effective_date = entry.effective_date
            canon = hdfc_canonicalize_url(res.final_url or url)
            if canon not in reg.rate_sources:
                reg.rate_sources.append(canon)
    return reg


class HdfcScraper:
    """Modular, robots-aware BeautifulSoup + PDF scraper for official HDFC Bank loan products."""

    def __init__(
        self,
        client: Optional[CanaraHttpClient] = None,
        categories_filter: Optional[Sequence[str]] = None,
        discover_from_sitemap: bool = True,
        discover_from_navigation: bool = True,
        respect_robots_txt: bool = True,
        fetch_product_pdfs: bool = True,
        fetch_subpages: bool = True,
        max_pagination_pages: int = 5,
        skip_urls: Optional[Sequence[str]] = None,
        rate_registry: Optional[HdfcRateAndChargeRegistry] = None,
        robots_policy: Optional[RobotsTxtPolicy] = None,
        playwright_fetcher: Optional[Callable[[str], Optional[str]]] = None,
    ) -> None:
        self.client = client or CanaraHttpClient(
            timeout_seconds=20.0,
            max_retries=2,
            delay_seconds=0.75,
            base_url=HDFC_BASE_URL,
            allowed_hosts=HDFC_ALLOWED_HOSTS,
            allowed_suffixes=HDFC_ALLOWED_SUFFIXES,
            warmup_paths=("/",),
            warmup_session=False,
        )
        self.categories_filter = set(categories_filter) if categories_filter else None
        self.discover_from_sitemap = discover_from_sitemap
        self.discover_from_navigation = discover_from_navigation
        self.respect_robots_txt = respect_robots_txt
        self.fetch_product_pdfs = fetch_product_pdfs
        self.fetch_subpages = fetch_subpages
        self.max_pagination_pages = max_pagination_pages
        self.skip_urls = {hdfc_canonicalize_url(u) for u in skip_urls} if skip_urls else set()
        self.rate_registry = rate_registry
        self.robots_policy = robots_policy or RobotsTxtPolicy()
        self.playwright_fetcher = playwright_fetcher
        self.errors: List[Dict[str, Any]] = []
        self._subpages_by_parent: Dict[str, List[str]] = {}
        self._html_fetch_cache: Dict[str, Any] = {}
        self._robots_checked = False

    def _init_robots(self) -> None:
        if not self.respect_robots_txt or self._robots_checked:
            return
        self._robots_checked = True
        for r_url in HDFC_ROBOTS_URLS:
            self.robots_policy.ensure_host_loaded(self.client, r_url, self.errors)
        # Honor Crawl-delay if stricter than configured delay
        max_delay = max(self.robots_policy.crawl_delays.values(), default=0.0)
        if max_delay > self.client.delay_seconds:
            self.client.delay_seconds = max_delay

    def _is_allowed_by_robots(self, url: str) -> bool:
        if not self.respect_robots_txt:
            return True
        if not self.robots_policy.can_fetch(url):
            self.errors.append(
                {
                    "url": url,
                    "stage": "robots_disallowed",
                    "status_code": 0,
                    "error": "Skipped per robots.txt directive",
                }
            )
            return False
        return True

    def _fetch_html_cached(self, url: str, allow_js_fallback: bool = True) -> Any:
        canon = hdfc_canonicalize_url(url)
        if canon in self._html_fetch_cache:
            return self._html_fetch_cache[canon]
        res = self.client.fetch(url, allow_js_fallback=allow_js_fallback)
        if res.text and not res.error:
            self._html_fetch_cache[canon] = res
        return res

    def _register_candidate_url(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: Set[str],
        raw_url: str,
        label: Optional[str] = None,
    ) -> None:
        canon = hdfc_canonicalize_url(raw_url)
        if not canon:
            return
        if not is_allowed_host(canon, HDFC_ALLOWED_HOSTS, HDFC_ALLOWED_SUFFIXES):
            return
        host = (urlparse(canon).hostname or "").lower()
        if any(app_host in host for app_host in HDFC_APPLICATION_ONLY_HOSTS):
            return
        if is_hdfc_boilerplate_url(canon):
            return

        if is_hdfc_subpage_url(canon):
            parent = resolve_hdfc_parent_product_url(canon)
            if parent and parent != canon:
                self._subpages_by_parent.setdefault(parent, [])
                if canon not in self._subpages_by_parent[parent]:
                    self._subpages_by_parent[parent].append(canon)
            return

        if canon in non_product_hubs:
            return

        cats = classify_hdfc_url_categories(canon)
        if not cats:
            return
        # Avoid flooding dataset with dozens of individual retail credit cards not in curated seeds
        if "/credit-cards/" in canon.lower() and canon not in {hdfc_canonicalize_url(s.url) for s in HDFC_CURATED_SEEDS}:
            return
        is_pdf = canon.lower().split("?")[0].endswith(".pdf")
        if is_pdf and canon not in {hdfc_canonicalize_url(s.url) for s in HDFC_CURATED_SEEDS}:
            return

        if canon in url_map:
            existing_cats, stype, ftitle = url_map[canon]
            url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or label)
        else:
            url_map[canon] = (cats, "pdf" if is_pdf else "html", label)

    def _discover_from_sitemaps(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: Set[str],
    ) -> None:
        for sm_url in HDFC_SITEMAP_URLS:
            if not self._is_allowed_by_robots(sm_url):
                continue
            res = self.client.fetch(sm_url, allow_js_fallback=False)
            if not res.text:
                if res.error:
                    self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": res.status_code, "error": res.error})
                continue
            try:
                root = ET.fromstring(res.text)
            except ET.ParseError as exc:
                self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": res.status_code, "error": f"XML parse error: {exc}"})
                continue
            for el in root.iter():
                if el.tag.endswith("loc") and el.text:
                    loc = el.text.strip()
                    if not loc.lower().endswith(".xml"):
                        self._register_candidate_url(url_map, non_product_hubs, loc)

    def _discover_from_navigation(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: Set[str],
    ) -> None:
        queue = list(HDFC_DISCOVERY_INDEX_URLS)
        visited: Set[str] = set()
        pages_crawled = 0

        while queue and pages_crawled < len(HDFC_DISCOVERY_INDEX_URLS) + self.max_pagination_pages:
            hub_url = queue.pop(0)
            canon_hub = hdfc_canonicalize_url(hub_url)
            if canon_hub in visited:
                continue
            visited.add(canon_hub)
            if not self._is_allowed_by_robots(hub_url):
                continue
            res = self.client.fetch(hub_url, allow_js_fallback=True)
            pages_crawled += 1
            if not res.text or is_hdfc_waf_or_captcha(res.text):
                if res.error:
                    self.errors.append({"url": hub_url, "stage": "discovery_index", "status_code": res.status_code, "error": res.error})
                continue

            # Follow pagination links on listing pages
            for next_url in extract_pagination_links(res.text, res.final_url or hub_url):
                if next_url not in visited and next_url not in queue:
                    queue.append(next_url)

            try:
                soup = BeautifulSoup(res.text, "lxml")
            except Exception:
                soup = BeautifulSoup(res.text, "html.parser")
            for el in soup.select("header, footer, nav, script, style, .mega-menu"):
                el.decompose()
            for a in soup.find_all("a", href=True):
                href = html_lib.unescape(str(a["href"]).strip())
                if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
                    continue
                full = urljoin(res.final_url or hub_url, href)
                label = _clean_text(a.get_text(" ")) or None
                self._register_candidate_url(url_map, non_product_hubs, full, label=label)

    def discover_sources(self) -> List[SeedSource]:
        self._subpages_by_parent = {}
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]] = {}
        curated_canons = {hdfc_canonicalize_url(s.url) for s in HDFC_CURATED_SEEDS}
        non_product_hubs = (
            {hdfc_canonicalize_url(u) for u in HDFC_DISCOVERY_INDEX_URLS}
            | {hdfc_canonicalize_url(f"{HDFC_BASE_URL}/"), hdfc_canonicalize_url(f"{HDFC_HOMELOANS_BASE_URL}/")}
            | HDFC_SHARED_RATE_CHARGE_URLS
        ) - curated_canons

        for seed in HDFC_CURATED_SEEDS:
            canon = hdfc_canonicalize_url(seed.url)
            cats = list(seed.categories)
            if canon in url_map:
                existing_cats, stype, ftitle = url_map[canon]
                url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or seed.fallback_title)
            else:
                url_map[canon] = (cats, seed.source_type, seed.fallback_title)

        if self.discover_from_sitemap:
            self._discover_from_sitemaps(url_map, non_product_hubs)
        if self.discover_from_navigation:
            self._discover_from_navigation(url_map, non_product_hubs)

        # Round-robin across categories so every category is scraped evenly
        buckets: Dict[str, List[SeedSource]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        extra_bucket: List[SeedSource] = []
        for url, (cats, stype, ftitle) in url_map.items():
            if self.categories_filter and not (set(cats) & self.categories_filter):
                continue
            if self.skip_urls and hdfc_canonicalize_url(url) in self.skip_urls:
                continue
            obj = SeedSource(url=url, categories=tuple(cats), source_type=stype, fallback_title=ftitle)
            primary = cats[0] if cats else ""
            if primary in buckets:
                buckets[primary].append(obj)
            else:
                extra_bucket.append(obj)

        seeds: List[SeedSource] = []
        max_len = max((len(v) for v in buckets.values()), default=0)
        for idx in range(max_len):
            for cat in CREDVANIAI_CATEGORIES:
                if idx < len(buckets[cat]):
                    seeds.append(buckets[cat][idx])
        seeds.extend(extra_bucket)
        return seeds

    @staticmethod
    def _is_transient_error(status_code: Optional[int], error_msg: Optional[str]) -> bool:
        if status_code in {429, 500, 502, 503, 504}:
            return True
        if error_msg and any(tok in error_msg.lower() for tok in ("timeout", "temporarily", "connection reset")):
            return True
        return False

    def _try_optional_playwright(self, url: str) -> Optional[str]:
        rendered: Optional[str] = None
        if self.playwright_fetcher is not None:
            rendered = self.playwright_fetcher(url)
        elif self.client.enable_playwright_fallback:
            rendered = self.client._fetch_with_playwright(url)
        if not rendered or is_hdfc_waf_or_captcha(rendered) or is_js_rendered_shell(rendered):
            return None
        return rendered

    def _enrich_from_subpages(
        self,
        record: LoanProductRecord,
        seed_canon: str,
        all_conflicts: List[Dict[str, Any]],
    ) -> None:
        if not self.fetch_subpages:
            return
        sub_urls = list(self._subpages_by_parent.get(seed_canon, []))
        for sub_u in sub_urls[:3]:
            if not self._is_allowed_by_robots(sub_u):
                continue
            res = self._fetch_html_cached(sub_u, allow_js_fallback=False)
            if res.text and not res.error and not is_hdfc_waf_or_captcha(res.text):
                merge_hdfc_subpage_into_product(record, res.text, res.final_url or sub_u, all_conflicts=all_conflicts)

    def run(self) -> ScraperOutput:
        verified_at = utc_now_iso()
        self.errors = []
        self._html_fetch_cache = {}
        self._robots_checked = False
        all_conflicts: List[Dict[str, Any]] = []

        self._init_robots()
        registry = self.rate_registry or build_hdfc_registry(
            self.client,
            self.errors,
            robots_policy=self.robots_policy if self.respect_robots_txt else None,
        )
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
            if not self._is_allowed_by_robots(seed.url):
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            if seed.source_type == "pdf":
                if not self.fetch_product_pdfs:
                    return
                res = self.client.fetch(seed.url, allow_js_fallback=False)
                if res.error or not res.raw_bytes:
                    self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": res.error or "Empty PDF"})
                    for c in seed.categories:
                        if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                            inaccessible_urls_by_cat[c].append(seed.url)
                    return
                pdf_rec = parse_hdfc_product_pdf(res.raw_bytes, res.final_url or seed.url, list(seed.categories), verified_at, seed.fallback_title)
                if pdf_rec:
                    enrich_hdfc_product(pdf_rec, registry, all_conflicts)
                    raw_records.append(pdf_rec)
                    for c in set(seed.categories) | set(pdf_rec.category_tags):
                        if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                            accessible_urls_by_cat[c].append(seed.url)
                else:
                    self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": "Unable to extract text from PDF"})
                    for c in seed.categories:
                        if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                            inaccessible_urls_by_cat[c].append(seed.url)
                return

            res = self._fetch_html_cached(seed.url, allow_js_fallback=False)
            html_text = res.text
            final_url = res.final_url
            is_js_rendered = res.is_js_rendered
            status_code = res.status_code

            if (
                res.error
                or not _is_valid_html_response(res.content_type, html_text)
                or (not is_js_rendered and is_js_rendered_shell(html_text or ""))
            ) and not res.is_pdf:
                if (
                    (self.playwright_fetcher is not None or self.client.enable_playwright_fallback)
                    and not is_hdfc_waf_or_captcha(html_text or "")
                ):
                    pw_html = self._try_optional_playwright(seed.url)
                    if pw_html:
                        html_text = pw_html
                        final_url = seed.url
                        is_js_rendered = True

            if (res.error and not is_js_rendered) or not _is_valid_html_response(
                res.content_type if not is_js_rendered else "text/html", html_text
            ):
                if res.is_pdf and res.raw_bytes and self.fetch_product_pdfs:
                    pdf_rec = parse_hdfc_product_pdf(res.raw_bytes, res.final_url, list(seed.categories), verified_at, seed.fallback_title)
                    if pdf_rec:
                        enrich_hdfc_product(pdf_rec, registry, all_conflicts)
                        raw_records.append(pdf_rec)
                        for c in set(seed.categories) | set(pdf_rec.category_tags):
                            if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                                accessible_urls_by_cat[c].append(seed.url)
                        return
                if allow_defer_retry and self._is_transient_error(status_code, res.error):
                    transient_retry_seeds.append(seed)
                    return
                err_msg = (
                    "WAF/bot challenge encountered"
                    if is_hdfc_waf_or_captcha(html_text or "") and not res.error
                    else (res.error or "Invalid or empty HTML response")
                )
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": err_msg})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            rec = parse_hdfc_product_html(
                html=html_text or "",
                url=final_url,
                categories=list(seed.categories),
                verified_at=verified_at,
                is_js_rendered=is_js_rendered,
                fallback_title=seed.fallback_title,
            )
            if rec is None:
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": "Non-product/hub/redirected page excluded"})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            self._enrich_from_subpages(rec, hdfc_canonicalize_url(final_url), all_conflicts)
            enrich_hdfc_product(rec, registry, all_conflicts)
            raw_records.append(rec)
            for c in set(seed.categories) | set(rec.category_tags):
                if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                    accessible_urls_by_cat[c].append(seed.url)

        for seed in seeds:
            _process_seed(seed, allow_defer_retry=True)

        if transient_retry_seeds:
            for retry_seed in transient_retry_seeds[:15]:
                _process_seed(retry_seed, allow_defer_retry=False)

        deduped, duplicates_merged = deduplicate_hdfc_products(raw_records)
        for prod in deduped:
            prod.compute_missing_fields()
            sanitize_hdfc_field_sources(prod)

        has_disability = any("disability" in p.category_tags for p in deduped)
        effective_not_listed = frozenset() if has_disability else frozenset({"disability"})
        notes = {
            "disability": (
                "Includes official HDFC Bank schemes with verified disability/Divyangjan provisions."
                if has_disability
                else "No standalone loan scheme page for Persons with Disabilities is listed on official HDFC Bank loan hubs (not_listed)."
            ),
            "women": (
                "Includes Business Loan for Women, Personal Loan for Women, Stand-Up India Scheme, PMAY, "
                "and schemes with verified women-borrower provisions."
            ),
        }

        return _assemble_scraper_output(
            verified_at=verified_at,
            deduped=deduped,
            duplicates_merged=duplicates_merged,
            attempted_urls_by_cat=attempted_urls_by_cat,
            accessible_urls_by_cat=accessible_urls_by_cat,
            inaccessible_urls_by_cat=inaccessible_urls_by_cat,
            errors=self.errors,
            rate_benchmarks={
                "repo_rate_pct": registry.repo_rate_pct,
                "mclr_1yr_pct": registry.mclr_1yr_pct,
                "rplr_pct": registry.rplr_pct,
                "effective_date": registry.effective_date,
            },
            rate_sources=list(dict.fromkeys(registry.rate_sources)),
            all_conflicts=all_conflicts,
            categories_filter=self.categories_filter,
            bank_label=HDFC_BANK_NAME,
            base_url=HDFC_BASE_URL,
            shared_rate_charge_urls=HDFC_SHARED_RATE_CHARGE_URLS,
            canonicalize_fn=hdfc_canonicalize_url,
            allowed_hosts=HDFC_ALLOWED_HOSTS,
            allowed_suffixes=HDFC_ALLOWED_SUFFIXES,
            not_listed_categories=effective_not_listed,
            category_notes_overrides=notes,
        )


def run_hdfc_scrape(
    output_path: Optional[Path] = None,
    error_log_path: Optional[Path] = None,
    categories_filter: Optional[Sequence[str]] = None,
    enable_playwright_fallback: bool = False,
    discover_from_sitemap: bool = True,
    discover_from_navigation: bool = True,
    respect_robots_txt: bool = True,
    fetch_product_pdfs: bool = True,
    fetch_subpages: bool = True,
    skip_urls: Optional[Sequence[str]] = None,
    rate_registry: Optional[HdfcRateAndChargeRegistry] = None,
    timeout_seconds: float = 20.0,
    max_retries: int = 2,
    delay_seconds: float = 0.75,
) -> ScraperOutput:
    client = CanaraHttpClient(
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        delay_seconds=delay_seconds,
        enable_playwright_fallback=enable_playwright_fallback,
        base_url=HDFC_BASE_URL,
        allowed_hosts=HDFC_ALLOWED_HOSTS,
        allowed_suffixes=HDFC_ALLOWED_SUFFIXES,
        warmup_paths=("/",),
        warmup_session=False,
    )
    scraper = HdfcScraper(
        client=client,
        categories_filter=categories_filter,
        discover_from_sitemap=discover_from_sitemap,
        discover_from_navigation=discover_from_navigation,
        respect_robots_txt=respect_robots_txt,
        fetch_product_pdfs=fetch_product_pdfs,
        fetch_subpages=fetch_subpages,
        skip_urls=skip_urls,
        rate_registry=rate_registry,
    )
    output = scraper.run()
    if output_path is not None:
        save_output_json(output, output_path)
    if error_log_path is not None:
        save_error_log_json(scraper.errors, error_log_path, bank=HDFC_BANK_NAME)
    return output


__all__ = [
    "HDFC_BOT_USER_AGENT",
    "HDFC_SHARED_RATE_CHARGE_URLS",
    "HdfcScraper",
    "RobotsTxtPolicy",
    "build_hdfc_registry",
    "classify_hdfc_url_categories",
    "deduplicate_hdfc_products",
    "load_output_json",
    "run_hdfc_scrape",
    "save_error_log_json",
    "save_output_json",
]
