"""End-to-end ICICI Bank BeautifulSoup + PDF scraping pipeline reusing CredVaniAI's shared architecture."""

from __future__ import annotations

import html as html_lib
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from app.scraper.config import CREDVANIAI_CATEGORIES, SeedSource
from app.scraper.dedup import merge_duplicate_products_with_stats
from app.scraper.html_parser import _clean_text
from app.scraper.http_client import CanaraHttpClient, is_allowed_host, is_js_rendered_shell
from app.scraper.icici_config import (
    ICICI_ALLOWED_HOSTS,
    ICICI_ALLOWED_SUFFIXES,
    ICICI_BANK_NAME,
    ICICI_BASE_URL,
    ICICI_CHARGE_PAGE_URLS,
    ICICI_CURATED_SEEDS,
    ICICI_DISCOVERY_INDEX_URLS,
    ICICI_NOT_LISTED_CATEGORIES,
    ICICI_RATE_PAGE_URLS,
    ICICI_SITEMAP_INDEX_URL,
    ICICI_URL_CATEGORY_KEYWORDS,
)
from app.scraper.icici_parser import (
    IciciRateAndChargeRegistry,
    _date_sort_key,
    enrich_icici_product,
    icici_canonicalize_url,
    is_icici_boilerplate_url,
    is_icici_subpage_url,
    is_icici_waf_or_captcha,
    merge_icici_subpage_into_product,
    parse_icici_credit_card_mitc_pdf,
    parse_icici_product_html,
    parse_icici_product_pdf,
    parse_icici_rate_page_html,
    resolve_parent_product_url,
    sanitize_icici_field_sources,
)
from app.scraper.models import LoanProductRecord, ScraperOutput, utc_now_iso
from app.scraper.pdf_parser import extract_pdf_content
from app.scraper.pipeline import _assemble_scraper_output, load_output_json, save_output_json

logger = logging.getLogger(__name__)

ICICI_SHARED_RATE_CHARGE_URLS = {
    icici_canonicalize_url(u)
    for u in list(ICICI_RATE_PAGE_URLS.values()) + list(ICICI_CHARGE_PAGE_URLS.values())
}


def classify_icici_url_categories(url: str) -> List[str]:
    low = url.lower()
    cats = [
        cat
        for cat, keywords in ICICI_URL_CATEGORY_KEYWORDS.items()
        if any(kw in low for kw in keywords)
    ]
    if "lap" in cats and "home" in cats and any(
        tok in low for tok in ("loan-against-property", "loans-against-property", "lease-rental-discounting", "specialised-property")
    ):
        cats = [c for c in cats if c != "home"]
    if "nri-banking/loans" in low and not cats:
        cats.append("home")
    return cats


def _is_icici_pdf_link(url: str) -> bool:
    low = url.lower()
    return low.split("?")[0].endswith(".pdf")


def _is_valid_html_response(content_type: str, text: Optional[str]) -> bool:
    if not text:
        return False
    ct = (content_type or "").lower()
    if ct and "html" not in ct and "xhtml" not in ct and "xml" not in ct:
        return False
    return not is_icici_waf_or_captcha(text)


