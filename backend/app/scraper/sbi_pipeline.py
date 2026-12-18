"""End-to-end State Bank of India (SBI) BeautifulSoup + PDF scraping pipeline reusing CredVaniAI's shared architecture."""

from __future__ import annotations

import html as html_lib
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.scraper.config import CREDVANIAI_CATEGORIES, SeedSource
from app.scraper.dedup import merge_duplicate_products_with_stats
from app.scraper.html_parser import _clean_text, parse_age_limits
from app.scraper.http_client import (
    CanaraHttpClient,
    is_allowed_host,
    is_js_rendered_shell,
)
from app.scraper.models import LoanProductRecord, ScraperOutput, utc_now_iso
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.pipeline import _assemble_scraper_output, load_output_json, save_output_json
from app.scraper.sbi_config import (
    SBI_ALLOWED_HOSTS,
    SBI_ALLOWED_SUFFIXES,
    SBI_BANK_NAME,
    SBI_BASE_URL,
    SBI_CHARGE_PAGE_URLS,
    SBI_CURATED_SEEDS,
    SBI_DISCOVERY_INDEX_URLS,
    SBI_NOT_LISTED_CATEGORIES,
    SBI_PORTAL_BASE_URL,
    SBI_RATE_PAGE_URLS,
    SBI_SITEMAP_URLS,
    SBI_URL_CATEGORY_KEYWORDS,
)
from app.scraper.sbi_parser import (
    _SBI_CATEGORY_HUB_PATHS,
    SbiRateAndChargeRegistry,
    _date_sort_key,
    _parse_sbi_income_limits,
    enrich_sbi_product,
    extract_sbi_rate_card_images,
    is_sbi_boilerplate_url,
    is_sbi_waf_or_captcha,
    ocr_sbi_rate_card_image,
    parse_sbi_agri_rates_pdf,
    parse_sbi_credit_card_kfs_pdf,
    parse_sbi_eblr_html,
    parse_sbi_home_card_text,
    parse_sbi_mclr_html,
    parse_sbi_penal_charges_html,
    parse_sbi_processing_fees_html,
    parse_sbi_product_html,
    parse_sbi_product_pdf,
    parse_sbi_scheme_rates_html,
    sanitize_sbi_field_sources,
    sbi_canonicalize_url,
)

logger = logging.getLogger(__name__)

SBI_SHARED_RATE_CHARGE_URLS = {
    sbi_canonicalize_url(u)
    for u in list(SBI_RATE_PAGE_URLS.values()) + list(SBI_CHARGE_PAGE_URLS.values())
}


def classify_sbi_url_categories(url: str) -> List[str]:
    normalized = re.sub(r"[_+]+", "-", url.lower())
    return [
        cat
        for cat, keywords in SBI_URL_CATEGORY_KEYWORDS.items()
        if any(kw in normalized for kw in keywords)
    ]


def _is_sbi_pdf_link(url: str) -> bool:
    clean = url.lower().split("?")[0]
    return clean.endswith(".pdf") or ("/documents/" in url.lower() and ".pdf" in url.lower())


def _is_valid_html_response(content_type: str, text: Optional[str]) -> bool:
    if not text or not text.strip():
        return False
    ct = (content_type or "").lower()
    if ct and not any(tok in ct for tok in ("html", "xhtml", "text/", "xml", "json")):
        return False
    if is_sbi_waf_or_captcha(text):
        return False
    return True


def _resolve_live_agri_pdf_url(client: CanaraHttpClient, fallback_url: str) -> str:
    """Discover the latest official SBI Agriculture Interest Structure PDF URL from agri_segment."""
    seg_url = SBI_RATE_PAGE_URLS.get("agri_segment")
    if not seg_url:
        return fallback_url
    res = client.fetch(seg_url, allow_js_fallback=False)
    if res.error or not _is_valid_html_response(res.content_type, res.text):
        return fallback_url
    soup = BeautifulSoup(res.text or "", "html.parser")
    best_url = fallback_url
    best_score = (-1, 0, 0, 0)
    base = res.final_url or seg_url
    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if ".pdf" not in href.lower():
            continue
        txt = _clean_text(a.get_text(" "))
        comb = f"{txt} {href}".lower()
        if not any(kw in comb for kw in ("interest", "structure", "agri", "rate")):
            continue
        full = urljoin(base, html_lib.unescape(href))
        if not is_allowed_host(full, SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES):
            continue
        dkey = _date_sort_key(f"{txt} {href}")
        is_struct = 1 if ("interest" in comb and "structure" in comb) else 0
        score = (is_struct, dkey[0], dkey[1], dkey[2])
        if score > best_score:
            best_score = score
            best_url = full
    return best_url


