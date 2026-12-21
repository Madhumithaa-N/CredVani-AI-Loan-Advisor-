"""HDFC Bank HTML & PDF parser, rate/charge registry, normalization, and subpage enrichment."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Comment, Tag

from app.scraper.hdfc_config import (
    HDFC_ALLOWED_HOSTS,
    HDFC_ALLOWED_SUFFIXES,
    HDFC_BANK_ID,
    HDFC_BANK_NAME,
    HDFC_BASE_URL,
    HDFC_BOILERPLATE_PATTERNS,
    HDFC_CANONICAL_HOSTS,
    HDFC_CANONICAL_PATH_ALIASES,
    HDFC_HOMELOANS_BASE_URL,
    HDFC_HOMELOANS_HOSTS,
    HDFC_SEO_CLONE_PATTERNS,
    HDFC_SUPPLEMENTAL_SUBPAGE_SUFFIXES,
)
from app.scraper.html_parser import (
    TAB_SECTION_ALIASES,
    _categorize_documents,
    _clean_text,
    _extract_collateral_info,
    _extract_employment_and_customer_details,
    _extract_lines_from_node,
    _extract_special_features,
    _parse_indian_currency_to_inr,
    extract_gst_details,
    parse_age_limits,
    parse_income_limits,
    parse_repayment_tenure,
)
from app.scraper.http_client import is_captcha_challenge, validate_application_url
from app.scraper.models import (
    AgeLimits,
    ApplicationDetails,
    ChargesInfo,
    CollateralInfo,
    DocumentsBreakdown,
    InterestRateInfo,
    LoanAmountRange,
    LoanProductRecord,
    RepaymentTenure,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.validator import record_rate_conflict_if_any

HDFC_TAB_ALIASES: Dict[str, str] = {
    **TAB_SECTION_ALIASES,
    "overview": "purpose",
    "about": "purpose",
    "features": "features",
    "key features": "features",
    "features & benefits": "features",
    "features and benefits": "features",
    "benefits": "benefits",
    "eligibility": "eligibility",
    "eligibility criteria": "eligibility",
    "documents": "documents",
    "documentation": "documents",
    "documents required": "documents",
    "required documents": "documents",
    "interest rate": "interest_rates",
    "interest rates": "interest_rates",
    "interest rates & charges": "interest_rates",
    "interest rates and charges": "interest_rates",
    "fees and charges": "fees",
    "fees & charges": "fees",
    "processing fee": "fees",
    "processing fees": "fees",
    "penal charges": "fees",
    "repayment": "repayment",
    "tenure": "repayment",
    "repayment options": "repayment",
    "moratorium": "repayment",
    "prepayment": "repayment",
    "foreclosure": "repayment",
    "how to apply": "apply_online",
    "application procedure": "apply_online",
    "apply now": "apply_online",
    "subsidy": "benefits",
    "government scheme": "benefits",
    "faq": "faqs",
    "faqs": "faqs",
}

_HDFC_CATEGORY_HUB_PATHS: FrozenSet[str] = frozenset(
    {
        "/",
        "/loans",
        "/msme-banking",
        "/agri-banking",
        "/agri-banking/rural-loans",
        "/agri-banking/gov-schemes",
        "/nri-banking",
        "/nri-banking/loans",
        "/housing-loans",
        "/non-housing-loans",
        "/interest-rates",
    }
)

_HDFC_NON_APPLY_PATHS: Tuple[str, ...] = (
    "emi-calculator",
    "eligibility-calculator",
    "affordability-calculator",
    "/calculator",
    "/interest-rates",
    "/fees-and-charges",
    "/documentation",
    "/eligibility",
    "/blogs",
    "/blog/",
    "/glossary",
    "/faq",
    "fastag",
    "/login",
    "/netbanking",
)

_HDFC_NOISE_LINE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(?:read more|know more|learn more|view more|show more|show less|apply now|check eligibility|calculate emi)\s*$", re.I),
    re.compile(r"^\s*(?:close|dismiss|cookie|skip to main content|accept all)\b", re.I),
    re.compile(r"^\s*disclaimer\s*:", re.I),
    re.compile(r"^\s*terms and conditions apply\.?\s*$", re.I),
    re.compile(r"^\s*save\s+[\d,]+\s*$", re.I),
)

_MONTH_NUM: Dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

# Ordered most-specific first to avoid bleed (e.g., Personal Loan for Home Renovation -> personal, LAP -> lap)
_HDFC_RATE_MATCH_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("lap_rates", ("loan against property", "overdraft loan against property", "commercial property loan")),
    ("ev_car_loan_rates", ("ev car loan", "electric car loan")),
    ("used_car_loan_rates", ("pre-owned car", "pre owned car", "used car loan")),
    ("car_loan_rates", ("car loan", "new car loan")),
    ("super_bike_rates", ("super bike", "superbike")),
    ("two_wheeler_rates", ("two wheeler", "two-wheeler", "ev bike")),
    ("foreign_education_rates", ("foreign education", "study abroad")),
    ("education_loan_rates", ("education loan", "central government interest subsidy")),
    ("agri_gold_loan_rates", ("agri gold",)),
    ("gold_loan_rates", ("gold loan",)),
    ("lamf_rates", ("mutual fund",)),
    ("las_rates", ("against securities", "against shares")),
    ("lac_rates", ("against car",)),
    ("stand_up_india_rates", ("stand up india", "stand-up india")),
    ("eclgs_rates", ("eclgs", "emergency credit line")),
    ("personal_loan_rates", ("personal loan", "marriage loan", "travel loan", "teachers loan", "medical emergency", "salaried", "government employees")),
    ("home_loan_rates", ("home loan", "housing loan", "plot loan", "home renovation", "home extension", "rural housing", "pmay", "pradhan mantri awas", "reach home")),
    ("business_loan_rates", ("business loan", "loan for ca", "loan for doctors", "loan for manufacturers", "loan for medical shop", "loan for professionals", "loan for restaurants", "loan for traders", "mudra", "cgtmse", "cgss", "pmegp", "dukandar", "gst overdraft", "medical equipment", "architect")),
)


@dataclass
class HdfcRateEntry:
    product_key: str
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None
    effective_date: Optional[str] = None
    slabs: List[Dict[str, Any]] = field(default_factory=list)
    concessions: List[str] = field(default_factory=list)
    women_concession_pct: Optional[float] = None
    raw_text: Optional[str] = None
    source_url: Optional[str] = None
    processing_fees: Optional[str] = None
    prepayment_rules: Optional[str] = None
    foreclosure_charges: Optional[str] = None
    penal_charges: Optional[str] = None
    documentation_charges: Optional[str] = None
    gst_applicable: Optional[bool] = None
    gst_note: Optional[str] = None


@dataclass
class HdfcRateAndChargeRegistry:
    repo_rate_pct: Optional[float] = None
    mclr_1yr_pct: Optional[float] = None
    rplr_pct: Optional[float] = None
    effective_date: Optional[str] = None
    scheme_rates: Dict[str, HdfcRateEntry] = field(default_factory=dict)
    service_charges: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    rate_sources: List[str] = field(default_factory=list)


def hdfc_canonicalize_url(url: str) -> str:
    """Normalize HDFC URLs (legacy hdfcbank.com -> hdfc.bank.in; keep homeloans.hdfc.bank.in)."""
    if not url or not url.strip():
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return ""
    host = (parsed.hostname or "").lower()

    if host in HDFC_HOMELOANS_HOSTS:
        scheme = "https"
        netloc = urlparse(HDFC_HOMELOANS_BASE_URL).netloc
    elif host in HDFC_CANONICAL_HOSTS:
        scheme = "https"
        netloc = urlparse(HDFC_BASE_URL).netloc
    else:
        scheme = parsed.scheme
        netloc = parsed.netloc.lower()

    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    lower_path = path.lower()
    if lower_path in HDFC_CANONICAL_PATH_ALIASES:
        target = HDFC_CANONICAL_PATH_ALIASES[lower_path]
        if target.startswith("/housing-loans/"):
            netloc = urlparse(HDFC_HOMELOANS_BASE_URL).netloc
        elif target.startswith(("/loan-against-property", "/msme-banking/", "/digital-loan-against-mutual-funds", "/agri-banking/")):
            netloc = urlparse(HDFC_BASE_URL).netloc
        path = target

    # Drop marketing/tracking params while preserving pagination params (page, p)
    kept_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(("utm_", "itm_", "icid", "mc_id", "gclid", "fbclid", "cust_", "promocode"))
    ]
    return urlunparse((scheme, netloc, path, "", urlencode(kept_qs), ""))


def _date_sort_key(date_str: Optional[str]) -> Tuple[int, int, int]:
    if not date_str:
        return (0, 0, 0)
    s = _clean_text(date_str)
    m_iso = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", s)
    if m_iso:
        return (int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
    m_dmy = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", s)
    if m_dmy:
        d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if y < 100:
            y += 2000
        if 1 <= m <= 12 and 1 <= d <= 31:
            return (y, m, d)
    m_text = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+),?\s*(\d{4})\b|\b([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})\b",
        s,
        re.I,
    )
    if m_text:
        if m_text.group(1):
            d, mon, y = int(m_text.group(1)), _MONTH_NUM.get(m_text.group(2).lower(), 0), int(m_text.group(3))
        else:
            mon, d, y = _MONTH_NUM.get(m_text.group(4).lower(), 0), int(m_text.group(5)), int(m_text.group(6))
        if mon and 1 <= d <= 31:
            return (y, mon, d)
    return (0, 0, 0)


def is_hdfc_waf_or_captcha(html: str) -> bool:
    """Detect WAF / Akamai / CloudFront / captcha interstitials without attempting bypass."""
    if not html:
        return True
    if is_captcha_challenge(html):
        return True
    low = html.lower()
    if len(html) < 20_000:
        waf_markers = (
            "access denied",
            "you don't have permission to access",
            "request blocked",
            "attention required! | cloudflare",
            "checking your browser",
            "captcha verification",
            "reference #18.",
        )
        if any(m in low for m in waf_markers):
            return True
    return False


def is_hdfc_boilerplate_url(url: str) -> bool:
    low = url.lower()
    if any(p in low for p in HDFC_BOILERPLATE_PATTERNS):
        return True
    if any(p in low for p in HDFC_SEO_CLONE_PATTERNS):
        return True
    # Reject raw image/asset/font URLs
    path = urlparse(low).path
    if path.endswith((".jpg", ".jpeg", ".png", ".svg", ".gif", ".webp", ".css", ".js", ".ico", ".woff2", ".xml")):
        return True
    return False


def is_hdfc_subpage_url(url: str) -> bool:
    path = urlparse(url.lower()).path.rstrip("/")
    return any(path.endswith(suf) for suf in HDFC_SUPPLEMENTAL_SUBPAGE_SUFFIXES)


def resolve_hdfc_parent_product_url(url: str) -> Optional[str]:
    canon = hdfc_canonicalize_url(url)
    parsed = urlparse(canon)
    path = parsed.path.rstrip("/")
    for suf in HDFC_SUPPLEMENTAL_SUBPAGE_SUFFIXES:
        if path.lower().endswith(suf):
            parent_path = path[: -len(suf)].rstrip("/")
            if parent_path and parent_path != "/":
                return urlunparse((parsed.scheme, parsed.netloc, parent_path, "", "", ""))
    return None


def validate_hdfc_application_url(url: str) -> Tuple[bool, Optional[str]]:
    ok, reason = validate_application_url(
        url,
        allowed_hosts=HDFC_ALLOWED_HOSTS,
        allowed_suffixes=HDFC_ALLOWED_SUFFIXES,
    )
    if not ok:
        return False, reason
    low = url.lower()
    if any(tok in low for tok in _HDFC_NON_APPLY_PATHS):
        return False, "irrelevant_utility_link"
    parsed = urlparse(low)
    path = parsed.path.rstrip("/")
    if path in _HDFC_CATEGORY_HUB_PATHS or path == "":
        # Portal root URLs on apply*.hdfc.bank.in are valid online app destinations
        if not (parsed.hostname or "").startswith(("apply", "connect.", "xpressway.")):
            return False, "hub_or_homepage_link"
    return True, None


def extract_pagination_links(html: str, current_url: str) -> List[str]:
    """Discover pagination URLs (rel='next', ?page=N, aria-label='Next page') on HDFC listing pages."""
    soup = BeautifulSoup(html, "html.parser")
    found: List[str] = []
    seen = {hdfc_canonicalize_url(current_url)}

    candidates: List[Tag] = []
    candidates.extend(soup.find_all("a", attrs={"rel": lambda v: v and "next" in (v if isinstance(v, list) else [v])}))
    for sel in (".pagination a[href]", "nav[aria-label*='pag' i] a[href]", "a[aria-label*='next' i][href]", "a[href*='page=']"):
        candidates.extend(soup.select(sel))

    for a in candidates:
        href = html_lib.unescape(str(a.get("href") or "").strip())
        if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        full = hdfc_canonicalize_url(urljoin(current_url, href))
        if not full or full in seen:
            continue
        if is_hdfc_boilerplate_url(full):
            continue
        seen.add(full)
        found.append(full)
    return found


def _strip_hdfc_chrome(soup: BeautifulSoup) -> Tag:
    """Remove giant AEM header/footer/mega-menu/modal/calculator blocks before extracting product content."""
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    for sel in (
        "header",
        "footer",
        "nav",
        "script",
        "style",
        "noscript",
        "iframe",
        "svg",
        ".header",
        ".footer",
        ".mega-menu",
        ".megamenu",
        ".cmp-experiencefragment--header",
        ".cmp-experiencefragment--footer",
        ".experiencefragment--header",
        ".experiencefragment--footer",
        ".top-nav",
        ".sub-nav",
        ".sticky-nav",
        ".breadcrumb",
        ".cmp-breadcrumb",
        ".modal",
        ".popup",
        ".cookie-banner",
        ".emi-calculator",
        ".calculator-widget",
        ".calculator-container",
        ".related-products",
        ".related-articles",
        ".chatbot-container",
    ):
        for el in soup.select(sel):
            el.decompose()

    # Drop any <form> widgets whose content is a lead/calculator form rather than product info
    for form in soup.find_all("form"):
        form.decompose()

    # Prefer explicit main/root container when present, otherwise fall back to AEM root container
    for selector in (
        "main",
        "#main-content",
        ".root.container.responsivegrid",
        ".cmp-container",
    ):
        found = soup.select_one(selector)
        if found and len(_clean_text(found.get_text(" "))) > 120:
            return found

    return soup.body or soup


def _clean_hdfc_lines(lines: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for ln in lines:
        c = _clean_text(ln)
        if not c or len(c) < 3:
            continue
        if any(pat.search(c) for pat in _HDFC_NOISE_LINE_PATTERNS):
            continue
        low = c.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(c)
    return out


def _extract_effective_date(text: str) -> Optional[str]:
    patterns = (
        r"(?:effective(?:\s+from)?|w\.?e\.?f\.?|last\s+updated(?:\s+on)?|as\s+on|revised\s+on)\s*[:\-–]?\s*"
        r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s*\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|[A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4}|\d{4}-\d{2}-\d{2})",
    )
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return _clean_text(m.group(1))
    return None


def _extract_benchmark_info(text: str) -> Tuple[Optional[str], Optional[float], Optional[float], Optional[float], Optional[str]]:
    """Extract (benchmark_label, repo_pct, mclr_1yr_pct, rplr_pct, spread_pct) without guessing."""
    repo_pct: Optional[float] = None
    mclr_pct: Optional[float] = None
    rplr_pct: Optional[float] = None
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None

    # Never match spread notation ("Policy Repo Rate + 2.60%") as the Repo Rate itself
    m_repo = re.search(
        r"(?:policy\s+)?repo\s+rate\s*(?:=|\-|–|is|of|:)\s*(\d{1,2}\.\d{1,2})\s*%",
        text,
        re.I,
    )
    if m_repo:
        val = float(m_repo.group(1))
        if 4.0 <= val <= 10.5:
            repo_pct = val
            benchmark = f"Repo Rate ({val:.2f}%)"

    # Also capture explicit spread from "Policy Repo Rate* + 2.60% to 8.05% ="
    m_eq_spread = re.search(
        r"(?:policy\s+)?repo\s+rate\*?\s*\+\s*(\d{1,2}\.\d{1,2}\s*%(?:\s*(?:to|-|–)\s*\d{1,2}\.\d{1,2}\s*%)?)\s*=",
        text,
        re.I,
    )
    if m_eq_spread:
        spread_pct = f"+{_clean_text(m_eq_spread.group(1))} over Repo Rate"

    m_mclr = re.search(r"(?:1\s*[- ]?year|one\s+year)\s*mclr[^%]{0,35}?(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if not m_mclr:
        m_mclr = re.search(r"mclr[^%]{0,30}?(?:1\s*year|1\s*yr)[^%]{0,20}?(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if m_mclr:
        val = float(m_mclr.group(1))
        if 4.0 <= val <= 18.0:
            mclr_pct = val
            if not benchmark:
                benchmark = f"1-Year MCLR ({val:.2f}%)"

    m_rplr = re.search(r"rplr[^%]{0,35}?(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if m_rplr:
        val = float(m_rplr.group(1))
        if 8.0 <= val <= 24.0:
            rplr_pct = val
            if not benchmark:
                benchmark = f"RPLR ({val:.2f}%)"

    if not benchmark:
        for kw, label in (
            ("eblr", "EBLR (External Benchmark Lending Rate)"),
            ("rllr", "RLLR (Repo Linked Lending Rate)"),
            ("repo rate", "Repo Rate"),
            ("mclr", "MCLR"),
            ("rplr", "RPLR"),
        ):
            if kw in text.lower():
                benchmark = label
                break

    m_spread = re.search(
        r"spread[^.\n]{0,30}?(\d{1,2}(?:\.\d{1,2})?\s*%(?:\s*(?:to|-|–)\s*\d{1,2}(?:\.\d{1,2})?\s*%)?)",
        text,
        re.I,
    )
    if m_spread:
        spread_pct = _clean_text(m_spread.group(1))
    else:
        m_plus = re.search(
            r"(\d{1,2}\.\d{1,2}\s*%)(?:\s*(?:to|-|–)\s*(\d{1,2}\.\d{1,2}\s*%))?\s*\+\s*(?:repo|eblr|mclr)",
            text,
            re.I,
        )
        if m_plus:
            if m_plus.group(2):
                spread_pct = f"+{m_plus.group(1)} to +{m_plus.group(2)} over Benchmark"
            else:
                spread_pct = f"+{m_plus.group(1)} over Benchmark"

    return benchmark, repo_pct, mclr_pct, rplr_pct, spread_pct


def _extract_rate_pcts_from_text(text: str) -> List[float]:
    """Extract plausible annual interest rates (5 <= r <= 45), filtering out GST/margin/LTV/penal/subvention/reward noise."""
    rates: List[float] = []
    # Skip sentences/clauses about penal/GST/margin/LTV/processing fees/subvention/rewards/spreads
    for m in re.finditer(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", text):
        start = max(0, m.start() - 45)
        end = min(len(text), m.end() + 30)
        ctx = text[start:end].lower()
        if any(
            bad in ctx
            for bad in (
                "gst",
                "tax",
                "processing fee",
                "foreclosure",
                "prepayment",
                "pre-closure",
                "margin",
                "ltv",
                "down payment",
                "penal",
                "late payment",
                "delayed payment",
                "overdue",
                "stamp duty",
                "cashback",
                "cashpoint",
                "reward",
                "discount",
                "concession",
                "subsidy",
                "subvention",
                "grant",
                "equity",
                "contribution",
                "assistance",
                "funding",
                "financing",
                "value of",
                "on-road",
                "per month",
                "p.m.",
                "plus ",
                "base rate",
                "mclr",
                "spread",
                "repo rate",
                "tenor premium",
            )
        ):
            continue
        val = float(m.group(1))
        if 5.0 <= val <= 45.0:
            rates.append(val)
    return rates


def _parse_hdfc_interest_rate_info(text: str, *, allow_repo_plus_only: bool = True) -> InterestRateInfo:
    """Parse interest rate range, type, benchmark, spread, women concession, and effective date."""
    info = InterestRateInfo()
    if not text:
        return info

    eff_date = _extract_effective_date(text)
    benchmark, repo_pct, mclr_pct, _, spread_pct = _extract_benchmark_info(text)
    info.effective_date = eff_date
    info.benchmark = benchmark
    info.spread_pct = spread_pct

    low = text.lower()
    has_floating = any(k in low for k in ("floating", "variable", "adjustable", "repo", "eblr", "mclr", "rllr", "rplr"))
    has_fixed = "fixed rate" in low or "fixed interest" in low
    if has_floating and has_fixed:
        info.rate_type = "Floating / Fixed"
    elif has_floating:
        info.rate_type = "Floating"
    elif has_fixed:
        info.rate_type = "Fixed"

    # Women concession detection (strictly explicit % value, either before or after 'concession/discount/rebate')
    m_women = re.search(
        r"(?:women|female|ladies)[^.\n]{0,60}?(?:(\d(?:\.\d{1,2})?)\s*%\s*(?:concession|discount|lower|rebate)|(?:concession|discount|lower|rebate)[^.\n]{0,30}?(\d(?:\.\d{1,2})?)\s*%)",
        text,
        re.I,
    )
    if m_women:
        wval = float(m_women.group(1) or m_women.group(2))
        if 0.01 <= wval <= 2.0:
            info.women_concession_pct = wval
            info.category_concessions.append(_clean_text(m_women.group(0))[:180])

    # Explicit range patterns first (e.g. "8.05% to 14.05% p.a.", "10.50% - 24.00%")
    rate_candidates: List[Tuple[float, Optional[float], str]] = []
    for m in re.finditer(
        r"(\d{1,2}(?:\.\d{1,2})?)\s*%?\s*(?:to|-|–|—)\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)?",
        text,
        re.I,
    ):
        ctx_before = text[max(0, m.start() - 55): m.start()].lower()
        ctx_after = text[m.end(): min(len(text), m.end() + 30)].lower()
        # Skip spread ranges directly after "Policy Repo Rate +", "MCLR +", "EBLR +", "RLLR +"
        if re.search(r"(?:repo\s+rate|mclr|eblr|rllr|rplr|base\s+rate)\*?\s*\+\s*$", ctx_before):
            continue
        if any(
            bad in ctx_before
            for bad in (
                "processing fee", "foreclosure", "prepayment", "prepaid", "penal", "overdue", "margin",
                "ltv", "funding", "financing", "down payment", "gst", "cashback", "cashpoint", "subsidy",
                "subvention", "spread", "repo rate is", "repo rate:", "delayed payment",
            )
        ) or any(
            bad in ctx_after
            for bad in ("margin", "ltv", "cashback", "cashpoint", "gst", "processing fee", "subvention", "subsidy", "per month", "p.m.")
        ):
            continue
        r1, r2 = float(m.group(1)), float(m.group(2))
        if 5.0 <= r1 <= 45.0 and 5.0 <= r2 <= 45.0:
            rate_candidates.append((min(r1, r2), max(r1, r2), _clean_text(m.group(0))))

    if rate_candidates:
        info.min_rate_pct = min(c[0] for c in rate_candidates)
        info.max_rate_pct = max(c[1] for c in rate_candidates if c[1] is not None)
        info.raw_text = " | ".join(dict.fromkeys(c[2] for c in rate_candidates))[:300]
        return info

    # Single "starting at X%" / "X% onwards" (do NOT fabricate max_rate_pct)
    m_start = re.search(
        r"(?:starting\s+(?:at|from)|starts\s+at|from|@)\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:\*|\s)*(?:p\.?\s*a\.?|per\s+annum|onwards)?|"
        r"(\d{1,2}(?:\.\d{1,2})?)\s*%\s*\*?\s*(?:p\.?\s*a\.?|per\s+annum)?\s+onwards",
        text,
        re.I,
    )
    if m_start:
        ctx = text[max(0, m_start.start() - 45): min(len(text), m_start.end() + 30)].lower()
        if not any(bad in ctx for bad in ("processing", "foreclosure", "prepayment", "penal", "gst", "margin", "ltv", "repo rate")):
            raw_num = m_start.group(1) or m_start.group(2)
            r = float(raw_num)
            if 4.0 <= r <= 45.0:
                info.min_rate_pct = r
                info.max_rate_pct = None
                info.raw_text = _clean_text(m_start.group(0))[:200]
                return info

    # Fallback: single ROI explicitly tied to "interest rate" / "roi" / "p.a."
    m_single = re.search(
        r"(?:interest\s+rate|rate\s+of\s+interest|roi)\s*(?:is|of|:|\-|–)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)?",
        text,
        re.I,
    )
    if m_single:
        ctx_s = text[max(0, m_single.start() - 35): min(len(text), m_single.end() + 35)].lower()
        val = float(m_single.group(1))
        if 5.0 <= val <= 45.0 and not any(bad in ctx_s for bad in ("subvention", "subsidy", "gst", "penal", "delayed", "per month", "p.m.", "cashback", "plus ", "mclr", "base rate")):
            # Exclude standalone Repo/MCLR benchmark percentages when spread-only
            if not (allow_repo_plus_only and repo_pct is not None and abs(val - repo_pct) < 0.01):
                info.min_rate_pct = val
                info.raw_text = _clean_text(m_single.group(0))[:200]
    elif mclr_pct is None and repo_pct is None and "stand-up india" not in low and "stand up india" not in low and "credit card" not in low:
        extracted = _extract_rate_pcts_from_text(text)
        if extracted:
            info.min_rate_pct = min(extracted)
            if len(set(extracted)) > 1:
                info.max_rate_pct = max(extracted)
            info.raw_text = text[:200]

    return info


def _parse_hdfc_loan_amount(lines: List[str], full_text: str) -> LoanAmountRange:
    """Parse min/max loan amounts in INR while avoiding income traps, rate slabs, and fabricated limits."""
    res = LoanAmountRange()
    candidate_lines = [
        ln for ln in lines
        if re.search(r"(?:loan\s+amount|quantum|borrow|upto|up\s+to|maximum|minimum|finance\s+up\s+to|limit|lakh|crore|cr\b|rs\.?|₹)", ln, re.I)
        and not re.search(r"\b(?:salary|income|turnover|earning|net\s+take\s+home|per\s+month|p\.m\.|per\s+annum\s+income|itr)\b", ln, re.I)
    ]
    if not candidate_lines:
        return res

    min_vals: List[float] = []
    max_vals: List[float] = []
    raw_hits: List[str] = []

    amt_token = r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|cr|lakhs?|lacs?|l|thousands?|k)?"
    for ln in candidate_lines:
        if re.search(r"\bno\s+(?:upper\s+)?limit\b|\bneed\s+based\b|\bno\s+maximum\s+cap\b", ln, re.I):
            res.no_upper_limit = True
            raw_hits.append(ln[:180])
            continue

        # Ignore processing fee / penal / subsidy / assistance / savings / tax rebate lines
        if re.search(
            r"\b(?:processing\s+fee|processing\s+charge|stamp\s+duty|section\s+80|section\s+24|deduction|penalty|charges?\s+of|emi\s+of|repayment\s+of|subsidy|subvention|interest\s+subsidy|grant|rebate|waiver|cashback|save\s+up\s+to|savings?\s+up\s+to|financial\s+assistance|central\s+assistance|pmay\s*[-–]?\s*u)\b",
            ln,
            re.I,
        ):
            continue

        # Explicit range: "Rs. 50,000 to Rs. 40 Lakh"
        for m in re.finditer(rf"{amt_token}\s*(?:to|-|–)\s*{amt_token}", ln, re.I):
            v1 = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
            v2 = _parse_indian_currency_to_inr(m.group(3), m.group(4) or "")
            if v1 and v2 and 10_000 <= v1 <= 10_000_000_000 and 10_000 <= v2 <= 10_000_000_000:
                min_vals.append(min(v1, v2))
                max_vals.append(max(v1, v2))
                raw_hits.append(ln[:180])

        # Explicit minimum
        for m in re.finditer(rf"(?:minimum|min\.?|starts?\s+(?:at|from))\s*(?:loan\s+amount\s*)?(?:of|is|:|-|–)?\s*{amt_token}", ln, re.I):
            val = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
            if val and 10_000 <= val <= 10_000_000_000:
                min_vals.append(val)
                raw_hits.append(ln[:180])

        # Explicit maximum / up to
        for m in re.finditer(rf"(?:maximum|max\.?|up\s*to|upto|borrow\s+up\s*to|loans?\s+up\s*to|amount\s+up\s*to)\s*(?:loan\s+amount\s*)?(?:of|is|:|-|–)?\s*{amt_token}", ln, re.I):
            val = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
            if val and 25_000 <= val <= 10_000_000_000:
                max_vals.append(val)
                raw_hits.append(ln[:180])

        m_margin = re.search(r"margin[^.\n]{0,40}?(\d{1,2}\s*%[^.\n]{0,40})|ltv[^.\n]{0,30}?(\d{1,2}\s*%[^.\n]{0,40})", ln, re.I)
        if m_margin and not res.margin_requirement:
            res.margin_requirement = _clean_text(m_margin.group(0))[:180]

    if min_vals:
        res.min_amount_inr = min(min_vals)
    if max_vals and not res.no_upper_limit:
        res.max_amount_inr = max(max_vals)
    if raw_hits:
        res.raw_text = " | ".join(dict.fromkeys(raw_hits))[:350]
    return res


def _parse_hdfc_charges(lines: List[str], full_text: str) -> Tuple[Optional[str], ChargesInfo]:
    charges = ChargesInfo()
    proc_lines: List[str] = []
    doc_lines: List[str] = []
    admin_lines: List[str] = []
    penal_lines: List[str] = []
    other_lines: List[str] = []

    for ln in lines:
        low = ln.lower()
        if re.search(r"\bprocessing\s+(?:fee|charge)", low):
            proc_lines.append(ln)
        elif re.search(r"\bdocumentation\s+charge|\blegal\s+(?:and\s+technical\s+)?charge|\bvaluation\s+charge", low):
            doc_lines.append(ln)
        elif re.search(r"\badministrative\s+(?:fee|charge)|\blogin\s+fee|\bconversion\s+fee", low):
            admin_lines.append(ln)
        elif re.search(r"\bpenal\s+(?:charge|interest)|\blate\s+payment\s+(?:charge|fee)|\boverdue\s+charge", low):
            penal_lines.append(ln)
        elif re.search(r"\b(?:bounce|nach|ecs|swap|cancellation|statement|duplicate\s+noc|rebooking|part[\s-]payment)\s+(?:fee|charge)", low):
            other_lines.append(ln)

    if proc_lines:
        charges.processing_fees = " | ".join(dict.fromkeys(proc_lines))[:350]
    if doc_lines:
        charges.documentation_charges = " | ".join(dict.fromkeys(doc_lines))[:300]
    if admin_lines:
        charges.administrative_charges = " | ".join(dict.fromkeys(admin_lines))[:300]
    if penal_lines:
        charges.penal_charges = " | ".join(dict.fromkeys(penal_lines))[:300]
    if other_lines:
        charges.other_charges = " | ".join(dict.fromkeys(other_lines))[:300]

    gst_app, gst_note = extract_gst_details(
        charges.processing_fees,
        charges.documentation_charges,
        charges.administrative_charges,
        charges.penal_charges,
        charges.other_charges,
        full_text[:4000],
    )
    if gst_app:
        charges.gst_applicable = True
        charges.gst_note = gst_note

    if proc_lines or doc_lines or penal_lines or other_lines:
        charges.raw_text = " | ".join(dict.fromkeys((proc_lines + penal_lines + other_lines)[:4]))[:400]

    return charges.processing_fees, charges


def _parse_hdfc_repayment(lines: List[str]) -> RepaymentTenure:
    # Filter out applicant-age / retirement / GST / notice lines so e.g. "Age 21 years" never becomes 252 months tenure
    tenure_safe_lines = [
        ln for ln in lines
        if not re.search(
            r"\b(?:age|years?\s+old|at\s+(?:loan\s+)?maturity|retirement|minimum\s+age|maximum\s+age|experience|vintage|itr|continuity)\b",
            ln,
            re.I,
        )
    ]
    ten = parse_repayment_tenure(tenure_safe_lines)
    for ln in lines:
        low = ln.lower()
        if not ten.moratorium_period and "moratorium" in low:
            ten.moratorium_period = _clean_text(ln)[:200]
        if not ten.repayment_frequency and any(k in low for k in ("emi", "monthly instalment", "quarterly", "half-yearly", "bullet repayment", "harvest")):
            ten.repayment_frequency = _clean_text(ln)[:180]
        if not ten.prepayment_rules and any(k in low for k in ("prepayment", "part payment", "part-payment", "pre-payment")):
            ten.prepayment_rules = _clean_text(ln)[:240]
        if not ten.foreclosure_charges and any(k in low for k in ("foreclosure", "pre-closure", "preclosure")):
            ten.foreclosure_charges = _clean_text(ln)[:240]
    return ten


def _extract_credit_score(text: str) -> Optional[str]:
    m = re.search(
        r"(?:cibil|credit\s+score)[^.\n]{0,45}?(?:of|above|minimum|at\s+least|>=?|score)?\s*(\d{3}(?:\s*(?:\+|and\s+above|or\s+above|to\s+\d{3}))?)",
        text,
        re.I,
    )
    if m:
        num = int(re.match(r"\d{3}", m.group(1)).group(0))
        if 550 <= num <= 900:
            return _clean_text(m.group(0))[:120]
    return None


def parse_hdfc_rate_page_html(
    html: str,
    url: str,
    product_key: str,
) -> Tuple[Optional[HdfcRateEntry], Optional[float], Optional[float], Optional[float]]:
    """Parse an official HDFC interest-rate & charges page into an HdfcRateEntry + benchmark tuple."""
    if not html or is_hdfc_waf_or_captcha(html):
        return None, None, None, None
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    container = _strip_hdfc_chrome(soup)
    lines = _clean_hdfc_lines(_extract_lines_from_node(container))
    full_text = " ".join(lines)

    canon_url = hdfc_canonicalize_url(url)
    benchmark, repo_pct, mclr_pct, rplr_pct, spread_pct = _extract_benchmark_info(full_text)
    eff_date = _extract_effective_date(full_text)

    slabs: List[Dict[str, Any]] = []
    min_candidates: List[float] = []
    max_candidates: List[float] = []

    for table in container.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        # Some HDFC tables put a banner row in rows[0] and real column headers in rows[1]
        header_row_idx = 0
        headers = [_clean_text(th.get_text(" ")).lower() for th in rows[0].find_all(["th", "td"])]
        if len(headers) == 1 and len(rows) >= 3:
            header_row_idx = 1
            headers = [_clean_text(th.get_text(" ")).lower() for th in rows[1].find_all(["th", "td"])]
        header_str = " ".join(headers)
        if any(skip in header_str for skip in ("fd ", "fixed deposit", "savings account", "forex")):
            continue

        is_irr_table = "irr" in header_str
        is_rate_table = is_irr_table or any(
            k in header_str for k in ("interest", "rate", "roi", "minimum", "maximum", "salaried", "self-employed", "slab", "effective", "fee", "charges")
        )
        if not is_rate_table:
            continue

        # Identify Min/Max IRR or Mean columns accurately
        mean_col_idx = next((i for i, h in enumerate(headers) if "mean" in h or "avg" in h), None)
        irr_min_idx = next((i for i, h in enumerate(headers) if "min" in h and "irr" in h), None)
        irr_max_idx = next((i for i, h in enumerate(headers) if "max" in h and "irr" in h), None)

        for tr in rows[header_row_idx + 1:]:
            cells = [_clean_text(td.get_text(" ")) for td in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            row_label = cells[0]
            # For Fee/Charges tables, ONLY parse rows explicitly labelled as Rack/Interest Rate/ROI
            if not is_irr_table and not any(k in header_str for k in ("interest", "rate", "roi", "minimum", "maximum")):
                if not re.search(r"\b(?:rack\s+interest|interest\s+rate|rate\s+of\s+interest|roi)\b", row_label, re.I):
                    continue
            if re.search(
                r"\b(?:processing\s+fee|foreclosure|prepayment|prepaid|pre-payment|premature|penal|margin|loan\s+amount|stamp\s+duty|gst|documentation|late\s+payment|delayed\s+payment|bounce|overdue|verification|valuation|return\s+charges|commitment|conversion|revision|swapping|escrow|non[\s-]compliance|non[\s-]adherence|operating\s+limit|individual\s+borrowers|non[\s-]individual|micro\s*&\s*small|principal\s+outstanding)\b",
                row_label,
                re.I,
            ):
                continue
            # Reject stray short-tenure 30/60/90-day 28% snippet embedded on non-card pages (e.g. Stand-Up India)
            if re.match(r"^\s*\d{1,3}\s+days?\s*$", row_label, re.I) and "stand-up" in canon_url.lower():
                continue

            row_rates: List[float] = []
            mean_val: Optional[float] = None

            if is_irr_table and irr_min_idx is not None and irr_max_idx is not None and irr_max_idx < len(cells):
                m_lo = re.search(r"(\d{1,2}(?:\.\d{1,2})?)", cells[irr_min_idx])
                m_hi = re.search(r"(\d{1,2}(?:\.\d{1,2})?)", cells[irr_max_idx])
                if m_lo and m_hi:
                    lo, hi = float(m_lo.group(1)), float(m_hi.group(1))
                    if 5.0 <= lo <= 45.0 and 5.0 <= hi <= 45.0:
                        row_rates = [min(lo, hi), max(lo, hi)]
            else:
                for ci, cell in enumerate(cells[1:], start=1):
                    # When HDFC writes "Policy Repo Rate + 2.60% to 8.05% = 8.60% to 14.05%", use RHS of '='!
                    target_cell = cell.split("=")[-1] if "=" in cell else cell
                    tc_low = target_cell.lower()
                    if any(
                        skip_tok in tc_low
                        for skip_tok in (
                            "applicable tax", "operating limit", "principal outstanding", "being prepaid",
                            "prepayment", "pre-payment", "delayed payment", "per month", "p.m.", "return charge",
                            "penalty", "penal", "gst", "non-compliance",
                        )
                    ):
                        continue
                    if re.search(r"\b(?:margin|ltv|processing|tenure|months?|years?)\b", tc_low) and "%" not in target_cell:
                        continue
                    pcts = [float(x) for x in re.findall(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", target_cell) if 5.0 <= float(x) <= 45.0]
                    if not pcts:
                        continue
                    if mean_col_idx is not None and ci == mean_col_idx:
                        mean_val = pcts[0]
                        continue
                    row_rates.extend(pcts)

            if row_rates:
                rmin = min(row_rates)
                rmax = max(row_rates) if len(set(row_rates)) > 1 else None
                min_candidates.append(rmin)
                if rmax is not None:
                    max_candidates.append(rmax)
                slab: Dict[str, Any] = {
                    "tier": row_label[:120],
                    "min_rate_pct": rmin,
                    "max_rate_pct": rmax,
                }
                if mean_val is not None:
                    slab["mean_rate_pct"] = mean_val
                slabs.append(slab)

    # Also parse text-level interest rate info if tables were empty or partial
    text_info = _parse_hdfc_interest_rate_info(full_text)
    is_standup_stray = "stand-up" in canon_url.lower() and text_info.min_rate_pct is not None and text_info.min_rate_pct >= 25.0
    if not is_standup_stray:
        if not min_candidates and text_info.min_rate_pct is not None:
            min_candidates.append(text_info.min_rate_pct)
        if not max_candidates and text_info.max_rate_pct is not None:
            max_candidates.append(text_info.max_rate_pct)

    proc_fee, charges = _parse_hdfc_charges(lines, full_text)
    ten = _parse_hdfc_repayment(lines)

    entry = HdfcRateEntry(
        product_key=product_key,
        min_rate_pct=min(min_candidates) if min_candidates else None,
        max_rate_pct=max(max_candidates) if max_candidates else None,
        rate_type=text_info.rate_type,
        benchmark=benchmark or text_info.benchmark,
        spread_pct=spread_pct or text_info.spread_pct,
        effective_date=eff_date or text_info.effective_date,
        slabs=slabs[:20],
        concessions=text_info.category_concessions,
        women_concession_pct=text_info.women_concession_pct,
        raw_text=(None if is_standup_stray else text_info.raw_text) or (" | ".join(f"{s['tier']}: {s['min_rate_pct']}%" for s in slabs[:4]) or None),
        source_url=canon_url,
        processing_fees=proc_fee,
        prepayment_rules=ten.prepayment_rules,
        foreclosure_charges=ten.foreclosure_charges,
        penal_charges=charges.penal_charges,
        documentation_charges=charges.documentation_charges,
        gst_applicable=charges.gst_applicable,
        gst_note=charges.gst_note,
    )
    if entry.min_rate_pct is None and not entry.processing_fees and not entry.slabs and not repo_pct and not mclr_pct:
        return None, repo_pct, mclr_pct, rplr_pct
    return entry, repo_pct, mclr_pct, rplr_pct


def _extract_hdfc_sections(container: Tag, base_url: str) -> Tuple[Dict[str, List[str]], List[str], List[Dict[str, str]], List[str]]:
    """Extract semantic sections from AEM accordions, tabs, headings, and tables + valid apply/PDF links."""
    sections: Dict[str, List[str]] = {}
    valid_apply_links: List[str] = []
    invalid_apply_links: List[Dict[str, str]] = []
    pdf_links: List[str] = []

    def _collect_links(node: Tag, is_apply_bucket: bool = False) -> None:
        for a in node.find_all("a", href=True):
            raw_href = html_lib.unescape(str(a["href"]).strip())
            if not raw_href:
                continue
            label = _clean_text(a.get_text(" ")).lower()
            if raw_href.startswith("#") or raw_href.lower().startswith(("javascript:", "mailto:", "tel:")):
                if is_apply_bucket or "apply" in label:
                    invalid_apply_links.append({"url": raw_href, "reason": "non_http_action"})
                continue
            full = urljoin(base_url, raw_href).replace(" ", "%20")
            if is_hdfc_boilerplate_url(full):
                continue
            is_pdf = full.lower().split("?")[0].endswith(".pdf")
            if is_pdf:
                if full not in pdf_links:
                    pdf_links.append(full)
                continue
            if is_apply_bucket or any(k in label for k in ("apply now", "apply online", "get started", "instant apply")) or any(
                h in full.lower() for h in ("connect.hdfc.bank.in", "applyonline.hdfc.bank.in", "applynow.hdfc.bank.in", "applycarloan.hdfc.bank.in", "jansamarth.in", "pmvidyalaxmi.co.in")
            ):
                ok, reason = validate_hdfc_application_url(full)
                if ok:
                    clean_apply = hdfc_canonicalize_url(full)
                    if clean_apply and clean_apply not in valid_apply_links:
                        valid_apply_links.append(clean_apply)
                elif reason and reason != "irrelevant_utility_link":
                    invalid_apply_links.append({"url": full, "reason": reason})

    _collect_links(container)

    # 1. AEM Accordion items (.cmp-accordion__item)
    for item in container.select(".cmp-accordion__item"):
        title_el = item.select_one(".cmp-accordion__title, .cmp-accordion__button, h2, h3")
        panel_el = item.select_one(".cmp-accordion__panel, .accordion-content")
        if title_el and panel_el:
            title_low = _clean_text(title_el.get_text(" ")).lower().rstrip(":")
            bucket = next((v for k, v in HDFC_TAB_ALIASES.items() if k in title_low), "features")
            lines = _clean_hdfc_lines(_extract_lines_from_node(panel_el))
            if lines:
                sections.setdefault(bucket, []).extend(lines)
                _collect_links(panel_el, is_apply_bucket=(bucket == "apply_online"))

    # 2. Key-value HTML tables
    for table in container.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                k = cells[0].lower().rstrip(":")
                v = " | ".join(cells[1:])
                row_txt = f"{cells[0]}: {v}"
                if any(w in k for w in ("interest", "rate", "roi")):
                    sections.setdefault("interest_rates", []).append(row_txt)
                elif any(w in k for w in ("fee", "charge", "penalty", "gst")):
                    sections.setdefault("fees", []).append(row_txt)
                elif any(w in k for w in ("eligib", "age", "income", "cibil", "credit score")):
                    sections.setdefault("eligibility", []).append(row_txt)
                elif any(w in k for w in ("document", "kyc")):
                    sections.setdefault("documents", []).append(row_txt)
                elif any(w in k for w in ("tenure", "repayment", "moratorium", "prepayment", "foreclosure")):
                    sections.setdefault("repayment", []).append(row_txt)
                elif any(w in k for w in ("amount", "quantum", "limit", "margin", "ltv")):
                    sections.setdefault("quantum", []).append(row_txt)
                elif any(w in k for w in ("collateral", "security", "guarantor")):
                    sections.setdefault("collateral", []).append(row_txt)
                elif any(w in k for w in ("benefit", "subsidy", "concession")):
                    sections.setdefault("benefits", []).append(row_txt)
                elif any(w in k for w in ("purpose", "overview")):
                    sections.setdefault("purpose", []).append(row_txt)

    # 3. Heading-based section slicing
    for h in container.find_all(["h2", "h3"]):
        if h.find_parent(class_="cmp-accordion__item"):
            continue
        title_low = _clean_text(h.get_text(" ")).lower().rstrip(":")
        bucket = next((v for k, v in HDFC_TAB_ALIASES.items() if k in title_low), None)
        if not bucket:
            continue
        collected: List[str] = []
        for sib in h.find_next_siblings():
            if sib.name in {"h1", "h2", "h3"}:
                break
            collected.extend(_extract_lines_from_node(sib))
            _collect_links(sib, is_apply_bucket=(bucket == "apply_online"))
            if len(collected) >= 35:
                break
        cleaned = _clean_hdfc_lines(collected)
        if cleaned:
            sections.setdefault(bucket, []).extend(cleaned)

    return sections, valid_apply_links, invalid_apply_links, pdf_links


def _extract_product_title(soup: BeautifulSoup, container: Tag, fallback_title: Optional[str], url: str) -> str:
    bad_h1 = (
        "access denied",
        "documents checklist",
        "document checklist",
        "disbursement stage",
        "frequently asked",
        "terms and conditions",
        "terms & conditions",
        "emi calculator",
        "eligibility criteria",
        "interest rates and charges",
        "how to apply",
        "apply now",
    )
    for sel in ("h1.page-title", "h1.cmp-title__text", "h1"):
        for h in (container.select(sel) or soup.select(sel)):
            title = _clean_text(h.get_text(" "))
            if title and 3 <= len(title) <= 140 and not any(b in title.lower() for b in bad_h1):
                return title
    if soup.title and soup.title.string:
        raw = _clean_text(soup.title.string)
        raw = re.split(r"\s*[|–—]\s*HDFC", raw, maxsplit=1, flags=re.I)[0]
        raw = re.split(r"\s*-\s*Apply\b", raw, maxsplit=1, flags=re.I)[0]
        if raw and not any(b in raw.lower() for b in ("documents checklist", "disbursement stage")):
            return raw[:140]
    if fallback_title:
        return fallback_title
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return slug.replace("-", " ").title() or "HDFC Bank Loan"


def parse_hdfc_product_html(
    html: str,
    url: str,
    categories: List[str],
    verified_at: str,
    *,
    is_js_rendered: bool = False,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    """Parse an official HDFC Bank product HTML page into a strictly null-preserving LoanProductRecord."""
    if not html or is_hdfc_waf_or_captcha(html):
        return None
    canon_url = hdfc_canonicalize_url(url)
    path = urlparse(canon_url).path.rstrip("/")
    if not path or path in _HDFC_CATEGORY_HUB_PATHS or is_hdfc_boilerplate_url(canon_url):
        return None

    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    container = _strip_hdfc_chrome(soup)
    all_lines = _clean_hdfc_lines(_extract_lines_from_node(container))
    full_text = " ".join(all_lines)
    if len(full_text) < 40:
        return None

    loan_name = _extract_product_title(soup, container, fallback_title, canon_url)
    if re.search(r"page not found|404 error|access denied", loan_name, re.I):
        return None

    sections, valid_apply_links, invalid_apply_links, pdf_links = _extract_hdfc_sections(container, canon_url)

    purpose_lines = sections.get("purpose", [])
    feature_lines = sections.get("features", [])
    elig_lines = _clean_hdfc_lines(sections.get("eligibility", []))
    doc_lines = _clean_hdfc_lines(sections.get("documents", []))
    benefit_lines = _clean_hdfc_lines(sections.get("benefits", []))
    rate_lines = _clean_hdfc_lines(sections.get("interest_rates", []))
    fee_lines = _clean_hdfc_lines(sections.get("fees", []))
    repay_lines = _clean_hdfc_lines(sections.get("repayment", []))
    quantum_lines = _clean_hdfc_lines(sections.get("quantum", []))
    apply_lines = _clean_hdfc_lines(sections.get("apply_online", []))
    collateral_lines = _clean_hdfc_lines(sections.get("collateral", []))

    desc_source = purpose_lines or feature_lines or all_lines[:5]
    description = " ".join(desc_source[:3])[:650] if desc_source else None
    loan_purpose = " ".join(purpose_lines[:2])[:400] if purpose_lines else None

    # Fallback line harvesting when AEM renders sections without explicit headings
    if not elig_lines:
        elig_lines = [ln for ln in all_lines if re.search(r"\b(?:eligible|eligibility|salaried|self-employed|applicant|cibil|credit score|age\s*[:\-]|citizen|resident)\b", ln, re.I)][:12]
    if not doc_lines:
        doc_lines = [ln for ln in all_lines if re.search(r"\b(?:pan\s+card|aadhaar|passport|voter\s+id|salary\s+slip|bank\s+statement|itr|form\s+16|title\s+deed|kyc|property\s+document|address\s+proof|identity\s+proof)\b", ln, re.I)][:14]
    if not benefit_lines:
        benefit_lines = [ln for ln in all_lines if re.search(r"\b(?:subsidy|subvention|concession|section\s+80|section\s+24|pmay|csis|women|government|zero\s+foreclosure|no\s+collateral|collateral[\s-]free|tax\s+benefit)\b", ln, re.I)][:10]

    elig_text = " ".join(elig_lines + all_lines[:15])
    age_limits = parse_age_limits(elig_text, source_url=canon_url)
    income_limits = parse_income_limits(elig_text)
    employment_types, target_customers, helper_credit_score, experience_req = _extract_employment_and_customer_details(
        elig_lines,
        purpose_lines or ([description] if description else []),
        feature_lines,
        categories or ["personal"],
    )
    credit_score = _extract_credit_score(elig_text) or helper_credit_score

    loan_amount = _parse_hdfc_loan_amount(quantum_lines + feature_lines + all_lines, full_text)
    interest_rate = _parse_hdfc_interest_rate_info(" ".join(rate_lines) if rate_lines else full_text[:5000])
    repayment_tenure = _parse_hdfc_repayment(repay_lines + feature_lines + all_lines)
    processing_fees, charges = _parse_hdfc_charges(fee_lines + all_lines, full_text)
    collateral_info = _extract_collateral_info(collateral_lines + feature_lines + elig_lines)
    special_features = _extract_special_features(
        benefit_lines,
        feature_lines,
        elig_lines,
        rate_lines,
        sections.get("terms", []),
        sections.get("faqs", []),
    )
    docs_breakdown = _categorize_documents(doc_lines)

    # Credit cards are revolving credit lines without fixed loan tenure
    is_credit_card = "credit card" in loan_name.lower() and "loan on credit card" not in loan_name.lower()
    if is_credit_card and repayment_tenure.max_months is None:
        repayment_tenure.raw_text = repayment_tenure.raw_text or None

    # Determine application status honestly
    if valid_apply_links:
        app_status = "online_application_available"
    elif re.search(r"visit\s+(?:your\s+)?nearest\s+(?:hdfc\s+)?branch|apply\s+at\s+(?:the\s+)?branch|offline\s+at\s+(?:any\s+)?branch", full_text, re.I):
        app_status = "branch_application_required"
    else:
        app_status = "not_disclosed"

    app_info = ApplicationDetails(
        application_status=app_status,
        official_application_url=valid_apply_links[0] if valid_apply_links else None,
        alternate_application_urls=valid_apply_links[1:] if len(valid_apply_links) > 1 else [],
        invalid_application_links=invalid_apply_links,
        application_procedure=apply_lines[:10],
    )

    eff_date = _extract_effective_date(full_text) or interest_rate.effective_date
    slug_digest = hashlib.sha1(canon_url.encode("utf-8")).hexdigest()[:10]
    product_id = f"hdfc-{slug_digest}"

    field_sources: Dict[str, str] = {"basic_info": canon_url}
    if interest_rate.min_rate_pct is not None or interest_rate.raw_text:
        field_sources["interest_rate"] = canon_url
    if loan_amount.min_amount_inr is not None or loan_amount.max_amount_inr is not None:
        field_sources["loan_amount"] = canon_url
    if age_limits.data_status == "verified":
        field_sources["age_limits"] = canon_url
    if income_limits.min_monthly_income_inr is not None or income_limits.min_annual_income_inr is not None:
        field_sources["income_limits"] = canon_url
    if processing_fees:
        field_sources["processing_fees"] = canon_url
    if doc_lines:
        field_sources["required_documents"] = canon_url
    if benefit_lines:
        field_sources["special_benefits"] = canon_url

    primary_cat = categories[0] if categories else "personal"
    record = LoanProductRecord(
        product_id=product_id,
        bank=HDFC_BANK_ID,
        bank_name=HDFC_BANK_NAME,
        loan_name=loan_name,
        primary_category=primary_cat,
        category_tags=list(dict.fromkeys(categories or [primary_cat])),
        description=description,
        loan_purpose=loan_purpose,
        target_customers=target_customers or None,
        eligibility_criteria=elig_lines or None,
        employment_types=employment_types or None,
        credit_score_requirement=credit_score,
        experience_requirement=experience_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=loan_amount,
        interest_rate=interest_rate,
        repayment_tenure=repayment_tenure,
        processing_fees=processing_fees,
        charges=charges,
        special_benefits=benefit_lines or None,
        special_features=special_features,
        collateral_requirements=collateral_info,
        required_documents=doc_lines or None,
        documents_breakdown=docs_breakdown,
        application_links=valid_apply_links,
        application_info=app_info,
        source_urls=[canon_url],
        source_pdfs=pdf_links[:10],
        field_sources=field_sources,
        extraction_method="html_bs4+js" if is_js_rendered else "html_bs4",
        published_effective_date=eff_date,
        verified_at=verified_at,
    )
    if is_credit_card and record.repayment_tenure.max_months is None:
        record.field_status["repayment_tenure"] = "not_applicable"
    record.compute_missing_fields()
    return record


def parse_hdfc_product_pdf(
    pdf_bytes: bytes,
    url: str,
    categories: List[str],
    verified_at: str,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    extracted = extract_pdf_content(pdf_bytes)
    if extracted.error and not extracted.text:
        return None
    text = _clean_text(extracted.text)
    if len(text) < 60:
        return None

    canon_url = hdfc_canonicalize_url(url)
    lines = _clean_hdfc_lines(re.split(r"(?<=[.!?])\s+|\n+", text))
    title = fallback_title or urlparse(canon_url).path.rsplit("/", 1)[-1].replace(".pdf", "").replace("-", " ").title()
    primary_cat = categories[0] if categories else "business"
    pdf_digest = hashlib.sha1(canon_url.encode("utf-8")).hexdigest()[:10]

    proc_fee, charges = _parse_hdfc_charges(lines, text)
    ir = _parse_hdfc_interest_rate_info(text)
    amt = _parse_hdfc_loan_amount(lines, text)
    ten = _parse_hdfc_repayment(lines)
    eff_date = parse_pdf_effective_date(text) or _extract_effective_date(text)

    elig_lines = [ln for ln in lines if re.search(r"eligib|applicant|cibil|credit score|salaried|borrower", ln, re.I)][:8]
    doc_lines = [ln for ln in lines if re.search(r"kyc|aadhaar|pan\b|salary slip|itr|document|statement|title deed", ln, re.I)][:10]

    rec = LoanProductRecord(
        product_id=f"hdfc-pdf-{pdf_digest}",
        bank=HDFC_BANK_ID,
        bank_name=HDFC_BANK_NAME,
        loan_name=title,
        primary_category=primary_cat,
        category_tags=list(dict.fromkeys(categories or [primary_cat])),
        description=" ".join(lines[:3])[:650] if lines else None,
        loan_purpose=" ".join(lines[:2])[:400] if lines else None,
        eligibility_criteria=elig_lines or None,
        age_limits=parse_age_limits(text, source_url=canon_url),
        income_limits=parse_income_limits(text),
        loan_amount=amt,
        interest_rate=ir,
        repayment_tenure=ten,
        processing_fees=proc_fee,
        charges=charges,
        required_documents=doc_lines or None,
        documents_breakdown=_categorize_documents(doc_lines),
        source_urls=[canon_url],
        source_pdfs=[canon_url],
        field_sources={"basic_info": canon_url},
        extraction_method=f"pdf_{extracted.parser_used}",
        published_effective_date=eff_date,
        verified_at=verified_at,
    )
    rec.compute_missing_fields()
    return rec


def merge_hdfc_subpage_into_product(
    record: LoanProductRecord,
    html: str,
    subpage_url: str,
    all_conflicts: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Merge HDFC supplemental subpages (/interest-rates-and-charges, /eligibility, /documentation) into parent."""
    if not html or is_hdfc_waf_or_captcha(html):
        return
    canon = hdfc_canonicalize_url(subpage_url)
    low_u = canon.lower()
    if canon not in record.source_urls:
        record.source_urls.append(canon)

    if any(k in low_u for k in ("interest-rates", "fees-and-charges")):
        entry, _, _, _ = parse_hdfc_rate_page_html(html, canon, "subpage")
        if entry:
            if entry.min_rate_pct is not None:
                if record.interest_rate.min_rate_pct is not None:
                    conflict = record_rate_conflict_if_any(
                        record=record,
                        page_min=record.interest_rate.min_rate_pct,
                        page_max=record.interest_rate.max_rate_pct,
                        table_min=entry.min_rate_pct,
                        table_max=entry.max_rate_pct,
                        table_source_url=canon,
                        table_eff_date=entry.effective_date,
                    )
                    if conflict and all_conflicts is not None:
                        all_conflicts.append(conflict)
                # Official dedicated rate subpage is preferred for rates
                record.interest_rate.min_rate_pct = entry.min_rate_pct
                if entry.max_rate_pct is not None:
                    record.interest_rate.max_rate_pct = entry.max_rate_pct
                record.field_sources["interest_rate"] = canon
            if entry.benchmark and not record.interest_rate.benchmark:
                record.interest_rate.benchmark = entry.benchmark
            if entry.spread_pct and not record.interest_rate.spread_pct:
                record.interest_rate.spread_pct = entry.spread_pct
            if entry.rate_type and not record.interest_rate.rate_type:
                record.interest_rate.rate_type = entry.rate_type
            if entry.effective_date:
                record.interest_rate.effective_date = entry.effective_date
                record.published_effective_date = entry.effective_date
            if entry.slabs and not record.interest_rate.rate_slabs:
                record.interest_rate.rate_slabs = entry.slabs
            if entry.women_concession_pct is not None and record.interest_rate.women_concession_pct is None:
                record.interest_rate.women_concession_pct = entry.women_concession_pct
            if entry.processing_fees:
                record.processing_fees = record.processing_fees or entry.processing_fees
                record.charges.processing_fees = record.charges.processing_fees or entry.processing_fees
                record.field_sources.setdefault("processing_fees", canon)
            if entry.penal_charges and not record.charges.penal_charges:
                record.charges.penal_charges = entry.penal_charges
            if entry.documentation_charges and not record.charges.documentation_charges:
                record.charges.documentation_charges = entry.documentation_charges
            if entry.prepayment_rules and not record.repayment_tenure.prepayment_rules:
                record.repayment_tenure.prepayment_rules = entry.prepayment_rules
            if entry.foreclosure_charges and not record.repayment_tenure.foreclosure_charges:
                record.repayment_tenure.foreclosure_charges = entry.foreclosure_charges
            if entry.gst_applicable:
                record.charges.gst_applicable = True
                record.charges.gst_note = record.charges.gst_note or entry.gst_note
        return

    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")
    container = _strip_hdfc_chrome(soup)
    lines = _clean_hdfc_lines(_extract_lines_from_node(container))
    full_text = " ".join(lines)

    if "eligib" in low_u:
        if not record.eligibility_criteria and lines:
            record.eligibility_criteria = lines[:15]
            record.field_sources.setdefault("eligibility_criteria", canon)
        parsed_age = parse_age_limits(full_text, source_url=canon)
        if parsed_age.data_status == "verified" and record.age_limits.data_status != "verified":
            record.age_limits = parsed_age
            record.field_sources["age_limits"] = canon
        if record.income_limits.min_monthly_income_inr is None and record.income_limits.min_annual_income_inr is None:
            parsed_inc = parse_income_limits(full_text)
            if parsed_inc.min_monthly_income_inr is not None or parsed_inc.min_annual_income_inr is not None:
                record.income_limits = parsed_inc
                record.field_sources.setdefault("income_limits", canon)
        if not record.credit_score_requirement:
            cs = _extract_credit_score(full_text)
            if cs:
                record.credit_score_requirement = cs

    if "document" in low_u and lines:
        existing_docs = list(record.required_documents or [])
        merged_docs = list(dict.fromkeys(existing_docs + lines[:20]))
        record.required_documents = merged_docs
        record.documents_breakdown = _categorize_documents(merged_docs)
        record.field_sources.setdefault("required_documents", canon)