def build_icici_registry(
    client: CanaraHttpClient,
    errors: List[Dict[str, Any]],
) -> IciciRateAndChargeRegistry:
    """Fetch official ICICI Bank rate schedules, Repo/MCLR benchmarks, business charges, and Credit Card MITC PDF."""
    reg = IciciRateAndChargeRegistry()
    best_eff_key = (0, 0, 0)

    for key, url in ICICI_RATE_PAGE_URLS.items():
        if key == "credit_card_mitc_pdf":
            res = client.fetch(url, allow_js_fallback=False)
            if res.error or not res.raw_bytes:
                errors.append({"url": url, "stage": "rate_pdf", "status_code": res.status_code, "error": res.error or "Empty MITC PDF"})
                continue
            kfs = parse_icici_credit_card_mitc_pdf(res.raw_bytes, url)
            if kfs:
                reg.credit_card_kfs = kfs
                reg.rate_sources.append(url)
            continue

        res = client.fetch(url, allow_js_fallback=True)
        if res.error or not res.text or is_icici_waf_or_captcha(res.text):
            errors.append({"url": url, "stage": "rate_html", "status_code": res.status_code, "error": res.error or "Empty/blocked rate HTML"})
            continue

        entry, repo_pct, mclr_pct = parse_icici_rate_page_html(res.text, res.final_url or url, key)
        if repo_pct is not None and reg.repo_rate_pct is None:
            reg.repo_rate_pct = repo_pct
        if mclr_pct is not None and reg.mclr_1yr_pct is None:
            reg.mclr_1yr_pct = mclr_pct
        if entry:
            reg.scheme_rates[key] = entry
            ek = _date_sort_key(entry.effective_date)
            if ek > best_eff_key:
                best_eff_key = ek
                reg.effective_date = entry.effective_date
            reg.rate_sources.append(icici_canonicalize_url(res.final_url or url))

    # Fetch Business Loan schedule of charges for centralized benchmark/fee fallback
    biz_url = ICICI_CHARGE_PAGE_URLS["business_loan_charges"]
    biz_res = client.fetch(biz_url, allow_js_fallback=True)
    if biz_res.text and not biz_res.error and not is_icici_waf_or_captcha(biz_res.text):
        biz_entry, _, _ = parse_icici_rate_page_html(biz_res.text, biz_res.final_url or biz_url, "business_charges")
        if biz_entry:
            reg.service_charges["business"] = {
                "processing_fees": biz_entry.processing_fees,
                "benchmark": biz_entry.benchmark or (f"Repo Rate ({reg.repo_rate_pct:.2f}%)" if reg.repo_rate_pct else "Repo Rate"),
                "spread_pct": biz_entry.spread_pct,
                "interest_raw": biz_entry.raw_text,
                "source_url": icici_canonicalize_url(biz_res.final_url or biz_url),
            }
            reg.rate_sources.append(icici_canonicalize_url(biz_res.final_url or biz_url))
    elif biz_res.error:
        errors.append({"url": biz_url, "stage": "charge_html", "status_code": biz_res.status_code, "error": biz_res.error})

    return reg