def build_sbi_registry(
    client: CanaraHttpClient,
    errors: List[Dict[str, Any]],
    image_ocr_fn: Optional[Callable[[bytes, Optional[str]], Optional[str]]] = None,
) -> SbiRateAndChargeRegistry:
    registry = SbiRateAndChargeRegistry()

    def _update_effective_date(candidate: Optional[str]) -> None:
        if not candidate:
            return
        cand_key = _date_sort_key(candidate)
        if cand_key[0] and cand_key[0] <= 2023:
            return
        if not registry.effective_date or cand_key > _date_sort_key(registry.effective_date):
            registry.effective_date = candidate

    def _merge_scheme_entry(pkey: str, entry: Any) -> None:
        if getattr(entry, "is_historical", False):
            return
        existing = registry.scheme_rates.get(pkey)
        if existing is None:
            registry.scheme_rates[pkey] = entry
        elif _date_sort_key(entry.effective_date) > _date_sort_key(existing.effective_date):
            registry.scheme_rates[pkey] = entry

    default_key_map = {
        "home_rates": "home loan",
        "personal_rates": "xpress credit",
        "auto_rates": "sbi car loan",
        "education_rates": "sbi student loan",
        "securities_rates": None,
        "sme_segment": None,
        "sme_range": None,
    }

    for key, url in SBI_RATE_PAGE_URLS.items():
        if key in {"agri_segment", "credit_card_mitc_page"}:
            continue
        target_url = _resolve_live_agri_pdf_url(client, url) if key == "agri_roi_pdf" else url
        res = client.fetch(target_url, allow_js_fallback=False)
        canon = sbi_canonicalize_url(res.final_url or target_url)

        if key in {"agri_roi_pdf", "credit_card_kfs_pdf"}:
            if not res.is_pdf or not res.raw_bytes:
                err_msg = res.error or "SBI rate PDF unavailable"
                logger.warning("SBI rate PDF fetch failed (%s): %s", target_url, err_msg)
                errors.append({"url": target_url, "stage": "rate_registry", "status_code": res.status_code, "error": err_msg})
                continue
            registry.rate_sources.append(canon)
            if key == "credit_card_kfs_pdf":
                registry.credit_card_kfs = parse_sbi_credit_card_kfs_pdf(res.raw_bytes, source_url=canon)
            else:
                parsed = parse_sbi_agri_rates_pdf(res.raw_bytes, source_url=canon)
                _update_effective_date(parsed.get("effective_date"))
                for pkey, entry in (parsed.get("entries") or {}).items():
                    _merge_scheme_entry(pkey, entry)
            continue

        if res.error or not _is_valid_html_response(res.content_type, res.text):
            err_msg = res.error or ("WAF/CAPTCHA challenge" if is_sbi_waf_or_captcha(res.text) else "SBI rate page unavailable")
            logger.warning("SBI rate page fetch failed (%s): %s", target_url, err_msg)
            errors.append({"url": target_url, "stage": "rate_registry", "status_code": res.status_code, "error": err_msg})
            continue

        registry.rate_sources.append(canon)
        html_txt = res.text or ""
        if key == "eblr":
            eb = parse_sbi_eblr_html(html_txt, source_url=canon)
            registry.eblr_pct = eb.get("eblr_pct")
            registry.rllr_pct = eb.get("rllr_pct")
            _update_effective_date(eb.get("effective_date"))
        elif key == "mclr":
            mc = parse_sbi_mclr_html(html_txt, source_url=canon)
            registry.mclr_tenors = mc.get("tenors") or {}
            _update_effective_date(mc.get("effective_date"))
        elif key == "home_rates":
            parsed_html = parse_sbi_scheme_rates_html(html_txt, source_url=canon, default_key=default_key_map.get(key))
            if not parsed_html.get("is_historical"):
                _update_effective_date(parsed_html.get("effective_date"))
                for pkey, entry in (parsed_html.get("entries") or {}).items():
                    _merge_scheme_entry(pkey, entry)

            ocr_texts: List[str] = []
            for img_url in extract_sbi_rate_card_images(html_txt, base_url=canon):
                img_res = client.fetch(img_url, allow_js_fallback=False)
                if img_res.error or not img_res.raw_bytes:
                    errors.append(
                        {
                            "url": img_url,
                            "stage": "rate_card_image",
                            "status_code": img_res.status_code,
                            "error": img_res.error or "Empty rate card image payload",
                        }
                    )
                    continue
                img_canon = sbi_canonicalize_url(img_res.final_url or img_url)
                if img_canon not in registry.rate_sources:
                    registry.rate_sources.append(img_canon)
                ocr_txt = ocr_sbi_rate_card_image(img_res.raw_bytes, source_url=img_canon, ocr_fn=image_ocr_fn)
                if ocr_txt:
                    ocr_texts.append(ocr_txt)

            card_parsed = parse_sbi_home_card_text(
                "\n".join(ocr_texts),
                source_url=canon,
                html_fallback=html_txt,
            )
            _update_effective_date(card_parsed.get("effective_date"))
            if card_parsed.get("eblr_pct") and registry.eblr_pct is None:
                registry.eblr_pct = card_parsed["eblr_pct"]
            for pkey, entry in (card_parsed.get("entries") or {}).items():
                registry.scheme_rates[pkey] = entry
        else:
            parsed = parse_sbi_scheme_rates_html(html_txt, source_url=canon, default_key=default_key_map.get(key))
            if parsed.get("is_historical"):
                continue
            _update_effective_date(parsed.get("effective_date"))
            for pkey, entry in (parsed.get("entries") or {}).items():
                _merge_scheme_entry(pkey, entry)

    for key, url in SBI_CHARGE_PAGE_URLS.items():
        res = client.fetch(url, allow_js_fallback=False)
        canon = sbi_canonicalize_url(res.final_url or url)
        if key == "home_processing_fee_pdf":
            if not res.is_pdf or not res.raw_bytes:
                err_msg = res.error or "SBI home processing fee PDF unavailable"
                logger.warning("SBI charge PDF fetch failed (%s): %s", url, err_msg)
                errors.append({"url": url, "stage": "rate_registry", "status_code": res.status_code, "error": err_msg})
                continue
            registry.rate_sources.append(canon)
            extracted = extract_pdf_content(res.raw_bytes)
            if extracted.text:
                registry.processing_fees.setdefault(
                    "home loan",
                    {
                        "scheme": "Home Loan Processing Fees",
                        "processing_fees": " ".join(extracted.text.split())[:350],
                        "gst_applicable": "gst" in extracted.text.lower(),
                        "gst_note": "GST applicable as per SBI Home Loan fee card" if "gst" in extracted.text.lower() else None,
                        "source_url": canon,
                    },
                )
            continue

        if res.error or not _is_valid_html_response(res.content_type, res.text):
            err_msg = res.error or "SBI charge page unavailable"
            logger.warning("SBI charge page fetch failed (%s): %s", url, err_msg)
            errors.append({"url": url, "stage": "rate_registry", "status_code": res.status_code, "error": err_msg})
            continue

        registry.rate_sources.append(canon)
        if key == "processing_fees":
            parsed_fees = parse_sbi_processing_fees_html(res.text or "", source_url=canon)
            registry.processing_fees.update(parsed_fees)
        elif key == "penal_charges":
            registry.penal_charges = parse_sbi_penal_charges_html(res.text or "", source_url=canon)

    return registry