def _match_registry_rate(loan_name: str, registry: HdfcRateAndChargeRegistry) -> Optional[HdfcRateEntry]:
    low = loan_name.lower()
    for rate_key, phrases in _HDFC_RATE_MATCH_RULES:
        if rate_key in registry.scheme_rates and any(p in low for p in phrases):
            return registry.scheme_rates[rate_key]
    return None


def enrich_hdfc_product(
    record: LoanProductRecord,
    registry: HdfcRateAndChargeRegistry,
    all_conflicts: List[Dict[str, Any]],
) -> None:
    """Enrich product record using centralized HDFC rate schedules without fabricating unavailable fields."""
    entry = _match_registry_rate(record.loan_name, registry)
    if entry and entry.min_rate_pct is not None:
        conflict = record_rate_conflict_if_any(
            record=record,
            page_min=record.interest_rate.min_rate_pct,
            page_max=record.interest_rate.max_rate_pct,
            table_min=entry.min_rate_pct,
            table_max=entry.max_rate_pct,
            table_source_url=entry.source_url,
            table_eff_date=entry.effective_date,
        )
        if conflict:
            all_conflicts.append(conflict)
            page_key = _date_sort_key(record.interest_rate.effective_date)
            sched_key = _date_sort_key(entry.effective_date)
            if sched_key >= page_key:
                record.interest_rate.min_rate_pct = entry.min_rate_pct
                record.interest_rate.max_rate_pct = entry.max_rate_pct
                if entry.effective_date:
                    record.interest_rate.effective_date = entry.effective_date
                if entry.source_url:
                    record.field_sources["interest_rate"] = entry.source_url
        else:
            if record.interest_rate.min_rate_pct is None:
                record.interest_rate.min_rate_pct = entry.min_rate_pct
            if record.interest_rate.max_rate_pct is None and entry.max_rate_pct is not None:
                record.interest_rate.max_rate_pct = entry.max_rate_pct
            if entry.source_url:
                record.field_sources.setdefault("interest_rate", entry.source_url)

        if not record.interest_rate.benchmark and entry.benchmark:
            record.interest_rate.benchmark = entry.benchmark
        if not record.interest_rate.spread_pct and entry.spread_pct:
            record.interest_rate.spread_pct = entry.spread_pct
        if not record.interest_rate.rate_type and entry.rate_type:
            record.interest_rate.rate_type = entry.rate_type
        if not record.interest_rate.rate_slabs and entry.slabs:
            record.interest_rate.rate_slabs = entry.slabs
        if record.interest_rate.women_concession_pct is None and entry.women_concession_pct is not None:
            record.interest_rate.women_concession_pct = entry.women_concession_pct
        if not record.processing_fees and entry.processing_fees:
            record.processing_fees = entry.processing_fees
            record.charges.processing_fees = entry.processing_fees
            if entry.source_url:
                record.field_sources.setdefault("processing_fees", entry.source_url)
        if not record.charges.penal_charges and entry.penal_charges:
            record.charges.penal_charges = entry.penal_charges
        if not record.repayment_tenure.prepayment_rules and entry.prepayment_rules:
            record.repayment_tenure.prepayment_rules = entry.prepayment_rules
        if not record.repayment_tenure.foreclosure_charges and entry.foreclosure_charges:
            record.repayment_tenure.foreclosure_charges = entry.foreclosure_charges
        if entry.gst_applicable:
            record.charges.gst_applicable = True
            record.charges.gst_note = record.charges.gst_note or entry.gst_note
        if entry.source_url and entry.source_url not in record.source_urls:
            record.source_urls.append(entry.source_url)
        if "rate_table" not in record.extraction_method:
            record.extraction_method = f"{record.extraction_method}+rate_table"

    if not record.interest_rate.benchmark:
        if "home" in record.category_tags and registry.repo_rate_pct is not None:
            record.interest_rate.benchmark = f"Repo Rate ({registry.repo_rate_pct:.2f}%)"
        elif registry.mclr_1yr_pct is not None and "business" in record.category_tags:
            record.interest_rate.benchmark = f"1-Year MCLR ({registry.mclr_1yr_pct:.2f}%)"

    # Evidence-based women / disability tagging
    combined = " ".join(
        [
            record.loan_name,
            record.description or "",
            " ".join(record.eligibility_criteria or []),
            " ".join(record.special_benefits or []),
        ]
    ).lower()
    if (
        record.interest_rate.women_concession_pct is not None
        or any(k in combined for k in ("women borrower", "women entrepreneur", "female applicant", "loan for women", "stand-up india", "stand up india", "mahila"))
    ):
        if "women" not in record.category_tags:
            record.category_tags.append("women")
    if any(k in combined for k in ("divyang", "differently abled", "differently-abled", "persons with disabilit", "physically disabled")):
        if "disability" not in record.category_tags:
            record.category_tags.append("disability")

    record.compute_missing_fields()


def sanitize_hdfc_field_sources(record: LoanProductRecord) -> None:
    """Keep field_sources consistent with populated fields."""
    if not record.age_limits or record.age_limits.data_status != "verified":
        record.field_sources.pop("age_limits", None)
    if record.interest_rate.min_rate_pct is None and not record.interest_rate.raw_text:
        record.field_sources.pop("interest_rate", None)
    if not record.processing_fees:
        record.field_sources.pop("processing_fees", None)


__all__ = [
    "HdfcRateAndChargeRegistry",
    "HdfcRateEntry",
    "_date_sort_key",
    "enrich_hdfc_product",
    "extract_pagination_links",
    "hdfc_canonicalize_url",
    "is_hdfc_boilerplate_url",
    "is_hdfc_subpage_url",
    "is_hdfc_waf_or_captcha",
    "merge_hdfc_subpage_into_product",
    "parse_hdfc_product_html",
    "parse_hdfc_product_pdf",
    "parse_hdfc_rate_page_html",
    "resolve_hdfc_parent_product_url",
    "sanitize_hdfc_field_sources",
    "validate_hdfc_application_url",
]