class IciciScraper:
    """Modular BeautifulSoup + PDF scraper for ICICI Bank official loan products."""

    def __init__(
        self,
        client: Optional[CanaraHttpClient] = None,
        categories_filter: Optional[Sequence[str]] = None,
        discover_from_sitemap: bool = True,
        discover_from_navigation: Optional[bool] = None,
        fetch_product_pdfs: bool = True,
        skip_urls: Optional[Sequence[str]] = None,
        rate_registry: Optional[IciciRateAndChargeRegistry] = None,
        playwright_fetcher: Optional[Callable[[str], Optional[str]]] = None,
    ) -> None:
        self.client = client or CanaraHttpClient(
            timeout_seconds=15.0,
            max_retries=2,
            delay_seconds=0.5,
            base_url=ICICI_BASE_URL,
            allowed_hosts=ICICI_ALLOWED_HOSTS,
            allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
            warmup_paths=("/personal-banking/loans", "/interest-rate"),
        )
        self.categories_filter = set(categories_filter) if categories_filter else None
        self.discover_from_sitemap = discover_from_sitemap
        self.discover_from_navigation = discover_from_sitemap if discover_from_navigation is None else discover_from_navigation
        self.fetch_product_pdfs = fetch_product_pdfs
        self.skip_urls = {icici_canonicalize_url(u) for u in skip_urls} if skip_urls else set()
        self.rate_registry = rate_registry
        self.playwright_fetcher = playwright_fetcher
        self.errors: List[Dict[str, Any]] = []
        self._subpages_by_parent: Dict[str, List[str]] = {}
        self._pdf_text_cache: Dict[str, str] = {}
        self._html_fetch_cache: Dict[str, Any] = {}

    def _fetch_html_cached(self, url: str, allow_js_fallback: bool = True) -> Any:
        canon = icici_canonicalize_url(url)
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
        canon = icici_canonicalize_url(raw_url)
        if not canon:
            return
        if not is_allowed_host(canon, ICICI_ALLOWED_HOSTS, ICICI_ALLOWED_SUFFIXES):
            return
        low = canon.lower()
        if any(host in low for host in ("ilensuat.", "uat.", "buy.icici.", "loans.icici", "retailnetbanking.", "campaigns.icicibank", "leads.icicibank", "pmvidyalaxmi", "jansamarth")):
            return
        if is_icici_boilerplate_url(canon):
            return

        # Supplemental subpages map onto their parent loan product instead of becoming separate stubs
        if is_icici_subpage_url(canon):
            parent = resolve_parent_product_url(canon)
            if parent and parent != canon:
                self._subpages_by_parent.setdefault(parent, [])
                if canon not in self._subpages_by_parent[parent]:
                    self._subpages_by_parent[parent].append(canon)
            return

        if canon in non_product_hubs:
            return

        cats = classify_icici_url_categories(canon)
        if not cats:
            return
        is_pdf = _is_icici_pdf_link(canon)
        if is_pdf and canon not in {icici_canonicalize_url(s.url) for s in ICICI_CURATED_SEEDS}:
            return

        if canon in url_map:
            existing_cats, stype, ftitle = url_map[canon]
            url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or label)
        else:
            url_map[canon] = (cats, "pdf" if is_pdf else "html", label)

    def _discover_from_sitemap(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: Set[str],
    ) -> None:
        res = self.client.fetch(ICICI_SITEMAP_INDEX_URL, allow_js_fallback=False)
        if not res.text:
            if res.error:
                self.errors.append({"url": ICICI_SITEMAP_INDEX_URL, "stage": "sitemap", "status_code": res.status_code, "error": res.error})
            return

        try:
            root = ET.fromstring(res.text)
        except ET.ParseError as exc:
            self.errors.append({"url": ICICI_SITEMAP_INDEX_URL, "stage": "sitemap", "status_code": res.status_code, "error": f"XML parse error: {exc}"})
            return

        locs = [el.text.strip() for el in root.iter() if el.tag.endswith("loc") and el.text]
        sub_sitemaps = [u for u in locs if u.lower().endswith(".xml")]
        if not sub_sitemaps:
            # Handle direct urlset XML (useful for unit tests too)
            for loc_u in locs:
                self._register_candidate_url(url_map, non_product_hubs, loc_u)
            return

        for sm_url in sub_sitemaps[:8]:
            sm_res = self.client.fetch(sm_url, allow_js_fallback=False)
            if not sm_res.text:
                if sm_res.error:
                    self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": sm_res.status_code, "error": sm_res.error})
                continue
            try:
                sm_root = ET.fromstring(sm_res.text)
                for el in sm_root.iter():
                    if el.tag.endswith("loc") and el.text:
                        self._register_candidate_url(url_map, non_product_hubs, el.text.strip())
            except ET.ParseError as exc:
                self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": sm_res.status_code, "error": f"XML parse error: {exc}"})

    def _discover_from_navigation(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: Set[str],
    ) -> None:
        for hub_url in ICICI_DISCOVERY_INDEX_URLS:
            res = self.client.fetch(hub_url, allow_js_fallback=True)
            if not res.text or is_icici_waf_or_captcha(res.text):
                if res.error:
                    self.errors.append({"url": hub_url, "stage": "discovery_index", "status_code": res.status_code, "error": res.error})
                continue
            try:
                soup = BeautifulSoup(res.text, "lxml")
            except Exception:
                soup = BeautifulSoup(res.text, "html.parser")
            for el in soup.select("header, footer, nav, script, style"):
                el.decompose()
            for a in soup.find_all("a", href=True):
                href = html_lib.unescape(a["href"].strip())
                if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
                    continue
                full = urljoin(ICICI_BASE_URL, href)
                label = _clean_text(a.get_text(" ")) or None
                self._register_candidate_url(url_map, non_product_hubs, full, label=label)

    def discover_sources(self) -> List[SeedSource]:
        self._subpages_by_parent = {}
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]] = {}
        curated_canons = {icici_canonicalize_url(s.url) for s in ICICI_CURATED_SEEDS}
        non_product_hubs = (
            {icici_canonicalize_url(u) for u in ICICI_DISCOVERY_INDEX_URLS}
            | {icici_canonicalize_url(f"{ICICI_BASE_URL}/"), icici_canonicalize_url(f"{ICICI_BASE_URL}/business-banking")}
            | ICICI_SHARED_RATE_CHARGE_URLS
        ) - curated_canons

        for seed in ICICI_CURATED_SEEDS:
            canon = icici_canonicalize_url(seed.url)
            cats = list(seed.categories)
            if canon in url_map:
                existing_cats, stype, ftitle = url_map[canon]
                url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or seed.fallback_title)
            else:
                url_map[canon] = (cats, seed.source_type, seed.fallback_title)

        if self.discover_from_sitemap:
            self._discover_from_sitemap(url_map, non_product_hubs)
        if self.discover_from_navigation:
            self._discover_from_navigation(url_map, non_product_hubs)

        buckets: Dict[str, List[SeedSource]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        extra_bucket: List[SeedSource] = []
        for url, (cats, stype, ftitle) in url_map.items():
            if self.categories_filter and not (set(cats) & self.categories_filter):
                continue
            if self.skip_urls and icici_canonicalize_url(url) in self.skip_urls:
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

    def _scrape_pdf_seed(self, seed: SeedSource, verified_at: str) -> Optional[LoanProductRecord]:
        res = self.client.fetch(seed.url, allow_js_fallback=False)
        if res.error or not res.raw_bytes:
            self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": res.error or "Empty PDF"})
            return None
        rec = parse_icici_product_pdf(
            res.raw_bytes,
            url=res.final_url or seed.url,
            categories=list(seed.categories),
            verified_at=verified_at,
            fallback_title=seed.fallback_title,
        )
        if rec is None:
            self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": "Unable to parse PDF"})
        return rec

    def _enrich_from_subpages_and_pdfs(
        self,
        record: LoanProductRecord,
        seed_canon: str,
        all_conflicts: List[Dict[str, Any]],
    ) -> None:
        # 1. Fetch & merge supplemental subpages mapped to this product (if not already cached)
        sub_urls = list(self._subpages_by_parent.get(seed_canon, []))
        for sub_u in sub_urls[:4]:
            res = self._fetch_html_cached(sub_u, allow_js_fallback=True)
            if res.text and not res.error and not is_icici_waf_or_captcha(res.text):
                merge_icici_subpage_into_product(record, res.text, res.final_url or sub_u, all_conflicts=all_conflicts)

        # 2. Fetch linked product PDFs (e.g., gss-scheme-list3.pdf for Government Sponsored Schemes)
        if not self.fetch_product_pdfs:
            return
        for pdf_u in list(record.source_pdfs)[:2]:
            canon_pdf = icici_canonicalize_url(pdf_u)
            if canon_pdf in ICICI_SHARED_RATE_CHARGE_URLS:
                continue
            if canon_pdf not in self._pdf_text_cache:
                p_res = self.client.fetch(canon_pdf, allow_js_fallback=False)
                if p_res.error or not p_res.raw_bytes:
                    continue
                extracted = extract_pdf_content(p_res.raw_bytes)
                self._pdf_text_cache[canon_pdf] = _clean_text(extracted.text or "")
            p_text = self._pdf_text_cache.get(canon_pdf, "")
            if not p_text:
                continue
            if re.search(r"\b(?:physically\s+disabled|differently\s+abled|divyang|vishesh\s+yogyajan)\b", p_text, re.I):
                if "disability" not in record.category_tags:
                    record.category_tags.append("disability")
                if "Government-backed schemes include assistance for Physically Disabled / Divyangjan borrowers" not in (record.special_benefits or []):
                    record.special_benefits = list(record.special_benefits or []) + [
                        "Government-backed schemes include assistance for Physically Disabled / Divyangjan borrowers (e.g., Samaj Kalyan Scheme for Physically Disabled Persons, Mukhya Mantri Vishesh Yogyajan Swarojgar Yojana)"
                    ]
                    record.special_features.disability_benefits.append("Verified scheme coverage for Physically Disabled Persons via official GSS scheme list")
                    record.field_sources.setdefault("special_benefits", canon_pdf)
            if re.search(r"\b(?:udyogini|mahila\s+shakti|mahila\s+utkarsh)\b", p_text, re.I):
                if "women" not in record.category_tags:
                    record.category_tags.append("women")
                if "Includes women entrepreneurship schemes (Udyogini, Indira Mahila Shakti, Mukhya Mantri Mahila Utkarsh)" not in (record.special_benefits or []):
                    record.special_benefits = list(record.special_benefits or []) + [
                        "Includes women entrepreneurship schemes (Udyogini, Indira Mahila Shakti, Mukhya Mantri Mahila Utkarsh)"
                    ]
                    record.special_features.women_concessions.append("Verified women entrepreneur government schemes")
                    record.field_sources.setdefault("special_benefits", canon_pdf)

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
        if not rendered or is_icici_waf_or_captcha(rendered) or is_js_rendered_shell(rendered):
            return None
        return rendered

    def run(self) -> ScraperOutput:
        verified_at = utc_now_iso()
        self.errors = []
        self._pdf_text_cache = {}
        self._html_fetch_cache = {}
        all_conflicts: List[Dict[str, Any]] = []

        registry = self.rate_registry or build_icici_registry(self.client, self.errors)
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
                    enrich_icici_product(pdf_rec, registry, all_conflicts)
                    raw_records.append(pdf_rec)
                    for c in set(seed.categories) | set(pdf_rec.category_tags):
                        if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                            accessible_urls_by_cat[c].append(seed.url)
                elif len(self.errors) > err_before:
                    last_err = self.errors[-1]
                    if allow_defer_retry and self._is_transient_error(last_err.get("status_code"), last_err.get("error")):
                        self.errors.pop()
                        transient_retry_seeds.append(seed)
                    else:
                        for c in seed.categories:
                            if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                                inaccessible_urls_by_cat[c].append(seed.url)
                return

            res = self._fetch_html_cached(seed.url, allow_js_fallback=True)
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
                    and not is_icici_waf_or_captcha(html_text or "")
                ):
                    pw_html = self._try_optional_playwright(seed.url)
                    if pw_html:
                        html_text = pw_html
                        final_url = seed.url
                        is_js_rendered = True

            if (res.error and not is_js_rendered) or not _is_valid_html_response(
                res.content_type if not is_js_rendered else "text/html", html_text
            ):
                if res.is_pdf and res.raw_bytes:
                    pdf_seed = SeedSource(url=res.final_url, categories=seed.categories, source_type="pdf", fallback_title=seed.fallback_title)
                    pdf_rec = self._scrape_pdf_seed(pdf_seed, verified_at)
                    if pdf_rec:
                        enrich_icici_product(pdf_rec, registry, all_conflicts)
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
                    if is_icici_waf_or_captcha(html_text or "") and not res.error
                    else (res.error or "Invalid or empty HTML response")
                )
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": err_msg})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            rec = parse_icici_product_html(
                html=html_text or "",
                url=final_url,
                categories=list(seed.categories),
                verified_at=verified_at,
                is_js_rendered=is_js_rendered,
                fallback_title=seed.fallback_title,
            )
            if rec is None:
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": "Non-product marketing/redirected hub page excluded"})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            self._enrich_from_subpages_and_pdfs(rec, icici_canonicalize_url(final_url), all_conflicts)
            enrich_icici_product(rec, registry, all_conflicts)
            raw_records.append(rec)
            for c in set(seed.categories) | set(rec.category_tags):
                if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                    accessible_urls_by_cat[c].append(seed.url)

        for seed in seeds:
            _process_seed(seed, allow_defer_retry=True)

        if transient_retry_seeds:
            self.client.rewarm_session(cooldown_seconds=1.0)
            for retry_seed in transient_retry_seeds[:20]:
                _process_seed(retry_seed, allow_defer_retry=False)

        deduped, duplicates_merged = merge_duplicate_products_with_stats(
            raw_records,
            canonicalize_fn=icici_canonicalize_url,
            shared_rate_urls=ICICI_SHARED_RATE_CHARGE_URLS,
            strip_prefix_pattern=r"^(icici\s+bank\s+|icici\s+)",
        )
        for p in deduped:
            p.compute_missing_fields()
            sanitize_icici_field_sources(p)

        has_disability = any("disability" in p.category_tags for p in deduped)
        effective_not_listed = frozenset() if has_disability else frozenset({"disability"})
        notes = {
            "disability": (
                "Includes official ICICI Bank Government Sponsored Schemes covering Physically Disabled / Divyangjan borrowers (verified via GSS scheme list)."
                if has_disability
                else "No standalone loan scheme page for Persons with Disabilities is listed on official ICICI Bank loan hubs (not_listed)."
            ),
            "women": (
                "Includes Stand-Up India, Personal Loan for Women, Self-Help Groups (SHG), MUDRA, PMAY, "
                "and Government Sponsored Schemes with women entrepreneur coverage."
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
                "effective_date": registry.effective_date,
            },
            rate_sources=list(dict.fromkeys(registry.rate_sources)),
            all_conflicts=all_conflicts,
            categories_filter=self.categories_filter,
            bank_label=ICICI_BANK_NAME,
            base_url=ICICI_BASE_URL,
            shared_rate_charge_urls=ICICI_SHARED_RATE_CHARGE_URLS,
            canonicalize_fn=icici_canonicalize_url,
            allowed_hosts=ICICI_ALLOWED_HOSTS,
            allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
            not_listed_categories=effective_not_listed,
            category_notes_overrides=notes,
        )


