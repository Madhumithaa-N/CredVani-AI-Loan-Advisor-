"""HTML, rate-table, PDF, and subpage parser for official Union Bank of India loan pages."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Comment, Tag

from app.scraper.html_parser import (
    _categorize_documents,
    _clean_text,
    _extract_collateral_info,
    _extract_employment_and_customer_details,
    _extract_special_features,
    _parse_indian_currency_to_inr,
    extract_gst_details,
    parse_age_limits,
    parse_income_limits,
    parse_repayment_tenure,
)
from app.scraper.http_client import is_captcha_challenge
from app.scraper.models import (
    ApplicationDetails,
    ChargesInfo,
    DocumentsBreakdown,
    InterestRateInfo,
    LoanAmountRange,
    LoanProductRecord,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.union_bank_config import (
    UBI_ALLOWED_HOSTS,
    UBI_ALLOWED_SUFFIXES,
    UBI_BANK_ID,
    UBI_BANK_NAME,
    UBI_BASE_URL,
    UBI_BOILERPLATE_PATTERNS,
    UBI_CANONICAL_HOSTS,
    UBI_CANONICAL_PATH_ALIASES,
    UBI_CATEGORY_HUB_PATHS,
    UBI_NOISE_PATTERNS,
    UBI_NON_APPLY_PATHS,
    UBI_SEO_CLONE_PATTERNS,
    UBI_SUBPAGE_SUFFIXES,
    UBI_TAB_ALIASES,
)
from app.scraper.validator import (
    canonicalize_url,
    record_rate_conflict_if_any,
    validate_application_url,
)

_UBI_NOISE_RES = tuple(re.compile(p, re.I) for p in UBI_NOISE_PATTERNS)


@dataclass
class UbiRateEntry:
    product_key: str
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None
    effective_date: Optional[str] = None
    slabs: List[Dict[str, Any]] = field(default_factory=list)
    women_concession_pct: Optional[float] = None
    raw_text: Optional[str] = None
    source_url: Optional[str] = None
    processing_fees: Optional[str] = None
    prepayment_rules: Optional[str] = None
    foreclosure_charges: Optional[str] = None
    gst_applicable: Optional[bool] = None
    gst_note: Optional[str] = None


@dataclass
class UbiRateAndChargeRegistry:
    entries: Dict[str, UbiRateEntry] = field(default_factory=dict)
    eblr_pct: Optional[float] = None
    mclr_overnight_pct: Optional[float] = None
    mclr_1m_pct: Optional[float] = None
    mclr_3m_pct: Optional[float] = None
    mclr_6m_pct: Optional[float] = None
    mclr_1yr_pct: Optional[float] = None
    mclr_2yr_pct: Optional[float] = None
    mclr_3yr_pct: Optional[float] = None
    base_rate_pct: Optional[float] = None
    bplr_pct: Optional[float] = None
    effective_date: Optional[str] = None

    def match_for_product(self, record: LoanProductRecord) -> Optional[UbiRateEntry]:
        combined = f"{record.loan_name.lower()} {' '.join(record.source_urls).lower()}"
        rules: Tuple[Tuple[Tuple[str, ...], str], ...] = (
            (("union home", "union-home", "union awas", "union-awas", "pmay", "pradhan mantri awas"), "home_loan"),
            (("ashiyana", "union personal", "union-personal", "digital personal"), "personal_loan"),
            (("education", "skill loan", "skill-loan"), "education_loan"),
            (("two wheeler", "two-wheeler"), "two_wheeler_loan"),
            (("green miles", "green-miles", "used car", "used-car"), "vehicle_loan"),
            (("union miles", "union-miles", "vehicle", "car loan"), "vehicle_loan"),
            (("krishi kamdhenu", "kamdhenu"), "gold_agri"),
            (("msme gold", "msme-gold"), "gold_msme"),
            (("swarna shakti", "swarna-shakti", "gold loan", "gold-loan"), "gold_retail"),
            (("reverse mortgage", "reverse-mortgage"), "reverse_mortgage"),
            (("mortgage sod", "mortgage-sod"), "mortgage_sod"),
            (("mortgage", "loan against property"), "mortgage_loan"),
            (("nari shakti", "nari-shakti"), "nari_shakti"),
            (("msme", "yuva shakti", "contractor", "mudra", "pmegp", "cgtmse", "stand-up"), "msme_loan"),
            (("kisan credit", "kcc", "kisan pushpak", "dairy", "shg"), "agri_loan"),
        )
        for tokens, key in rules:
            if any(t in combined for t in tokens) and key in self.entries:
                return self.entries[key]

        cat_map = {
            "home": "home_loan",
            "personal": "personal_loan",
            "education": "education_loan",
            "vehicle": "vehicle_loan",
            "gold": "gold_retail",
            "lap": "mortgage_loan",
            "business": "msme_loan",
            "women": "nari_shakti",
            "agriculture": "agri_loan",
        }
        fallback = cat_map.get(record.primary_category)
        if fallback and fallback in self.entries:
            return self.entries[fallback]
        return None


def ubi_canonicalize_url(url: str) -> str:
    canon = canonicalize_url(
        url,
        base_url=UBI_BASE_URL,
        canonical_hosts=UBI_CANONICAL_HOSTS,
        path_aliases=UBI_CANONICAL_PATH_ALIASES,
    )
    if not canon:
        return canon
    parsed = urlparse(canon)
    if parsed.query:
        keep_q = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if not k.lower().startswith(("utm_", "gclid", "fbclid", "ref_", "icid"))
        ]
        canon = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(keep_q), ""))
    return canon


def is_ubi_waf_or_captcha(html: str) -> bool:
    if not html:
        return True
    if is_captcha_challenge(html):
        return True
    low = html.lower()
    if len(html) < 20_000:
        waf_markers = (
            "access denied",
            "request blocked",
            "you don't have permission to access",
            "attention required! | cloudflare",
            "checking your browser",
            "captcha verification",
            "incapsula incident",
            "_incapsula_resource",
        )
        if any(m in low for m in waf_markers):
            return True
    return False


def is_ubi_boilerplate_url(url: str) -> bool:
    low = url.lower()
    if any(p in low for p in UBI_BOILERPLATE_PATTERNS):
        return True
    if any(p in low for p in UBI_SEO_CLONE_PATTERNS):
        return True
    path = urlparse(low).path
    return path.endswith((".jpg", ".jpeg", ".png", ".svg", ".gif", ".webp", ".css", ".js", ".ico", ".woff2", ".xml"))


def is_ubi_subpage_url(url: str) -> bool:
    path = urlparse(url.lower()).path.rstrip("/")
    return any(path.endswith(suf) for suf in UBI_SUBPAGE_SUFFIXES)


def validate_ubi_application_url(url: str) -> Tuple[bool, Optional[str]]:
    ok, reason = validate_application_url(
        url,
        allowed_hosts=UBI_ALLOWED_HOSTS,
        allowed_suffixes=UBI_ALLOWED_SUFFIXES,
    )
    if not ok:
        return False, reason
    low = url.lower()
    if any(tok in low for tok in UBI_NON_APPLY_PATHS):
        return False, "irrelevant_utility_link"
    parsed = urlparse(low)
    path = parsed.path.rstrip("/")
    if path in UBI_CATEGORY_HUB_PATHS or path == "":
        host = parsed.hostname or ""
        if not host.startswith(("digital.", "icmt.", "www.unionbankonline.")):
            return False, "hub_or_homepage_link"
    return True, None


def extract_ubi_pagination_links(html: str, current_url: str) -> List[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: List[str] = []
    seen = {ubi_canonicalize_url(current_url)}
    candidates: List[Tag] = []
    candidates.extend(soup.find_all("a", attrs={"rel": lambda v: v and "next" in (v if isinstance(v, list) else [v])}))
    for sel in (
        ".pagination a[href]",
        "nav[aria-label*='pag' i] a[href]",
        "a[aria-label*='next' i][href]",
        "a[href*='page=']",
        "[data-next-url]",
    ):
        candidates.extend(soup.select(sel))
    for el in candidates:
        raw_href = el.get("href") or el.get("data-next-url") or ""
        href = html_lib.unescape(str(raw_href).strip())
        if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        full = ubi_canonicalize_url(urljoin(current_url, href))
        if not full or full in seen or is_ubi_boilerplate_url(full):
            continue
        seen.add(full)
        found.append(full)
    return found


def _is_noise_line(line: str) -> bool:
    s = _clean_text(line)
    if not s or len(s) < 3:
        return True
    return any(r.search(s) for r in _UBI_NOISE_RES)


def _strip_ubi_chrome(soup: BeautifulSoup) -> Tag:
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()
    root = soup.find("main") or soup.select_one("#main-content, #content, .main-content") or soup.body or soup
    for sel in (
        "script",
        "style",
        "noscript",
        "svg",
        "iframe",
        "header",
        "footer",
        "nav",
        ".breadcrumb",
        ".cookie-banner",
        ".emi-calculator",
        ".social-share",
        ".modal",
        "[role='navigation']",
        "[role='contentinfo']",
    ):
        for tag in root.select(sel):
            tag.decompose()
    return root


def _extract_effective_date(text: str) -> Optional[str]:
    m = re.search(
        r"(?:w\.?\s*e\.?\s*f\.?|effective\s+(?:from|date)|as\s+on|updated\s+(?:on|as\s+of)|last\s+updated)\s*[:\-]?\s*(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}[,\s]+\d{4}|\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}|[A-Za-z]{3,9}[,\s]+\d{4})",
        text,
        re.I,
    )
    return _clean_text(m.group(1)) if m else None


def _extract_rate_pairs_from_text(text: str) -> List[float]:
    """Extract annual lending rates (5.0%–40.0%), skipping spread, GST, margin, fee, and concession mentions."""
    vals: List[float] = []
    for m in re.finditer(r"(\d{1,2}(?:\.\d{1,3})?)\s*%", text):
        v = float(m.group(1))
        if not (5.0 <= v <= 40.0):
            continue
        ctx = text[max(0, m.start() - 28) : min(len(text), m.end() + 28)].lower()
        if any(tok in ctx for tok in ("margin", "ltv", "gst", "processing", "concession", "rebate", "discount", "foreclosure", "prepayment", "penalty", "penal", "spread", "+ ", "eblr +", "mclr +")):
            continue
        vals.append(v)
    return vals


def _extract_benchmark_text(text: str) -> Optional[str]:
    m_eblr = re.search(r"\b(EBLR)\s*(?:@\s*|\(\s*|:\s*)?(\d{1,2}(?:\.\d{1,2})?\s*%)?", text, re.I)
    if m_eblr:
        return f"EBLR ({m_eblr.group(2).replace(' ', '')})" if m_eblr.group(2) else "EBLR"
    m_mclr = re.search(r"\b((?:\d+[\s-]*(?:year|yr|month|m)\s+)?MCLR)\s*(?:@\s*|\(\s*|:\s*)?(\d{1,2}(?:\.\d{1,2})?\s*%)?", text, re.I)
    if m_mclr:
        label = _clean_text(m_mclr.group(1)).upper()
        return f"{label} ({m_mclr.group(2).replace(' ', '')})" if m_mclr.group(2) else label
    if re.search(r"\bbase\s+rate\b", text, re.I):
        return "Base Rate"
    if re.search(r"\bBPLR\b", text, re.I):
        return "BPLR"
    if re.search(r"\brepo\s+rate\b", text, re.I):
        return "Repo Rate"
    return None


def _extract_women_concession(text: str) -> Optional[float]:
    m = re.search(
        r"(?:women|female)\s+(?:borrower[s']?\s+|co-owner[s']?\s+)?(?:concession|rebate|discount|benefit)[^.\n]{0,60}?(\d(?:\.\d{1,2})?)\s*%|(\d(?:\.\d{1,2})?)\s*%[^.\n]{0,50}?(?:for|to)\s+(?:women|female)\s+(?:borrower|applicant|student)",
        text,
        re.I,
    )
    if not m:
        return None
    raw = m.group(1) or m.group(2)
    if not raw:
        return None
    val = float(raw)
    return val if 0.0 < val <= 2.0 else None


def _parse_amount_bounds(text: str) -> Tuple[Optional[float], Optional[float], bool]:
    mins: List[float] = []
    maxs: List[float] = []
    no_upper = bool(re.search(r"no\s+(?:upper\s+)?(?:cap|ceiling|maximum\s+limit)", text, re.I))

    for m in re.finditer(
        r"(?:min(?:imum)?\.?\s*(?:loan\s*)?(?:amount|limit)?\s*[:\-]?\s*)(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|cr(?:ore)?|thousand|k)?",
        text,
        re.I,
    ):
        val = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
        if val and val >= 1000:
            mins.append(val)

    for m in re.finditer(
        r"(?:max(?:imum)?\.?\s*(?:loan\s*)?(?:amount|limit)?|up\s*to)\s*[:\-]?\s*(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|cr(?:ore)?|thousand|k)?",
        text,
        re.I,
    ):
        val = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
        if val and val >= 5000:
            maxs.append(val)

    for m in re.finditer(
        r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|cr(?:ore)?|thousand|k)?\s*(?:to|\-|–)\s*(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d+)?)\s*(lakh|lac|cr(?:ore)?|thousand|k)?",
        text,
        re.I,
    ):
        unit2 = m.group(4) or ""
        unit1 = m.group(2) or unit2
        v1 = _parse_indian_currency_to_inr(m.group(1), unit1)
        v2 = _parse_indian_currency_to_inr(m.group(3), unit2)
        if v1 and v2 and v1 >= 1000 and v2 >= v1:
            mins.append(v1)
            maxs.append(v2)

    return (min(mins) if mins else None), (None if no_upper else (max(maxs) if maxs else None)), no_upper


def _classify_rate_row_key(label: str) -> Optional[str]:
    low = label.lower()
    if any(k in low for k in ("cibil charge", "inspection", "valuation", "legal", "stamp duty", "penal", "switchover")):
        return None
    if "union home" in low or ("home loan" in low and "top" not in low) or "union awas" in low:
        return "home_loan"
    if "two-wheeler" in low or "two wheeler" in low:
        return "two_wheeler_loan"
    if "union miles" in low or "vehicle" in low or "car loan" in low or "four-wheeler" in low or "four wheeler" in low:
        return "vehicle_loan"
    if "reverse mortgage" in low:
        return "reverse_mortgage"
    if "mortgage" in low and "sod" in low:
        return "mortgage_sod"
    if "mortgage" in low or "loan against property" in low:
        return "mortgage_loan"
    if "krishi kamdhenu" in low or "ukkgl" in low:
        return "gold_agri"
    if "msme gold" in low or "umglp" in low:
        return "gold_msme"
    if "swarna shakti" in low or "ussls" in low or "gold loan" in low:
        return "gold_retail"
    if "education" in low or "skill" in low:
        return "education_loan"
    if "personal" in low or "ashiyana" in low:
        return "personal_loan"
    if "nari shakti" in low:
        return "nari_shakti"
    if any(k in low for k in ("msme", "yuva shakti", "contractor", "mudra", "pmegp", "cgtmse")):
        return "msme_loan"
    if any(k in low for k in ("kisan", "kcc", "agri", "dairy", "shg")):
        return "agri_loan"
    return None


def _parse_benchmarks(soup: Tag) -> Dict[str, Optional[float]]:
    out: Dict[str, Optional[float]] = {
        "eblr_pct": None,
        "mclr_overnight_pct": None,
        "mclr_1m_pct": None,
        "mclr_3m_pct": None,
        "mclr_6m_pct": None,
        "mclr_1yr_pct": None,
        "mclr_2yr_pct": None,
        "mclr_3yr_pct": None,
        "base_rate_pct": None,
        "bplr_pct": None,
    }
    for table in soup.find_all("table"):
        t_low = table.get_text(" ", strip=True).lower()
        for tr in table.find_all("tr"):
            cells = [_clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            row_txt = " | ".join(cells)
            low = row_txt.lower()
            pcts = [float(x) for x in re.findall(r"(\d{1,2}\.\d{1,3})\s*%", row_txt) if 3.0 <= float(x) <= 20.0]
            if not pcts:
                continue
            val = pcts[0]
            if "eblr" in low and out["eblr_pct"] is None:
                out["eblr_pct"] = val
            elif "bplr" in low and out["bplr_pct"] is None:
                out["bplr_pct"] = val
            elif "base rate" in low and out["base_rate_pct"] is None:
                out["base_rate_pct"] = val
            elif "mclr" in low or "mclr" in t_low:
                if "overnight" in low and out["mclr_overnight_pct"] is None:
                    out["mclr_overnight_pct"] = val
                elif re.search(r"\b1\s*month\b|\bone\s*month\b", low) and out["mclr_1m_pct"] is None:
                    out["mclr_1m_pct"] = val
                elif re.search(r"\b3\s*months?\b|\bthree\s*months?\b", low) and out["mclr_3m_pct"] is None:
                    out["mclr_3m_pct"] = val
                elif re.search(r"\b6\s*months?\b|\bsix\s*months?\b", low) and out["mclr_6m_pct"] is None:
                    out["mclr_6m_pct"] = val
                elif re.search(r"\b1\s*year\b|\bone\s*year\b", low) and out["mclr_1yr_pct"] is None:
                    out["mclr_1yr_pct"] = val
                elif re.search(r"\b2\s*years?\b|\btwo\s*years?\b", low) and out["mclr_2yr_pct"] is None:
                    out["mclr_2yr_pct"] = val
                elif re.search(r"\b3\s*years?\b|\bthree\s*years?\b", low) and out["mclr_3yr_pct"] is None:
                    out["mclr_3yr_pct"] = val
    return out


def parse_ubi_rate_page_html(
    html: str,
    source_url: str,
    page_key: str,
) -> Tuple[Dict[str, UbiRateEntry], Dict[str, Optional[float]], Optional[str]]:
    """Parse Union Bank of India benchmark (EBLR/MCLR), ROI, and service-charge HTML pages."""
    soup = BeautifulSoup(html, "html.parser")
    root = _strip_ubi_chrome(soup)
    full_text = _clean_text(root.get_text(" ", strip=True))
    eff_date = _extract_effective_date(full_text)
    benchmarks = _parse_benchmarks(root)

    entries: Dict[str, UbiRateEntry] = {}

    def _get(k: str) -> UbiRateEntry:
        if k not in entries:
            entries[k] = UbiRateEntry(product_key=k, source_url=source_url, effective_date=eff_date)
        return entries[k]

    for table in root.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        header_cells = [_clean_text(c.get_text(" ", strip=True)).lower() for c in rows[0].find_all(["th", "td"])]
        excluded_cols = {
            i
            for i, h in enumerate(header_cells)
            if any(bad in h for bad in ("spread", "crp", "mean rate", "benchmark", "repo rate"))
            and "effective" not in h
            and "applicable" not in h
        }
        effective_cols = {
            i
            for i, h in enumerate(header_cells)
            if any(good in h for good in ("effective", "roi", "interest rate", "rate of interest", "min", "max", "applicable"))
            and i not in excluded_cols
        }

        current_key: Optional[str] = None
        for tr in rows[1:]:
            cells = [_clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            label = cells[0]
            row_key = _classify_rate_row_key(label)
            if row_key:
                current_key = row_key
            elif page_key in {"retail_rates", "service_charges"} and current_key is None:
                continue

            target_key = row_key or current_key
            if not target_key:
                continue

            row_joined = " | ".join(cells)
            row_low = row_joined.lower()
            entry = _get(target_key)

            gst_app, gst_note = extract_gst_details(row_joined)
            if gst_app:
                entry.gst_applicable = True
                entry.gst_note = entry.gst_note or gst_note

            if page_key == "service_charges" or "processing" in row_low:
                fee_txt = " | ".join(c for c in cells[1:] if c)
                if fee_txt and not entry.processing_fees:
                    entry.processing_fees = fee_txt
                if "processing" in row_low or page_key == "service_charges":
                    continue

            if "prepayment" in row_low or "foreclosure" in row_low:
                rule_txt = " | ".join(c for c in cells[1:] if c)
                if rule_txt:
                    if "foreclosure" in row_low and not entry.foreclosure_charges:
                        entry.foreclosure_charges = rule_txt
                    if "prepayment" in row_low and not entry.prepayment_rules:
                        entry.prepayment_rules = rule_txt
                continue

            rate_cols = (
                [cells[i] for i in sorted(effective_cols) if i < len(cells)]
                if effective_cols
                else [c for i, c in enumerate(cells[1:], start=1) if i not in excluded_cols]
            )
            rate_text = " ".join(rate_cols)
            rates = _extract_rate_pairs_from_text(rate_text)
            if rates:
                rmin, rmax = min(rates), max(rates)
                entry.min_rate_pct = rmin if entry.min_rate_pct is None else min(entry.min_rate_pct, rmin)
                entry.max_rate_pct = rmax if entry.max_rate_pct is None else max(entry.max_rate_pct, rmax)
                entry.slabs.append({"label": label, "min_rate_pct": rmin, "max_rate_pct": rmax, "raw": rate_text[:180]})
                if not entry.raw_text:
                    entry.raw_text = row_joined[:300]

            # Resolve explicit EBLR/MCLR +/- spread formula when benchmark is known
            if not rates:
                eblr_val = benchmarks.get("eblr_pct")
                m_spr = re.search(r"EBLR\s*([+\-])\s*(\d(?:\.\d{1,2})?)\s*%", row_joined, re.I)
                if m_spr and eblr_val is not None:
                    delta = float(m_spr.group(2))
                    computed = round(eblr_val + delta if m_spr.group(1) == "+" else eblr_val - delta, 2)
                    if 5.0 <= computed <= 40.0:
                        entry.min_rate_pct = computed if entry.min_rate_pct is None else min(entry.min_rate_pct, computed)
                        entry.max_rate_pct = computed if entry.max_rate_pct is None else max(entry.max_rate_pct, computed)
                        entry.spread_pct = entry.spread_pct or f"EBLR {m_spr.group(1)} {delta:.2f}%"
                        entry.benchmark = entry.benchmark or f"EBLR ({eblr_val:.2f}%)"

            bench = _extract_benchmark_text(row_joined)
            if bench and not entry.benchmark:
                entry.benchmark = bench

            wc = _extract_women_concession(row_joined)
            if wc is not None and entry.women_concession_pct is None:
                entry.women_concession_pct = wc

    return entries, benchmarks, eff_date


def _extract_sections(root: Tag) -> Dict[str, List[str]]:
    sections: Dict[str, List[str]] = {"purpose": []}
    current_bucket = "purpose"
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "tr"]):
        if el.name in ("h1", "h2", "h3", "h4"):
            heading = _clean_text(el.get_text(" ", strip=True)).lower()
            matched = next((bucket for kw, bucket in UBI_TAB_ALIASES.items() if kw in heading), None)
            if matched:
                current_bucket = matched
                sections.setdefault(current_bucket, [])
            continue
        if el.name == "tr":
            cells = [_clean_text(c.get_text(" ", strip=True)) for c in el.find_all(["th", "td"])]
            line = " | ".join(c for c in cells if c)
        else:
            line = _clean_text(el.get_text(" ", strip=True))
        if _is_noise_line(line):
            continue
        sections.setdefault(current_bucket, [])
        if line not in sections[current_bucket]:
            sections[current_bucket].append(line)
    return sections


def _clean_loan_name(raw_name: str) -> str:
    name = _clean_text(raw_name)
    name = re.sub(r"\s*[|\-–]\s*union\s+bank\s+of\s+india.*$", "", name, flags=re.I)
    name = re.sub(r"\s*\|\s*.*$", "", name)
    name = re.sub(r"\s*\((?:as\s+on|updated|w\.?e\.?f).*?\)\s*$", "", name, flags=re.I)
    return _clean_text(name)


def parse_ubi_product_html(
    html: str,
    source_url: str,
    category_tags: List[str],
    verified_at: str,
) -> Optional[LoanProductRecord]:
    """Parse an official Union Bank of India loan product page into a validated LoanProductRecord."""
    if not html or is_ubi_waf_or_captcha(html):
        return None

    canon_url = ubi_canonicalize_url(source_url)
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.title.get_text(" ", strip=True) if soup.title else ""
    root = _strip_ubi_chrome(soup)

    h1 = root.find("h1")
    raw_name = _clean_text(h1.get_text(" ", strip=True)) if h1 else _clean_text(title_tag)
    loan_name = _clean_loan_name(raw_name)
    if not loan_name or len(loan_name) < 3:
        return None

    full_text = _clean_text(root.get_text(" ", strip=True))
    if len(full_text) < 80:
        return None

    sections = _extract_sections(root)
    primary_category = category_tags[0] if category_tags else "personal"
    clean_tags = list(dict.fromkeys([primary_category] + list(category_tags)))

    slug_hash = hashlib.sha1(canon_url.encode("utf-8")).hexdigest()[:10]
    product_id = f"ubi-{slug_hash}"

    purpose_lines = sections.get("purpose", [])
    description = " ".join(purpose_lines[:3])[:800] if purpose_lines else None

    elig_lines = sections.get("eligibility", [])
    elig_text = "\n".join(elig_lines) if elig_lines else full_text
    age_limits = parse_age_limits(elig_text, source_url=canon_url)
    income_limits = parse_income_limits(elig_text)
    employment_types, target_customers, cibil_helper, exp_req = _extract_employment_and_customer_details(
        elig_lines,
        purpose_lines,
        sections.get("features", []),
        clean_tags,
    )

    credit_score_req = cibil_helper
    if not credit_score_req:
        m_cs = re.search(r"((?:cibil|credit)\s+score[^.\n;]{0,90})", full_text, re.I)
        if m_cs:
            credit_score_req = _clean_text(m_cs.group(1))

    quantum_text = "\n".join(sections.get("quantum", [])) or full_text
    min_amt, max_amt, no_upper = _parse_amount_bounds(quantum_text)
    m_marg = re.search(r"(margin[^.\n;]{0,90}|ltv[^.\n;]{0,90})", full_text, re.I)
    loan_amount = LoanAmountRange(
        min_amount_inr=min_amt,
        max_amount_inr=max_amt,
        no_upper_limit=no_upper if no_upper else None,
        margin_requirement=_clean_text(m_marg.group(1)) if m_marg else None,
    )

    rate_text = "\n".join(sections.get("interest_rates", []))
    rates = _extract_rate_pairs_from_text(rate_text) if rate_text else []
    interest_rate = InterestRateInfo(
        min_rate_pct=min(rates) if rates else None,
        max_rate_pct=max(rates) if rates else None,
        benchmark=_extract_benchmark_text(rate_text or full_text),
        women_concession_pct=_extract_women_concession(full_text),
        effective_date=_extract_effective_date(rate_text or full_text),
        raw_text=rate_text[:400] if rate_text else None,
    )

    repay_lines = sections.get("repayment", []) or [full_text]
    repayment_tenure = parse_repayment_tenure(repay_lines, sections.get("features", []))
    if not repayment_tenure.moratorium_period:
        m_mor = re.search(r"((?:moratorium|holiday\s+period)[^.\n;]{0,110})", full_text, re.I)
        if m_mor:
            repayment_tenure.moratorium_period = _clean_text(m_mor.group(1))
    if not repayment_tenure.prepayment_rules:
        m_pp = re.search(r"(pre[\s-]?payment[^.\n;]{0,110})", full_text, re.I)
        if m_pp:
            repayment_tenure.prepayment_rules = _clean_text(m_pp.group(1))
    if not repayment_tenure.foreclosure_charges:
        m_fc = re.search(r"(foreclos(?:ure|e)[^.\n;]{0,110})", full_text, re.I)
        if m_fc:
            repayment_tenure.foreclosure_charges = _clean_text(m_fc.group(1))

    fee_lines = sections.get("fees", [])
    proc_fee_text: Optional[str] = None
    penal_text: Optional[str] = None
    for fl in fee_lines:
        low_fl = fl.lower()
        if "processing" in low_fl and not proc_fee_text:
            proc_fee_text = fl[:320]
        if any(k in low_fl for k in ("penal", "late payment", "overdue")) and not penal_text:
            penal_text = fl[:320]

    gst_app, gst_note = extract_gst_details(proc_fee_text, penal_text, " ".join(fee_lines[:6]))
    charges = ChargesInfo(
        processing_fees=proc_fee_text,
        penal_charges=penal_text,
        gst_applicable=True if gst_app else None,
        gst_note=gst_note,
    )

    collateral = _extract_collateral_info(sections.get("collateral", []) or elig_lines)
    special_benefits = list(dict.fromkeys(sections.get("benefits", []) + sections.get("features", [])))[:15]
    special_features = _extract_special_features(
        sections.get("benefits", []),
        sections.get("features", []),
        elig_lines,
        sections.get("interest_rates", []),
        sections.get("terms", []),
        sections.get("faqs", []),
    )

    required_documents = list(dict.fromkeys(sections.get("documents", [])))[:25]
    docs_breakdown = _categorize_documents(required_documents) if required_documents else DocumentsBreakdown()

    app_links: List[str] = []
    source_pdfs: List[str] = []
    for a in root.find_all("a", href=True):
        href = html_lib.unescape(str(a["href"]).strip())
        if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        full_href = ubi_canonicalize_url(urljoin(canon_url, href))
        if not full_href:
            continue
        if urlparse(full_href).path.lower().endswith(".pdf"):
            if full_href not in source_pdfs:
                source_pdfs.append(full_href)
            continue
        anchor_txt = _clean_text(a.get_text(" ", strip=True)).lower()
        if any(k in anchor_txt for k in ("apply", "apply now", "apply online", "vyom", "digital journey")):
            ok, _ = validate_ubi_application_url(full_href)
            if ok and full_href not in app_links:
                app_links.append(full_href)

    app_info = ApplicationDetails(
        application_status="online_application_available" if app_links else "not_disclosed",
        official_application_url=app_links[0] if app_links else None,
        alternate_application_urls=app_links[1:] if len(app_links) > 1 else [],
        application_procedure=sections.get("apply_online", [])[:6],
    )

    record = LoanProductRecord(
        product_id=product_id,
        bank=UBI_BANK_ID,
        bank_name=UBI_BANK_NAME,
        loan_name=loan_name,
        primary_category=primary_category,
        category_tags=clean_tags,
        description=description,
        loan_purpose=description,
        target_customers=target_customers,
        eligibility_criteria=elig_lines[:15],
        employment_types=employment_types,
        credit_score_requirement=credit_score_req,
        experience_requirement=exp_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=loan_amount,
        interest_rate=interest_rate,
        repayment_tenure=repayment_tenure,
        processing_fees=proc_fee_text,
        charges=charges,
        special_benefits=special_benefits,
        special_features=special_features,
        collateral_requirements=collateral,
        required_documents=required_documents,
        documents_breakdown=docs_breakdown,
        application_links=app_links,
        application_info=app_info,
        source_urls=[canon_url],
        source_pdfs=source_pdfs[:10],
        extraction_method="requests_bs4",
        is_js_rendered=False,
        published_effective_date=_extract_effective_date(full_text),
        verified_at=verified_at,
    )
    record.compute_missing_fields()
    return record


def merge_ubi_subpage_into_product(
    record: LoanProductRecord,
    html: str,
    subpage_url: str,
    conflicts: List[Dict[str, Any]],
) -> None:
    if not html or is_ubi_waf_or_captcha(html):
        return
    canon = ubi_canonicalize_url(subpage_url)
    parsed = parse_ubi_product_html(html, canon, record.category_tags, record.verified_at)
    if not parsed:
        return
    if canon not in record.source_urls:
        record.source_urls.append(canon)
    conflict = record_rate_conflict_if_any(
        record,
        record.interest_rate.min_rate_pct,
        record.interest_rate.max_rate_pct,
        parsed.interest_rate.min_rate_pct,
        parsed.interest_rate.max_rate_pct,
        canon,
        parsed.interest_rate.effective_date,
    )
    if conflict:
        conflicts.append(conflict)
    if record.interest_rate.min_rate_pct is None and parsed.interest_rate.min_rate_pct is not None:
        record.interest_rate.min_rate_pct = parsed.interest_rate.min_rate_pct
        record.interest_rate.max_rate_pct = parsed.interest_rate.max_rate_pct
    if not record.interest_rate.benchmark and parsed.interest_rate.benchmark:
        record.interest_rate.benchmark = parsed.interest_rate.benchmark
    if not record.processing_fees and parsed.processing_fees:
        record.processing_fees = parsed.processing_fees
        record.charges.processing_fees = parsed.charges.processing_fees
    if not record.required_documents and parsed.required_documents:
        record.required_documents = parsed.required_documents
        record.documents_breakdown = parsed.documents_breakdown
    record.compute_missing_fields()


def enrich_ubi_product(
    record: LoanProductRecord,
    registry: UbiRateAndChargeRegistry,
    conflicts: List[Dict[str, Any]],
) -> None:
    entry = registry.match_for_product(record)
    if entry:
        conflict = record_rate_conflict_if_any(
            record,
            record.interest_rate.min_rate_pct,
            record.interest_rate.max_rate_pct,
            entry.min_rate_pct,
            entry.max_rate_pct,
            entry.source_url,
            entry.effective_date,
        )
        if conflict:
            conflicts.append(conflict)
        if entry.min_rate_pct is not None:
            record.interest_rate.min_rate_pct = entry.min_rate_pct
            record.interest_rate.max_rate_pct = entry.max_rate_pct
            if entry.source_url and entry.source_url not in record.source_urls:
                record.source_urls.append(entry.source_url)
            record.field_sources["interest_rate"] = entry.source_url or record.field_sources.get("interest_rate", "")
        if entry.slabs and not record.interest_rate.rate_slabs:
            record.interest_rate.rate_slabs = entry.slabs
        if entry.benchmark and not record.interest_rate.benchmark:
            record.interest_rate.benchmark = entry.benchmark
        if entry.spread_pct and not record.interest_rate.spread_pct:
            record.interest_rate.spread_pct = entry.spread_pct
        if entry.women_concession_pct is not None and record.interest_rate.women_concession_pct is None:
            record.interest_rate.women_concession_pct = entry.women_concession_pct
        if entry.effective_date and not record.interest_rate.effective_date:
            record.interest_rate.effective_date = entry.effective_date
        if entry.processing_fees and not record.processing_fees:
            record.processing_fees = entry.processing_fees
            record.charges.processing_fees = entry.processing_fees
        if entry.prepayment_rules and not record.repayment_tenure.prepayment_rules:
            record.repayment_tenure.prepayment_rules = entry.prepayment_rules
        if entry.foreclosure_charges and not record.repayment_tenure.foreclosure_charges:
            record.repayment_tenure.foreclosure_charges = entry.foreclosure_charges
        if entry.gst_applicable:
            record.charges.gst_applicable = True
            record.charges.gst_note = record.charges.gst_note or entry.gst_note

    if not record.interest_rate.benchmark and registry.eblr_pct is not None and record.primary_category in {"home", "vehicle", "lap", "education", "business", "women"}:
        record.interest_rate.benchmark = f"EBLR ({registry.eblr_pct:.2f}%)"
    elif not record.interest_rate.benchmark and registry.mclr_1yr_pct is not None and record.primary_category in {"personal", "gold"}:
        record.interest_rate.benchmark = f"1-Year MCLR ({registry.mclr_1yr_pct:.2f}%)"
    record.compute_missing_fields()


def merge_ubi_pdf_into_product(record: LoanProductRecord, pdf_bytes: bytes, pdf_url: str) -> None:
    content = extract_pdf_content(pdf_bytes)
    if not content:
        return
    txt = content.text or ""
    if pdf_url not in record.source_pdfs:
        record.source_pdfs.append(pdf_url)
    eff = parse_pdf_effective_date(txt)
    if eff and not record.published_effective_date:
        record.published_effective_date = eff
    if record.interest_rate.min_rate_pct is None:
        rates = _extract_rate_pairs_from_text(txt)
        if rates:
            record.interest_rate.min_rate_pct = min(rates)
            record.interest_rate.max_rate_pct = max(rates)
    record.compute_missing_fields()