class SbiScraper:
    """Modular BeautifulSoup + PDF scraper for official State Bank of India (SBI) loan schemes."""

    def __init__(
        self,
        client: Optional[CanaraHttpClient] = None,
        categories_filter: Optional[Sequence[str]] = None,
        discover_from_sitemap: bool = True,
        discover_from_navigation: Optional[bool] = None,
        fetch_product_pdfs: bool = True,
        skip_urls: Optional[Sequence[str]] = None,
        rate_registry: Optional[SbiRateAndChargeRegistry] = None,
        playwright_fetcher: Optional[Callable[[str], Optional[str]]] = None,
        image_ocr_fn: Optional[Callable[[bytes, Optional[str]], Optional[str]]] = None,
    ) -> None:
        self.client = client or CanaraHttpClient(
            base_url=SBI_PORTAL_BASE_URL,
            allowed_hosts=SBI_ALLOWED_HOSTS,
            allowed_suffixes=SBI_ALLOWED_SUFFIXES,
            warmup_paths=("/web/personal-banking/home", "/web/interest-rates/interest-rates/loan-schemes-interest-rates"),
        )
        self.categories_filter = set(categories_filter) if categories_filter else None
        self.discover_from_sitemap = discover_from_sitemap
        self.discover_from_navigation = (
            discover_from_sitemap if discover_from_navigation is None else discover_from_navigation
        )
        self.fetch_product_pdfs = fetch_product_pdfs
        self.skip_urls = {sbi_canonicalize_url(u) for u in skip_urls} if skip_urls else set()
        self.rate_registry = rate_registry
        self.playwright_fetcher = playwright_fetcher
        self.image_ocr_fn = image_ocr_fn
        self.errors: List[Dict[str, Any]] = []
        self._pdf_record_cache: Dict[str, Tuple[str, Optional[str], Optional[LoanProductRecord]]] = {}

    def _register_discovered_url(
        self,
        raw_url: str,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: set,
        label: Optional[str] = None,
        base_url: str = SBI_PORTAL_BASE_URL,
    ) -> None:
        if not raw_url or raw_url.startswith("#") or raw_url.lower().startswith(("javascript:", "mailto:", "tel:")):
            return
        full = sbi_canonicalize_url(urljoin(base_url, html_lib.unescape(raw_url.strip())))
        if full in non_product_hubs or is_sbi_boilerplate_url(full):
            return
        if not is_allowed_host(full, SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES):
            return
        # Skip raw portal apply-only URLs during product discovery (those are application CTA destinations, not product pages)
        low = full.lower()
        if any(host in low for host in ("onlineapply.sbi", "emudra.sbi", "raas.sbi", "pmvidyalaxmi.co.in", "jansamarth.in")):
            return
        cats = classify_sbi_url_categories(full)
        if not cats:
            return
        is_pdf = _is_sbi_pdf_link(full)
        if full in url_map:
            existing_cats, stype, ftitle = url_map[full]
            url_map[full] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or label)
        else:
            url_map[full] = (cats, "pdf" if is_pdf else "html", label)

    def discover_sources(self) -> List[SeedSource]:
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]] = {}

        curated_canons = {sbi_canonicalize_url(s.url) for s in SBI_CURATED_SEEDS}
        non_product_hubs = (
            {sbi_canonicalize_url(u) for u in SBI_DISCOVERY_INDEX_URLS}
            | {sbi_canonicalize_url(f"{SBI_PORTAL_BASE_URL}{p}") for p in _SBI_CATEGORY_HUB_PATHS}
            | {sbi_canonicalize_url(f"{SBI_BASE_URL}/"), sbi_canonicalize_url(f"{SBI_PORTAL_BASE_URL}/")}
            | SBI_SHARED_RATE_CHARGE_URLS
        ) - curated_canons

        for seed in SBI_CURATED_SEEDS:
            canon = sbi_canonicalize_url(seed.url)
            cats = list(seed.categories)
            if canon in url_map:
                existing_cats, stype, ftitle = url_map[canon]
                url_map[canon] = (list(dict.fromkeys(existing_cats + cats)), stype, ftitle or seed.fallback_title)
            else:
                url_map[canon] = (cats, seed.source_type, seed.fallback_title)

        if self.discover_from_sitemap:
            self._discover_from_sitemaps(url_map, non_product_hubs)
        if self.discover_from_navigation:
            self._discover_from_navigation_and_index_pages(url_map, non_product_hubs)

        buckets: Dict[str, List[SeedSource]] = {cat: [] for cat in CREDVANIAI_CATEGORIES}
        extra_bucket: List[SeedSource] = []
        for url, (cats, stype, ftitle) in url_map.items():
            if self.categories_filter and not (set(cats) & self.categories_filter):
                continue
            if self.skip_urls and sbi_canonicalize_url(url) in self.skip_urls:
                continue
            seed_obj = SeedSource(url=url, categories=tuple(cats), source_type=stype, fallback_title=ftitle)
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

    def _ingest_sitemap_xml(
        self,
        xml_text: str,
        sitemap_url: str,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: set,
        depth: int = 0,
    ) -> None:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            logger.warning("SBI sitemap XML parse error (%s): %s", sitemap_url, exc)
            self.errors.append({"url": sitemap_url, "stage": "sitemap", "status_code": 200, "error": f"XML parse error: {exc}"})
            return

        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        if depth == 0:
            child_sitemaps = [
                loc.text.strip()
                for loc in (root.findall(".//sm:sitemap/sm:loc", ns) or root.findall(".//sitemap/loc"))
                if loc.text
            ]
            for child_url in child_sitemaps[:8]:
                if not is_allowed_host(child_url, SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES):
                    continue
                res = self.client.fetch(child_url, allow_js_fallback=False)
                if res.text:
                    self._ingest_sitemap_xml(res.text, child_url, url_map, non_product_hubs, depth=1)
                elif res.error:
                    self.errors.append({"url": child_url, "stage": "sitemap", "status_code": res.status_code, "error": res.error})

        for loc in root.findall(".//sm:url/sm:loc", ns) + root.findall(".//sm:loc", ns) + root.findall(".//loc"):
            if not loc.text:
                continue
            raw_u = loc.text.strip()
            if ".xml" in raw_u:
                continue
            self._register_discovered_url(raw_u, url_map, non_product_hubs)

    def _discover_from_sitemaps(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: set,
    ) -> None:
        for sm_url in SBI_SITEMAP_URLS:
            res = self.client.fetch(sm_url, allow_js_fallback=False)
            if res.text and "<" in res.text and not is_sbi_waf_or_captcha(res.text):
                self._ingest_sitemap_xml(res.text, sm_url, url_map, non_product_hubs, depth=0)
                return
            if res.error:
                logger.warning("SBI sitemap fetch failed (%s): %s", sm_url, res.error)
                self.errors.append({"url": sm_url, "stage": "sitemap", "status_code": res.status_code, "error": res.error})

    def _discover_from_navigation_and_index_pages(
        self,
        url_map: Dict[str, Tuple[List[str], str, Optional[str]]],
        non_product_hubs: set,
    ) -> None:
        """Discover official SBI loan & PDF URLs from navigation menus, /web/home/sitemap, and category hubs."""
        for idx_url in SBI_DISCOVERY_INDEX_URLS:
            res = self.client.fetch(idx_url)
            if res.error or not _is_valid_html_response(res.content_type, res.text):
                err_msg = res.error or "SBI navigation/index unavailable"
                logger.warning("SBI navigation/index fetch failed (%s): %s", idx_url, err_msg)
                self.errors.append({"url": idx_url, "stage": "discovery_index", "status_code": res.status_code, "error": err_msg})
                continue

            soup = BeautifulSoup(res.text or "", "html.parser")
            for nav_a in soup.select("header a[href], nav a[href], .mega-menu a[href], .navbar a[href]"):
                label = " ".join(nav_a.get_text(" ", strip=True).split()) or None
                self._register_discovered_url(nav_a["href"], url_map, non_product_hubs, label=label)

            for chrome in soup.select("footer, .footer, .cookie-banner, .consent-banner, .rates-panel-wrapper"):
                chrome.decompose()

            for a in soup.find_all("a", href=True):
                label = " ".join(a.get_text(" ", strip=True).split()) or None
                self._register_discovered_url(a["href"], url_map, non_product_hubs, label=label)

    def _merge_pdf_record_fields(
        self,
        record: LoanProductRecord,
        pdf_rec: Optional[LoanProductRecord],
        pdf_text: Optional[str],
        final_pdf_url: str,
    ) -> None:
        if not pdf_text and pdf_rec is None:
            return
        if "pdf" not in record.extraction_method:
            record.extraction_method = f"{record.extraction_method}+pdf"
        if not record.published_effective_date:
            record.published_effective_date = (
                (pdf_rec.published_effective_date if pdf_rec else None)
                or (parse_pdf_effective_date(pdf_text) if pdf_text else None)
            )

        parsed_age = pdf_rec.age_limits if pdf_rec else parse_age_limits(pdf_text or "", source_url=final_pdf_url)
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
                record.field_sources.setdefault("age_limits", final_pdf_url)

        parsed_inc = pdf_rec.income_limits if pdf_rec else _parse_sbi_income_limits(pdf_text or "")
        if (
            record.income_limits.min_monthly_income_inr is None
            and record.income_limits.min_annual_income_inr is None
            and (
                parsed_inc.min_monthly_income_inr is not None
                or parsed_inc.min_annual_income_inr is not None
                or (not record.income_limits.raw_text and parsed_inc.raw_text)
            )
        ):
            record.income_limits = parsed_inc
            record.field_sources.setdefault("income_limits", final_pdf_url)

        if pdf_rec is None:
            return

        if (
            record.loan_amount.min_amount_inr is None
            and record.loan_amount.max_amount_inr is None
            and record.loan_amount.no_upper_limit is None
            and (
                pdf_rec.loan_amount.min_amount_inr is not None
                or pdf_rec.loan_amount.max_amount_inr is not None
                or pdf_rec.loan_amount.no_upper_limit is not None
                or (not record.loan_amount.raw_text and pdf_rec.loan_amount.raw_text)
            )
        ):
            record.loan_amount = pdf_rec.loan_amount
            record.field_sources.setdefault("loan_amount", final_pdf_url)
        elif pdf_rec.loan_amount.special_purpose_limits:
            existing_spl = {(d.get("purpose"), d.get("max_amount_inr")) for d in record.loan_amount.special_purpose_limits}
            for d in pdf_rec.loan_amount.special_purpose_limits:
                if (d.get("purpose"), d.get("max_amount_inr")) not in existing_spl:
                    record.loan_amount.special_purpose_limits.append(d)

        if (
            record.interest_rate.min_rate_pct is None
            and record.interest_rate.max_rate_pct is None
            and (
                pdf_rec.interest_rate.min_rate_pct is not None
                or pdf_rec.interest_rate.max_rate_pct is not None
                or (not record.interest_rate.raw_text and pdf_rec.interest_rate.raw_text)
            )
        ):
            record.interest_rate = pdf_rec.interest_rate
            record.field_sources.setdefault("interest_rate", final_pdf_url)

        if (
            record.repayment_tenure.min_months is None
            and record.repayment_tenure.max_months is None
            and (
                pdf_rec.repayment_tenure.min_months is not None
                or pdf_rec.repayment_tenure.max_months is not None
                or (not record.repayment_tenure.raw_text and pdf_rec.repayment_tenure.raw_text)
            )
        ):
            record.repayment_tenure = pdf_rec.repayment_tenure
            record.field_sources.setdefault("repayment_tenure", final_pdf_url)

        if not record.processing_fees and pdf_rec.processing_fees:
            record.processing_fees = pdf_rec.processing_fees
            record.charges.processing_fees = record.charges.processing_fees or pdf_rec.charges.processing_fees
            record.field_sources.setdefault("processing_fees", final_pdf_url)
        if not record.charges.gst_applicable and pdf_rec.charges.gst_applicable:
            record.charges.gst_applicable = pdf_rec.charges.gst_applicable
            record.charges.gst_note = record.charges.gst_note or pdf_rec.charges.gst_note

        if (
            record.collateral_requirements.is_collateral_required is None
            and not record.collateral_requirements.raw_text
            and (
                pdf_rec.collateral_requirements.is_collateral_required is not None
                or pdf_rec.collateral_requirements.raw_text
            )
        ):
            record.collateral_requirements = pdf_rec.collateral_requirements

        if not record.eligibility_criteria and pdf_rec.eligibility_criteria:
            record.eligibility_criteria = pdf_rec.eligibility_criteria
            record.field_sources.setdefault("eligibility_criteria", final_pdf_url)

        if not record.required_documents and pdf_rec.required_documents:
            record.required_documents = pdf_rec.required_documents
            record.documents_breakdown = pdf_rec.documents_breakdown
            record.field_sources.setdefault("required_documents", final_pdf_url)

        if pdf_rec.special_benefits:
            existing_b = list(record.special_benefits or [])
            seen_b = {b.lower() for b in existing_b}
            added_b = False
            for b in pdf_rec.special_benefits:
                if b.lower() not in seen_b:
                    seen_b.add(b.lower())
                    existing_b.append(b)
                    added_b = True
            if existing_b:
                record.special_benefits = existing_b[:8]
                if added_b:
                    record.field_sources.setdefault("special_benefits", final_pdf_url)

    def _enrich_linked_pdfs(self, record: LoanProductRecord) -> None:
        if not self.fetch_product_pdfs or not record.source_pdfs:
            return
        for pdf_url in record.source_pdfs[:3]:
            if pdf_url in SBI_SHARED_RATE_CHARGE_URLS or is_sbi_boilerplate_url(pdf_url):
                continue
            if pdf_url in self._pdf_record_cache:
                final_pdf_url, pdf_text, pdf_rec = self._pdf_record_cache[pdf_url]
            else:
                pdf_res = self.client.fetch(pdf_url, allow_js_fallback=False)
                if not pdf_res.is_pdf or not pdf_res.raw_bytes:
                    err_msg = pdf_res.error or "Linked PDF unavailable or invalid PDF payload"
                    logger.warning("SBI linked PDF fetch failed (%s): %s", pdf_url, err_msg)
                    self.errors.append({"url": pdf_url, "stage": "linked_pdf", "status_code": pdf_res.status_code, "error": err_msg})
                    self._pdf_record_cache[pdf_url] = (pdf_url, None, None)
                    continue
                extracted = extract_pdf_content(pdf_res.raw_bytes)
                final_pdf_url = sbi_canonicalize_url(pdf_res.final_url)
                pdf_text = extracted.text or None
                pdf_rec = parse_sbi_product_pdf(
                    pdf_res.raw_bytes,
                    url=final_pdf_url,
                    categories=list(record.category_tags),
                    verified_at=record.verified_at,
                    fallback_title=record.loan_name,
                )
                self._pdf_record_cache[pdf_url] = (final_pdf_url, pdf_text, pdf_rec)

            self._merge_pdf_record_fields(record, pdf_rec, pdf_text, final_pdf_url)

    def _scrape_pdf_seed(self, seed: SeedSource, verified_at: str) -> Optional[LoanProductRecord]:
        res = self.client.fetch(seed.url, allow_js_fallback=False)
        if res.error or not res.is_pdf or not res.raw_bytes:
            err_msg = res.error or "Empty or invalid PDF payload"
            logger.warning("SBI product PDF fetch failed (%s): %s", seed.url, err_msg)
            self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": err_msg})
            return None
        rec = parse_sbi_product_pdf(
            res.raw_bytes,
            url=res.final_url,
            categories=list(seed.categories),
            verified_at=verified_at,
            fallback_title=seed.fallback_title,
        )
        if rec is None:
            logger.warning("SBI product PDF parse yielded no content (%s)", seed.url)
            self.errors.append({"url": seed.url, "stage": "product_pdf", "status_code": res.status_code, "error": "Unable to parse PDF content"})
        return rec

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
        if not rendered or is_sbi_waf_or_captcha(rendered) or is_js_rendered_shell(rendered):
            return None
        return rendered

    def run(self) -> ScraperOutput:
        verified_at = utc_now_iso()
        self.errors = []
        self._pdf_record_cache = {}
        all_conflicts: List[Dict[str, Any]] = []

        registry = self.rate_registry or build_sbi_registry(self.client, self.errors, image_ocr_fn=self.image_ocr_fn)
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
                    enrich_sbi_product(pdf_rec, registry, all_conflicts)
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

            res = self.client.fetch(seed.url, allow_js_fallback=True)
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
                    and "captcha" not in (res.error or "").lower()
                    and not is_sbi_waf_or_captcha(html_text or "")
                ):
                    pw_html = self._try_optional_playwright(seed.url)
                    if pw_html:
                        html_text = pw_html
                        final_url = seed.url
                        is_js_rendered = True

            if (res.error and not is_js_rendered) or not _is_valid_html_response(res.content_type if not is_js_rendered else "text/html", html_text):
                if res.is_pdf and res.raw_bytes:
                    pdf_seed = SeedSource(url=res.final_url, categories=seed.categories, source_type="pdf", fallback_title=seed.fallback_title)
                    pdf_rec = self._scrape_pdf_seed(pdf_seed, verified_at)
                    if pdf_rec:
                        enrich_sbi_product(pdf_rec, registry, all_conflicts)
                        raw_records.append(pdf_rec)
                        for c in set(seed.categories) | set(pdf_rec.category_tags):
                            if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                                accessible_urls_by_cat[c].append(seed.url)
                        return
                if allow_defer_retry and self._is_transient_error(status_code, res.error):
                    transient_retry_seeds.append(seed)
                    return
                err_msg = (
                    "WAF Request Rejected block encountered (not bypassed)"
                    if is_sbi_waf_or_captcha(html_text or "") and not res.error
                    else (res.error or "Invalid or empty HTML response")
                )
                logger.warning("SBI product HTML fetch failed (%s): %s", seed.url, err_msg)
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": err_msg})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            rec = parse_sbi_product_html(
                html=html_text or "",
                url=final_url,
                categories=list(seed.categories),
                verified_at=verified_at,
                is_js_rendered=is_js_rendered,
                fallback_title=seed.fallback_title,
            )
            if rec is None:
                logger.info("SBI excluded non-product/rejected page (%s)", seed.url)
                self.errors.append({"url": seed.url, "stage": "product_html", "status_code": status_code, "error": "Non-product marketing/rejected page excluded"})
                for c in seed.categories:
                    if c in inaccessible_urls_by_cat and seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(seed.url)
                return

            self._enrich_linked_pdfs(rec)
            enrich_sbi_product(rec, registry, all_conflicts)
            raw_records.append(rec)
            for c in set(seed.categories) | set(rec.category_tags):
                if c in accessible_urls_by_cat and seed.url not in accessible_urls_by_cat[c]:
                    accessible_urls_by_cat[c].append(seed.url)

        for seed in seeds:
            _process_seed(seed, allow_defer_retry=True)

        if transient_retry_seeds:
            priority_retries = [
                s for s in transient_retry_seeds
                if any(not accessible_urls_by_cat.get(c) for c in s.categories)
            ]
            other_retries = [s for s in transient_retry_seeds if s not in priority_retries]
            ordered_retries = priority_retries + other_retries[:20]
            self.client.rewarm_session(cooldown_seconds=1.5)
            for retry_seed in ordered_retries:
                _process_seed(retry_seed, allow_defer_retry=False)
            for skipped_seed in other_retries[20:]:
                self.errors.append({"url": skipped_seed.url, "stage": "product_html", "status_code": 0, "error": "Transient error deferred beyond retry budget"})
                for c in skipped_seed.categories:
                    if c in inaccessible_urls_by_cat and skipped_seed.url not in inaccessible_urls_by_cat[c]:
                        inaccessible_urls_by_cat[c].append(skipped_seed.url)

        deduped, duplicates_merged = merge_duplicate_products_with_stats(
            raw_records,
            canonicalize_fn=sbi_canonicalize_url,
            shared_rate_urls=SBI_SHARED_RATE_CHARGE_URLS,
        )
        for p in deduped:
            p.compute_missing_fields()
            sanitize_sbi_field_sources(p)

        has_disability = any("disability" in p.category_tags for p in deduped)
        effective_not_listed = frozenset() if has_disability else SBI_NOT_LISTED_CATEGORIES
        notes = {
            "disability": (
                "Includes official SBI loan schemes with verified Divyangjan/disability provisions."
                if has_disability
                else "No standalone loan scheme page for Persons with Disabilities is listed on official SBI loan hubs (not_listed)."
            ),
            "women": (
                "Includes SBI Asmita (SME Loan to Women Entrepreneurs), Stand-Up India, Mudra/PMEGP, "
                "and schemes with verified women/girl student provisions."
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
                "eblr_pct": registry.eblr_pct,
                "rllr_pct": registry.rllr_pct,
                "mclr_tenors": registry.mclr_tenors,
                "effective_date": registry.effective_date,
            },
            rate_sources=list(dict.fromkeys(registry.rate_sources)),
            all_conflicts=all_conflicts,
            categories_filter=self.categories_filter,
            bank_label=SBI_BANK_NAME,
            base_url=SBI_BASE_URL,
            shared_rate_charge_urls=SBI_SHARED_RATE_CHARGE_URLS,
            canonicalize_fn=sbi_canonicalize_url,
            allowed_hosts=SBI_ALLOWED_HOSTS,
            allowed_suffixes=SBI_ALLOWED_SUFFIXES,
            not_listed_categories=effective_not_listed,
            category_notes_overrides=notes,
        )


def run_sbi_scrape(
    output_path: Optional[Path] = None,
    categories_filter: Optional[Sequence[str]] = None,
    enable_playwright_fallback: bool = False,
    discover_from_sitemap: bool = True,
    discover_from_navigation: Optional[bool] = None,
    fetch_product_pdfs: bool = True,
    skip_urls: Optional[Sequence[str]] = None,
    rate_registry: Optional[SbiRateAndChargeRegistry] = None,
    timeout_seconds: float = 15.0,
    max_retries: int = 2,
    delay_seconds: float = 0.75,
) -> ScraperOutput:
    client = CanaraHttpClient(
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
        delay_seconds=delay_seconds,
        enable_playwright_fallback=enable_playwright_fallback,
        base_url=SBI_PORTAL_BASE_URL,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
        warmup_paths=("/web/personal-banking/home", "/web/interest-rates/interest-rates/loan-schemes-interest-rates"),
    )
    scraper = SbiScraper(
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
    "SBI_SHARED_RATE_CHARGE_URLS",
    "SbiScraper",
    "build_sbi_registry",
    "classify_sbi_url_categories",
    "load_output_json",
    "run_sbi_scrape",
    "save_output_json",
]