def run_icici_scrape(
    output_path: Optional[Path] = None,
    categories_filter: Optional[Sequence[str]] = None,
    enable_playwright_fallback: bool = False,
    discover_from_sitemap: bool = True,
    discover_from_navigation: Optional[bool] = None,
    fetch_product_pdfs: bool = True,
    skip_urls: Optional[Sequence[str]] = None,
    rate_registry: Optional[IciciRateAndChargeRegistry] = None,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
    delay_seconds: float = 0.5,
) -> ScraperOutput:
    client = CanaraHttpClient(
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        delay_seconds=delay_seconds,
        enable_playwright_fallback=enable_playwright_fallback,
        base_url=ICICI_BASE_URL,
        allowed_hosts=ICICI_ALLOWED_HOSTS,
        allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
        warmup_paths=("/personal-banking/loans", "/interest-rate"),
    )
    scraper = IciciScraper(
        client=client,
        categories_filter=categories_filter,
        discover_from_sitemap=discover_from_sitemap,
        discover_from_navigation=discover_from_navigation,
        fetch_product_pdfs=fetch_product_pdfs,
        skip_urls=skip_urls,
        rate_registry=rate_registry,
    )
    output = scraper.run()
    if output_path is not None:
        save_output_json(output, output_path)
    return output


__all__ = [
    "ICICI_SHARED_RATE_CHARGE_URLS",
    "IciciScraper",
    "build_icici_registry",
    "classify_icici_url_categories",
    "load_output_json",
    "run_icici_scrape",
    "save_output_json",
]
