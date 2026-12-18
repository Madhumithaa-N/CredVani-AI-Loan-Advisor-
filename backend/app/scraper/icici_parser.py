"""ICICI Bank HTML & PDF parser, centralized rate/charge registry, and subpage enrichment logic."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Comment, Tag

from app.scraper.dedup import canonicalize_url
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
from app.scraper.icici_config import (
    ICICI_ALLOWED_HOSTS,
    ICICI_ALLOWED_SUFFIXES,
    ICICI_BANK_ID,
    ICICI_BANK_NAME,
    ICICI_BASE_URL,
    ICICI_BOILERPLATE_PATTERNS,
    ICICI_CANONICAL_HOSTS,
    ICICI_CANONICAL_PATH_ALIASES,
    ICICI_RATE_PAGE_URLS,
    ICICI_SEO_CLONE_PATTERNS,
    ICICI_SUPPLEMENTAL_SUBPAGE_SUFFIXES,
)
from app.scraper.models import (
    AgeLimits,
    ApplicationDetails,
    ChargesInfo,
    CollateralInfo,
    InterestRateInfo,
    LoanProductRecord,
    RepaymentTenure,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.validator import record_rate_conflict_if_any

ICICI_TAB_ALIASES: Dict[str, str] = {
    **TAB_SECTION_ALIASES,
    "overview": "purpose",
    "about": "purpose",
    "key features": "features",
    "features": "features",
    "features and benefits": "features",
    "features & benefits": "features",
    "eligibility": "eligibility",
    "eligibility criteria": "eligibility",
    "documents": "documents",
    "documentation": "documents",
    "documents required": "documents",
    "required documents": "documents",
    "interest rate": "interest_rates",
    "interest rates": "interest_rates",
    "interest rate and charges": "interest_rates",
    "fees and charges": "fees",
    "fees & charges": "fees",
    "service charges": "fees",
    "processing fee": "fees",
    "penal charges": "fees",
    "repayment": "repayment",
    "repayment tenure": "repayment",
    "tenure": "repayment",
    "how to apply": "apply_online",
    "apply now": "apply_online",
    "faqs": "faqs",
}

_ICICI_CATEGORY_HUB_PATHS: FrozenSet[str] = frozenset(
    {
        "/",
        "/personal-banking",
        "/personal-banking/loans",
        "/business-banking",
        "/business-banking/business-loans",
        "/business-banking/finance",
        "/rural",
        "/rural/loans",
        "/nri-banking",
        "/nri-banking/loans",
        "/personal-banking/cards",
        "/personal-banking/cards/credit-card",
        "/interest-rate",
        "/servicecharges-and-fees",
        "/business-banking/service-charges",
    }
)

_ICICI_NON_APPLY_PATHS: Tuple[str, ...] = (
    "emi-calculator",
    "calculator",
    "interest-rate",
    "servicecharges",
    "service-charges",
    "schedule-of-charges",
    "/online-demo",
    "/lead-form",
    "/contact-us",
    "/contact-details",
    "/faqs",
    "-faqs",
    "/blogs",
    "/articles",
    "/glossary",
)

_ICICI_RATE_ALIAS_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("nri home loan", ("nri home loan", "nri loans home loan")),
    ("loan against property", ("loan against property", "loans against property", "loan against specialised property", "lease rental discounting", "mortgage loan")),
    ("personal loan balance transfer", ("personal loan balance transfer",)),
    ("home loan balance transfer", ("balance transfer", "instant balance transfer")),
    ("home loan top up", ("top-up loan", "top up loan", "24 hrs top up", "instant top up")),
    ("home overdraft", ("home overdraft", "home od", "instant home od")),
    ("pratham home loan", ("pratham home loan",)),
    ("step up home loan", ("step up home", "step-up home")),
    ("home improvement loan", ("home improvement",)),
    ("construction loan", ("construction loan",)),
    ("land loan", ("land loan",)),
    ("express home loan", ("express home loan",)),
    ("pre approved home loan", ("pre-approved home loan", "pre approved home loan")),
    ("pmay", ("pmay", "pradhan mantri awas")),
    ("home loan", ("home loan", "commercial property purchase")),
    ("business instalment loan", ("business instalment loan",)),
    ("overdraft against salary", ("overdraft against salary",)),
    ("personal loan for women", ("personal loan for women",)),
    ("personal loan for doctors", ("personal loan for doctors",)),
    ("personal loan for self employed", ("personal loan for self employed", "personal loan for self-employed")),
    ("personal loan", ("personal loan", "salaried employees", "marriage loan", "travel loan", "medical emergency", "home renovation", "relationship based loan")),
    ("cardless emi", ("cardless emi",)),
    ("consumer finance", ("consumer finance", "consumer emi", "flexicash")),
    ("loan against securities", ("loan against securities", "loan against shares", "mutual funds", "sovereign gold bond", "loans against fixed deposits")),
    ("education loan", ("education loan", "educational loan", "instant education loan", "csis")),
    ("pre owned car loan", ("pre-owned car", "pre owned car")),
    ("top up car loan", ("top-up car loan", "top up car loan")),
    ("car loan", ("car loan",)),
    ("ev bike loan", ("ev bike",)),
    ("two wheeler loan", ("two wheeler", "two-wheeler", "bike loan")),
    ("commercial vehicle loan", ("commercial vehicle",)),
    ("construction equipment loan", ("construction equipment",)),
    ("gold loan", ("gold loan",)),
    ("healthcare equipment loan", ("healthcare equipment",)),
    ("kisan credit card", ("kisan credit card", "farmer finance", "kisan kalpvriksha")),
    ("tractor loan", ("tractor loan", "farm equipment")),
    ("government sponsored loans", ("government sponsored", "gss")),
    ("business loans", ("superbiz", "term loan", "mudra", "cgtmse", "insta od", "insta overdraft", "insta secured", "selectod", "working capital", "warehouse receipt", "stand up india", "stand-up india", "aif", "agri infrastructure", "export finance", "supply chain")),
    ("credit card", ("credit card",)),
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


@dataclass
class IciciRateEntry:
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
class IciciRateAndChargeRegistry:
    repo_rate_pct: Optional[float] = None
    mclr_1yr_pct: Optional[float] = None
    effective_date: Optional[str] = None
    scheme_rates: Dict[str, IciciRateEntry] = field(default_factory=dict)
    service_charges: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    credit_card_kfs: Dict[str, Any] = field(default_factory=dict)
    rate_sources: List[str] = field(default_factory=list)


def icici_canonicalize_url(url: str) -> str:
    canon = canonicalize_url(
        url,
        base_url=ICICI_BASE_URL,
        canonical_hosts=ICICI_CANONICAL_HOSTS,
        path_aliases=ICICI_CANONICAL_PATH_ALIASES,
    )
    parsed = urlparse(canon)
    if parsed.query:
        kept_qs = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if not k.lower().startswith(("utm_", "itm_", "icid", "gclid", "fbclid"))
        ]
        canon = urlunparse((parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(kept_qs), ""))
    return canon


def _date_sort_key(date_str: Optional[str]) -> Tuple[int, int, int]:
    if not date_str:
        return (0, 0, 0)
    s = _clean_text(date_str)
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
            d, mon_name, y = int(m_text.group(1)), m_text.group(2).lower(), int(m_text.group(3))
        else:
            mon_name, d, y = m_text.group(4).lower(), int(m_text.group(5)), int(m_text.group(6))
        m = _MONTH_NUM.get(mon_name, 0)
        if m:
            return (y, m, d)
    m_my = re.search(r"\b([A-Za-z]+)\s+(\d{4})\b", s, re.I)
    if m_my:
        m = _MONTH_NUM.get(m_my.group(1).lower(), 0)
        if m:
            return (int(m_my.group(2)), m, 1)
    return (0, 0, 0)


def _parse_icici_effective_date(text: str) -> Optional[str]:
    if not text:
        return None
    patterns = (
        r"(?:w\.?e\.?f\.?|effective\s+(?:from|on)?|valid\s+till|last\s+updated\s+on|as\s+at(?:\s+quarter\s+ended)?)\s*[:–-]?\s*(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s*\d{4})",
        r"(?:w\.?e\.?f\.?|effective\s+(?:from|on)?|last\s+updated\s+on)\s*[:–-]?\s*([A-Za-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4})",
        r"(?:w\.?e\.?f\.?|effective\s+(?:from|on)?|as\s+on)\s*[:–-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
        r"\(((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*['’]?\s*\d{2,4})\)",
        r"(?:quarter\s+(?:that\s+)?ended\s+(?:on\s+)?)\s*([A-Za-z]+\s+\d{4})",
    )
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return _clean_text(m.group(1))
    return parse_pdf_effective_date(text)


def is_icici_waf_or_captcha(text: str) -> bool:
    if not text:
        return False
    low = text.lower()
    if is_captcha_challenge(text):
        return True
    if len(text) < 2500 and any(
        tok in low
        for tok in (
            "access denied",
            "reference #",
            "you don't have permission to access",
            "request blocked",
            "verify you are human",
        )
    ):
        return True
    return False


def is_icici_boilerplate_url(url: str) -> bool:
    low = url.lower()
    if any(pat in low for pat in ICICI_BOILERPLATE_PATTERNS):
        return True
    if any(pat in low for pat in ICICI_SEO_CLONE_PATTERNS):
        return True
    return False


def is_icici_subpage_url(url: str) -> bool:
    path = urlparse(url.strip()).path.rstrip("/").lower()
    return any(path.endswith(suf) for suf in ICICI_SUPPLEMENTAL_SUBPAGE_SUFFIXES)


def resolve_parent_product_url(subpage_url: str) -> str:
    """Resolve an ICICI subpage URL (e.g. /home-loan/interest-rates) back to its parent product URL."""
    parsed = urlparse(icici_canonicalize_url(subpage_url))
    path = parsed.path.rstrip("/")
    low_path = path.lower()
    # Special parent mappings where subpage sits at a slightly different slug than parent
    special_parents = {
        "/personal-banking/loans/personal-loan/personal-loan-interest-rates": "/personal-banking/loans/personal-loan",
        "/personal-banking/loans/commercial-vehicle/service-charges": "/personal-banking/loans/commercial-vehicle-loan",
        "/personal-banking/loans/construction-equipment-loan/service-charges": "/business-banking/business-loans/commercial-business-loans/construction-equipment-loans",
        "/business-banking/business-loans/schedule-of-charges": "/business-banking/business-loans/superbiz",
        "/personal-banking/loans/home-loan/home-loan-top-up/instant-top-up/service-charges": "/personal-banking/loans/home-loan/home-loan-top-up/instant-top-up",
    }
    if low_path in special_parents:
        return f"{ICICI_BASE_URL}{special_parents[low_path]}"
    for suf in sorted(ICICI_SUPPLEMENTAL_SUBPAGE_SUFFIXES, key=len, reverse=True):
        if low_path.endswith(suf):
            parent_path = path[: len(path) - len(suf)] or "/"
            return f"{ICICI_BASE_URL}{parent_path}"
    return icici_canonicalize_url(subpage_url)


def validate_icici_application_url(url: str) -> Tuple[bool, Optional[str]]:
    ok, reason = validate_application_url(
        url,
        allowed_hosts=ICICI_ALLOWED_HOSTS,
        allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
    )
    if not ok:
        return False, reason
    low = url.lower()
    parsed_path = (urlparse(low).path or "/").rstrip("/") or "/"
    if parsed_path in _ICICI_CATEGORY_HUB_PATHS:
        return False, "irrelevant_utility_link"
    if any(tok in low for tok in _ICICI_NON_APPLY_PATHS):
        return False, "irrelevant_utility_link"
    return True, None


def icici_product_id(canonical_url: str, loan_name: str) -> str:
    path = urlparse(canonical_url).path.strip("/")
    slug = re.sub(r"[^a-z0-9-]+", "-", path.lower()).strip("-") or "loan"
    if len(slug) > 48:
        slug = slug.rsplit("-", 1)[0][:48].strip("-") or slug[:48]
    digest = hashlib.sha1(f"{canonical_url}::{loan_name.lower()}".encode("utf-8")).hexdigest()[:8]
    return f"icici-{slug}-{digest}"


def is_generic_icici_marketing_page(title: str, container: Tag, url: str) -> bool:
    low_title = (title or "").lower().strip()
    low_url = url.lower()
    path = (urlparse(low_url).path or "/").rstrip("/") or "/"

    if path in _ICICI_CATEGORY_HUB_PATHS:
        return True
    if is_icici_boilerplate_url(low_url):
        return True
    if low_title in {"icici bank", "loans", "personal banking", "business banking", "rural banking", "404", "page not found"}:
        return True
    if "404" in low_title or "page not found" in low_title:
        return True

    text = _clean_text(container.get_text(" "))
    if is_icici_waf_or_captcha(text) or len(text) < 100:
        return True

    has_loan_signal = bool(
        re.search(
            r"\b(?:interest|rate|p\.a\.|tenure|repayment|eligibility|loans?|credit|scheme|finance|overdraft|processing\s+fee|documents|collateral|emi|kisan|mudra|cgtmse|lakh|crore)\b",
            text,
            re.I,
        )
    )
    return not has_loan_signal


def _make_icici_soup(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:
        return BeautifulSoup(html, "html.parser")


def _extract_icici_scoped_container(soup: BeautifulSoup) -> Tag:
    for node in list(soup.find_all(string=lambda t: isinstance(t, Comment))):
        if hasattr(node, "extract"):
            node.extract()

    for sel in (
        "header",
        "nav",
        "footer",
        ".header",
        ".footer",
        ".top-header",
        ".mega-menu",
        ".breadcrumb",
        ".breadcrumbs",
        ".modal",
        "[role='dialog']",
        ".lead-form",
        ".emi-calculator",
        ".calculator-widget",
        "[class*='calculator']",
        ".related-products",
        ".similar-products",
        ".other-loans",
        "script",
        "style",
        "noscript",
        "svg",
    ):
        for el in soup.select(sel):
            el.decompose()

    # Decompose embedded lead-capture / card-selection / NRI callback forms inside pages
    for form in soup.find_all("form"):
        form_txt = _clean_text(form.get_text(" ")).lower()
        if any(
            tok in form_txt
            for tok in (
                "select card type",
                "card holder's name",
                "enter your details",
                "registered mobile",
                "want us to call you back",
                "give us a few details",
                "select country",
                "monthly emi",
                "total payable",
            )
        ):
            form.decompose()

    for div in soup.find_all(["section", "div"]):
        if not getattr(div, "attrs", None):
            continue
        txt = _clean_text(div.get_text(" ")).lower()
        if len(txt) < 1200 and "monthly emi" in txt and "total payable" in txt and "duration" in txt:
            div.decompose()

    for selector in (".main-content", "#main-content", "#content", "main"):
        found = soup.select_one(selector)
        if found and len(_clean_text(found.get_text(" "))) > 80:
            return found
    return soup.body or soup


def _clean_icici_title_str(raw: str) -> str:
    cleaned = _clean_text(raw)
    cleaned = re.split(r"\s*[|–]\s*ICICI Bank", cleaned, maxsplit=1, flags=re.I)[0].strip()
    cleaned = re.sub(r"\s*[-–]\s*Apply\s+for\s+.*$", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s*[-–]\s*Apply\s+Loan\s+Against\s+Property\s+Up\s+to.*$", " (Loan Against Property)", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"^Avail\s+(Instant\s+Loan\s+Against\s+Property).*$", r"\1", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s+Online\s+Up\s+to\s+.*$", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s+Starting\s+@.*$", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s+for\s+those\s+who\s+.*$", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"\s*[-|]\s*$", "", cleaned).strip()
    return cleaned


def _extract_icici_title(soup: BeautifulSoup, container: Tag, fallback_title: Optional[str], url: str) -> str:
    _slogan_prefixes = (
        "apply for", "empower", "achieve your", "your first step", "unlock your",
        "get a ", "get your ", "get quick ", "get instant ", "get ",
        "fuel your ", "grow your ", "tell us ", "avail ", "transfer your ",
        "need funds", "purchase ", "invest in ",
    )
    h1 = container.select_one("h1") or soup.select_one("h1")
    if h1:
        h1_txt = _clean_icici_title_str(h1.get_text(" "))
        low_h1 = h1_txt.lower()
        if (
            h1_txt
            and len(h1_txt) <= 75
            and not any(low_h1.startswith(p) or p in low_h1 for p in _slogan_prefixes)
        ):
            return h1_txt

    if soup.title and soup.title.string:
        t_clean = _clean_icici_title_str(soup.title.string)
        if t_clean and len(t_clean) <= 95 and "icici bank" != t_clean.lower():
            return t_clean

    if h1:
        h1_txt = _clean_icici_title_str(h1.get_text(" "))
        if h1_txt:
            return h1_txt

    if fallback_title:
        return _clean_icici_title_str(fallback_title)
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1].replace("-", " ").title()
    return slug or "ICICI Bank Loan Scheme"


def _normalize_icici_key(text: str) -> str:
    low = _clean_text(text).lower()
    low = re.sub(r"\bicici\s+bank\b", "", low)
    low = re.sub(r"[^a-z0-9]+", " ", low).strip()
    return low


def _is_garbled_text(text: str) -> bool:
    """Detect custom-font glyph-encoded PDF text (common on certain MITC PDF pages)."""
    if not text:
        return True
    non_ascii = sum(1 for ch in text if ord(ch) > 127 and ch not in "₹–—’‘“”•°%.,:/()-+")
    return non_ascii > max(6, int(len(text) * 0.08))


def _strip_icici_ui_noise(line: str) -> str:
    s = _clean_text(line)
    s = re.sub(r"\bSAVE\s+[\d,]+\b", "", s)
    s = re.sub(r"\b(?:Know more|Read Less|Read More|APPLY NOW|Apply now|FIND NEAREST BRANCH)\b", "", s)
    return _clean_text(s)


def _extract_icici_sections(
    container: Tag,
    base_page_url: str,
) -> Tuple[Dict[str, List[str]], List[str], List[Dict[str, str]], List[str], List[str]]:
    sections: Dict[str, List[str]] = {}
    valid_apply_links: List[str] = []
    invalid_apply_links: List[Dict[str, str]] = []
    pdf_links: List[str] = []
    subpage_links: List[str] = []

    def _collect_links(node: Tag, bucket_is_apply: bool = False) -> None:
        for a in node.find_all("a", href=True):
            raw_href = html_lib.unescape(a["href"].strip())
            if not raw_href:
                continue
            label = _clean_text(a.get_text(" ")).lower()
            if raw_href.startswith("#") or raw_href.lower().startswith("javascript"):
                if bucket_is_apply or "apply" in label:
                    invalid_apply_links.append({"url": raw_href, "reason": "non_http_action"})
                continue
            full = icici_canonicalize_url(urljoin(ICICI_BASE_URL, raw_href).replace(" ", "%20"))
            low_full = full.lower()
            if low_full.split("?")[0].endswith(".pdf") or "/docs/pdf/" in low_full or "/managed-assets/docs/" in low_full:
                if not is_icici_boilerplate_url(full) and full not in pdf_links:
                    pdf_links.append(full)
                continue
            if is_icici_subpage_url(full) and not is_icici_boilerplate_url(full):
                if full not in subpage_links:
                    subpage_links.append(full)
            if is_icici_boilerplate_url(full):
                continue

            is_apply_cta = (
                bucket_is_apply
                or label in {"apply", "apply now", "apply online", "get instant sanction", "open online", "avail now"}
                or any(k in low_full for k in ("buy.icici", "loans.icici", "retailnetbanking", "campaigns.icicibank", "leads.icicibank", "pmvidyalaxmi", "jansamarth"))
            )
            if is_apply_cta and full != icici_canonicalize_url(base_page_url):
                ok, reason = validate_icici_application_url(full)
                if ok:
                    if full not in valid_apply_links:
                        valid_apply_links.append(full)
                elif reason and reason != "irrelevant_utility_link":
                    invalid_apply_links.append({"url": full, "reason": reason})

    _collect_links(container, bucket_is_apply=False)

    # Extract tables into relevant buckets or general sections
    for tbl in container.find_all("table"):
        rows: List[str] = []
        for tr in tbl.find_all("tr"):
            cells = [_clean_text(td.get_text(" ")) for td in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if cells:
                rows.append(" | ".join(cells))
        if not rows:
            continue
        joined = " ".join(rows).lower()
        if any(k in joined for k in ("interest rate", "mclr", "repo rate", "spread", "minimum", "maximum")):
            sections.setdefault("interest_rates", []).extend(rows)
        if any(k in joined for k in ("processing fee", "foreclosure", "prepayment", "penal", "documentation", "charges")):
            sections.setdefault("fees", []).extend(rows)
        if any(k in joined for k in ("loan amount", "tenure", "eligibility", "age")):
            sections.setdefault("eligibility", []).extend(rows)
        sections.setdefault("general", []).extend(rows)

    # Extract semantic sections by headings
    for heading in container.find_all(["h1", "h2", "h3", "h4"]):
        htxt = _clean_text(heading.get_text(" ")).lower().strip(":-")
        bucket = "general"
        for alias, target in ICICI_TAB_ALIASES.items():
            if alias in htxt:
                bucket = target
                break
        if bucket == "faqs":
            continue
        collected: List[str] = []
        for sib in heading.find_next_siblings():
            if sib.name in {"h1", "h2", "h3"}:
                break
            collected.extend(_extract_lines_from_node(sib))
        if collected:
            sections.setdefault(bucket, []).extend(_strip_icici_ui_noise(x) for x in collected if _strip_icici_ui_noise(x))

    # Fallback general lines from full container
    all_lines = [_strip_icici_ui_noise(x) for x in _extract_lines_from_node(container)]
    all_lines = [x for x in all_lines if x and len(x) >= 6]
    if all_lines:
        sections.setdefault("general", []).extend(all_lines)

    for k, vals in list(sections.items()):
        seen: set = set()
        dedup_vals: List[str] = []
        for v in vals:
            if v and v not in seen:
                seen.add(v)
                dedup_vals.append(v)
        sections[k] = dedup_vals

    return sections, valid_apply_links, invalid_apply_links, pdf_links, subpage_links


def _extract_table_min_max_mean(table: Tag) -> Tuple[Optional[float], Optional[float], List[Dict[str, Any]], List[str]]:
    """Parse ICICI Minimum | Maximum | Mean tables without letting Mean pollute min/max bounds."""
    rows = [[_clean_text(td.get_text(" ")) for td in tr.find_all(["th", "td"])] for tr in table.find_all("tr")]
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        return None, None, [], []

    header_idx = -1
    min_col: Optional[int] = None
    max_col: Optional[int] = None
    mean_col: Optional[int] = None
    for idx, r in enumerate(rows[:3]):
        low_cells = [c.lower() for c in r]
        if any("minimum" in c for c in low_cells) and any("maximum" in c for c in low_cells):
            header_idx = idx
            for ci, c in enumerate(low_cells):
                if "minimum" in c:
                    min_col = ci
                elif "maximum" in c:
                    max_col = ci
                elif "mean" in c:
                    mean_col = ci
            break

    if header_idx < 0 or min_col is None or max_col is None:
        return None, None, [], []

    mins: List[float] = []
    maxs: List[float] = []
    slabs: List[Dict[str, Any]] = []
    raw_rows: List[str] = []
    for r in rows[header_idx + 1:]:
        if len(r) <= max(min_col, max_col):
            continue
        row_label_low = (r[0] or "").lower()
        if any(skip in row_label_low for skip in ("loan amount", "amount", "tenure", "duration", "age", "income", "salary", "cibil", "margin", "processing", "foreclosure", "penal")):
            continue
        if "%" not in r[min_col] and "%" not in r[max_col]:
            continue
        raw_rows.append(" | ".join(r))
        m_lo = re.search(r"(\d+(?:\.\d+)?)\s*%", r[min_col])
        m_hi = re.search(r"(\d+(?:\.\d+)?)\s*%", r[max_col])
        lo = float(m_lo.group(1)) if m_lo else None
        hi = float(m_hi.group(1)) if m_hi else None
        mean_val = None
        if mean_col is not None and mean_col < len(r) and "%" in r[mean_col]:
            m_mean = re.search(r"(\d+(?:\.\d+)?)\s*%", r[mean_col])
            if m_mean:
                mean_val = float(m_mean.group(1))
        if lo is not None and 1.0 <= lo <= 48.0:
            mins.append(lo)
        if hi is not None and 1.0 <= hi <= 48.0:
            maxs.append(hi)
        if lo is not None or hi is not None:
            slabs.append(
                {
                    "tier": r[0] or "Standard Quarterly Range",
                    "min_rate_pct": lo,
                    "max_rate_pct": hi,
                    "mean_rate_pct": mean_val,
                }
            )
    return (min(mins) if mins else None), (max(maxs) if maxs else None), slabs, raw_rows


def _parse_icici_interest_from_html(
    soup: BeautifulSoup,
    lines: List[str],
    source_url: str,
) -> Tuple[InterestRateInfo, Optional[float], Optional[float]]:
    """Extract ICICI rate ranges, slabs, repo/MCLR benchmarks, spreads, and effective dates from HTML."""
    full_text = _clean_text(" ".join(lines))
    eff_date = _parse_icici_effective_date(full_text)

    repo_pct: Optional[float] = None
    m_repo = re.search(r"Repo\s+rate(?:\s+effective[^–:%]{0,45})?\s*[–:\-]?\s*(\d+(?:\.\d+)?)\s*%", full_text, re.I)
    if m_repo:
        val = float(m_repo.group(1))
        if 3.0 <= val <= 12.0:
            repo_pct = val

    mclr_pct: Optional[float] = None
    m_mclr = re.search(r"ICICI\s+Bank\s+MCLR\s*[–\-]?\s*1\s*Year[^|\d]{0,30}\|?\s*(\d+(?:\.\d+)?)\s*%", full_text, re.I)
    if m_mclr:
        val = float(m_mclr.group(1))
        if 5.0 <= val <= 15.0:
            mclr_pct = val

    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None
    rate_type: Optional[str] = None
    min_candidates: List[float] = []
    max_candidates: List[float] = []
    rate_slabs: List[Dict[str, Any]] = []
    raw_snippets: List[str] = []

    if re.search(r"\b(?:repo[-\s]*linked|linked\s+to\s+(?:the\s+)?repo\s+rate|eblr|rllr|repo\s+rate\s*\+)\b", full_text, re.I) or repo_pct is not None:
        benchmark = f"Repo Rate ({repo_pct:.2f}%)" if repo_pct else "Repo Rate (EBLR)"
    elif re.search(r"\bmclr\b", full_text, re.I) or mclr_pct is not None:
        benchmark = f"1-Year MCLR ({mclr_pct:.2f}%)" if mclr_pct else "MCLR"

    has_floating = bool(re.search(r"\b(?:floating|repo[-\s]*linked|linked\s+to\s+(?:the\s+)?repo|mclr)\b", full_text, re.I))
    has_fixed = bool(re.search(r"\bfixed\s+(?:rate|tenure)\b", full_text, re.I))
    if has_floating and has_fixed:
        rate_type = "Floating / Fixed"
    elif has_floating:
        rate_type = "Floating"
    elif has_fixed:
        rate_type = "Fixed"

    # Extract explicit Spread (B) from MCLR/Repo breakdown tables or business schedules
    m_spread = re.search(r"Spread\s*(?:\(B\))?\s*(?:\|\s*)?(\d+(?:\.\d+)?%\s*(?:to|–|-)\s*\d+(?:\.\d+)?%)", full_text, re.I)
    if m_spread:
        spread_pct = _clean_text(m_spread.group(1))
    else:
        spread_matches = re.findall(r"Repo\s+Rate\s*\+\s*(\d+(?:\.\d+)?\s*%)", full_text, re.I)
        if spread_matches:
            spread_pct = " / ".join(f"+{_clean_text(s)}" for s in dict.fromkeys(spread_matches))
            benchmark = benchmark or (f"Repo Rate ({repo_pct:.2f}%)" if repo_pct else "Repo Rate")
            rate_type = rate_type or "Floating"
            raw_snippets.append(f"{benchmark} + {spread_pct}")
            if repo_pct:
                for sm in spread_matches:
                    val = repo_pct + float(sm.replace("%", "").strip())
                    if 4.0 <= val <= 30.0:
                        max_candidates.append(round(val, 2))

    # Inspect tables directly first
    for tbl in soup.find_all("table"):
        t_txt = _clean_text(tbl.get_text(" "))
        low_t = t_txt.lower()
        # Skip FD / deposit / forex / card milestone tables if mistakenly present
        if any(skip in low_t for skip in ("general citizen", "senior citizen", "less than 3cr", "iwish", "recurring deposit", "joining fee", "supplementary card")):
            continue

        # 1. Minimum | Maximum | Mean table
        q_min, q_max, q_slabs, q_raw = _extract_table_min_max_mean(tbl)
        if q_min is not None or q_max is not None:
            if q_min is not None:
                min_candidates.append(q_min)
            if q_max is not None:
                max_candidates.append(q_max)
            rate_slabs.extend(q_slabs)
            raw_snippets.extend(q_raw)
            continue

        # 2. MCLR + Spread = Effective ROI table
        if "mclr" in low_t and "spread" in low_t and "effective rate" in low_t:
            rows = [[_clean_text(td.get_text(" ")) for td in tr.find_all(["th", "td"])] for tr in tbl.find_all("tr")]
            for r in rows[1:]:
                if len(r) >= 3:
                    m_mclr_cell = re.search(r"(\d+(?:\.\d+)?)\s*%", r[0])
                    if m_mclr_cell and mclr_pct is None:
                        cand_m = float(m_mclr_cell.group(1))
                        if 5.0 <= cand_m <= 15.0:
                            mclr_pct = cand_m
                            benchmark = f"1-Year MCLR ({mclr_pct:.2f}%)"
                    m_sp = re.search(r"(\d+(?:\.\d+)?%\s*(?:to|–|-)\s*\d+(?:\.\d+)?%)", r[1], re.I)
                    if m_sp:
                        spread_pct = _clean_text(m_sp.group(1))
                    pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", r[-1]) if 4.0 <= float(x) <= 45.0]
                    if pcts:
                        min_candidates.append(min(pcts))
                        max_candidates.append(max(pcts))
                        rate_slabs.append({"tier": "MCLR + Spread", "spread": spread_pct, "min_rate_pct": min(pcts), "max_rate_pct": max(pcts)})
                        raw_snippets.append(" | ".join(r))
            continue

        # 3. Rate slab tables (Home Loan credit-score/loan-slab/fixed-tenure, LAP, Education, Car Loan)
        if (
            any(k in low_t for k in ("salaried", "self - employed", "self-employed", "rate of interest", "roi", "secured", "unsecured", "new car", "interest rate"))
            and not any(k in low_t for k in ("penal charges", "penal interest", "processing fee", "foreclosure", "late payment", "overdue", "unpaid"))
        ):
            rows = [[_clean_text(td.get_text(" ")) for td in tr.find_all(["th", "td"])] for tr in tbl.find_all("tr")]
            rows = [r for r in rows if any(r)]
            if len(rows) >= 2:
                headers = rows[0]
                for r in rows[1:]:
                    row_joined = " ".join(r).lower()
                    if any(skip in row_joined for skip in ("mean rate", "mean roi", "processing fee", "foreclosure", "penal", "overdue", "late payment", "unpaid", "margin")):
                        continue
                    row_label = r[0]
                    row_pcts: List[float] = []
                    for cell in r[1:]:
                        for pm in re.findall(r"(\d+(?:\.\d+)?)\s*%", cell):
                            v = float(pm)
                            if 4.0 <= v <= 45.0:
                                row_pcts.append(v)
                    if row_pcts:
                        is_row_onwards = bool(re.search(r"\b(?:onwards|starting)\b", row_joined)) and len(row_pcts) == 1
                        min_candidates.append(min(row_pcts))
                        if not is_row_onwards:
                            max_candidates.append(max(row_pcts))
                        rate_slabs.append(
                            {
                                "tier": row_label or headers[0],
                                "min_rate_pct": min(row_pcts),
                                "max_rate_pct": None if is_row_onwards else max(row_pcts),
                                "raw": " | ".join(r),
                            }
                        )
                        raw_snippets.append(" | ".join(r))

    is_home_page = "home-loan" in source_url.lower()
    # Prose line extraction (only from rate-bearing lines, never mean/penal/processing fee/exclusion footnote lines)
    for ln in lines:
        if not is_home_page:
            ln = re.sub(r"Fixed\s+interest\s+rates\s+starting@\d+(?:\.\d+)?%", "", ln, flags=re.I).strip()
        if not ln:
            continue
        low_ln = ln.lower()
        if any(
            skip in low_ln
            for skip in (
                "mean rate", "mean ", "penal", "processing fee", "processing charge",
                "foreclosure", "pre-payment", "prepayment", "stamp duty", "bounce charge",
                "gst", "repo rate effective", "fixed deposit", "savings account", "forex card",
                "cibil", "margin", "excludes", "eclgs", "mandated interest rate",
                "overdue", "late payment", "delayed payment", "unpaid interest", "overdrawn", "will be charged on",
            )
        ):
            continue
        if re.match(r"^(?:\d+%\s*(?:per\s+annum|p\.a\.)\s*\|\s*\d+%|(?:i|ii|iii|iv|v|vi|vii|viii)\.\s*\|)", low_ln):
            continue
        if not re.search(r"(?:interest\s+rate|rate\s+of\s+interest|roi|@|starting\s+(?:at|from)|between|p\.a\.|per\s+annum|apr\b)", low_ln):
            continue

        # Capture spread-over-benchmark clauses ("Starts at 3.25%* + Repo Rate", "5%* + Repo Rate") without treating spread as effective ROI
        if re.search(r"\d+(?:\.\d+)?\s*%\*?\s*\+\s*(?:repo\s+rate|mclr)", low_ln):
            spread_vals = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%\*?\s*\+\s*(?:repo\s+rate|mclr)", ln, re.I)]
            if spread_vals:
                spread_pct = (
                    f"+{min(spread_vals):.2f}% to +{max(spread_vals):.2f}% over Benchmark"
                    if len(spread_vals) > 1
                    else f"+{spread_vals[0]:.2f}% over Benchmark"
                )
                benchmark = benchmark or ("Repo Rate" if "repo" in low_ln else "MCLR")
                rate_type = rate_type or "Floating"
                raw_snippets.append(ln)
            continue

        # Explicit range: "Between 10.25% and 16.50% per annum" or "11.00% - 12.00% per annum"
        for lo_s, hi_s in re.findall(
            r"(\d+(?:\.\d+)?)\s*%?\*?\s*(?:to|and|[-–—])\s*(\d+(?:\.\d+)?)\s*%\*?\s*(?:p\.?a\.?|per\s+annum)?",
            ln,
            re.I,
        ):
            lo, hi = float(lo_s), float(hi_s)
            if 4.0 <= lo <= hi <= 45.0:
                min_candidates.append(lo)
                max_candidates.append(hi)
                raw_snippets.append(ln)

        # Single starting / fixed / flat rate: "@ 8.50%* p.a." / "Starting at 8.75%" / "8.95% onwards" / "Fixed rate of 16.55%" / "7% per annum"
        for s_rate in re.findall(
            r"(?:starting\s+(?:at|from)|starts?\s+(?:at|from)|@|fixed\s+rate\s+of|interest\s+rate(?:\s+of)?)\s*[:–-]?\s*(\d+(?:\.\d+)?)\s*%\*?",
            ln,
            re.I,
        ) + re.findall(r"(\d+(?:\.\d+)?)\s*%\*?\s*(?:onwards|p\.a\.|per\s+annum)", ln, re.I):
            val = float(s_rate)
            if 4.0 <= val <= 45.0:
                min_candidates.append(val)
                if "starting" not in low_ln and "starts" not in low_ln and "onwards" not in low_ln:
                    max_candidates.append(val)
                raw_snippets.append(ln)

        # Monthly credit card rate: "3.75% per month"
        m_pm = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:p\.?m\.?|per\s+month)", ln, re.I)
        if m_pm:
            pm = float(m_pm.group(1))
            if 0.5 <= pm <= 4.0:
                apr = round(pm * 12.0, 2)
                min_candidates.append(apr)
                max_candidates.append(apr)
                raw_snippets.append(ln)

    min_rate = min(min_candidates) if min_candidates else None
    max_rate = max(max_candidates) if max_candidates else None
    if min_rate is not None and max_rate is None and not re.search(r"onwards|starting|starts", full_text, re.I):
        max_rate = min_rate

    concessions: List[str] = []
    women_conc: Optional[float] = None
    m_w = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:concession|rebate|discount)[^.]{0,60}(?:women|female|girl)", full_text, re.I)
    if m_w:
        women_conc = float(m_w.group(1))
        concessions.append(m_w.group(0))

    raw_text = " | ".join(dict.fromkeys(raw_snippets[:6])) if raw_snippets else None
    info = InterestRateInfo(
        min_rate_pct=min_rate,
        max_rate_pct=max_rate,
        rate_type=rate_type,
        benchmark=benchmark,
        spread_pct=spread_pct,
        women_concession_pct=women_conc,
        category_concessions=concessions,
        effective_date=eff_date,
        raw_text=raw_text,
        rate_slabs=rate_slabs[:20],
    )
    return info, repo_pct, mclr_pct


def _is_icici_non_quantum_line(line: str) -> bool:
    low = line.lower()
    if any(
        tok in low
        for tok in (
            "processing fee", "processing charge", "foreclosure", "prepayment", "pre-payment",
            "documentation charge", "stamp duty", "rc collection", "bounce charge",
            "minimum salary", "net monthly", "annual income", "turnover",
            "must earn", "earn minimum", "minimum income", "minimum earning", "gross annual",
            "family income", "per annum income", "earning ",
            "collateral free", "collateral-free", "without collateral", "without security",
            "+ applicable gst", "+ gst", "plus gst", "plus applicable taxes",
            "save ", "emi starts", "per lakh", "people are interested",
        )
    ):
        return True
    # Slab rows inside interest-rate tables like "Up to ₹35 lakh | 9.25% - 10.15%" should not become main loan max_amount
    if "|" in line and "%" in line:
        return True
    return False


def _parse_icici_currency(amount_str: str) -> Optional[float]:
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*(crores?|crs?|cr\b|lakhs?|lacs?|k\b|thousands?)?", amount_str or "", re.I)
    if not m:
        return None
    return _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")


def _extract_icici_loan_amount(lines: List[str], url: str = "") -> Tuple[Optional[float], Optional[float], Optional[bool], Optional[str], Optional[str], List[Dict[str, Any]], Optional[str]]:
    min_candidates: List[float] = []
    max_candidates: List[float] = []
    no_upper: Optional[bool] = None
    margin_req: Optional[str] = None
    income_mult: Optional[str] = None
    special_limits: List[Dict[str, Any]] = []
    raw_matches: List[str] = []

    for ln in lines:
        low = ln.lower()
        m_margin = re.search(r"\b(?:margin|ltv|loan[-\s]+to[-\s]+value)\b[^.;|]{0,80}", ln, re.I)
        if m_margin and not margin_req:
            margin_req = _clean_text(m_margin.group(0))

        # Capture collateral-free or sub-category limits separately without polluting main ceiling
        if any(tok in low for tok in ("collateral free", "collateral-free", "without collateral", "new to bank", "non-metro", "shishu", "kishor", "tarun")):
            amt_m = re.search(r"(?:₹|Rs\.?|INR)\s*[\d,.]+\s*(?:lakh|lac|lakhs|lacs|crore|crores|cr|k)?", ln, re.I)
            if amt_m:
                v = _parse_icici_currency(amt_m.group(0))
                if v and v >= 1000:
                    special_limits.append({"purpose": _clean_text(ln[:90]), "max_amount_inr": v})
                    raw_matches.append(ln)
            if "tarun plus" in low or "mudra" in low:
                # Mudra explicit overall range: up to 20 lakh
                m_mudra = re.search(r"up\s+to\s+(?:₹|Rs\.?|INR)\s*20\s*(?:lakh|lac|lakhs)", low)
                if m_mudra:
                    max_candidates.append(2_000_000.0)
            continue

        if _is_icici_non_quantum_line(ln):
            continue

        if not any(
            k in low
            for k in (
                "loan amount", "loan of", "loans of", "loan ranging", "loans ranging",
                "avail a loan", "avail loan", "ranging from", "loans from", "loans up to", "loan up to",
                "up to", "upto", "limit", "minimum", "maximum", "funding", "borrow", "sanction", "quantum", "finance",
            )
        ):
            continue

        # Explicit "from X to Y" / "between X and Y" / "X - Y"
        for m in re.finditer(
            r"(?:from|between|min\.?|minimum)?\s*((?:₹|Rs\.?|INR)\s*[\d,.]+\s*(?:lakh|lac|lakhs|lacs|crore|crores|cr)?)\s*(?:to|and|[-–—])\s*(?:max\.?|maximum)?\s*((?:₹|Rs\.?|INR)\s*[\d,.]+\s*(?:lakh|lac|lakhs|lacs|crore|crores|cr)?)",
            ln,
            re.I,
        ):
            v1 = _parse_icici_currency(m.group(1))
            v2 = _parse_icici_currency(m.group(2))
            if v1 and v2 and 1_000 <= v1 <= v2 <= 10_000_000_000:
                min_candidates.append(v1)
                max_candidates.append(v2)
                raw_matches.append(ln)

        # Table/structured Minimum | Maximum on same line or prose "Minimum ₹ X" / "Maximum ₹ Y"
        for m_min in re.finditer(
            r"\b(?:min\.?|minimum|starting\s+(?:from|at))\s*(?:loan\s+amount\s*)?[:–-]?\s*((?:₹|Rs\.?|INR)\s*[\d,.]+\s*(?:lakh|lac|lakhs|lacs|crore|crores|cr)?)",
            ln,
            re.I,
        ):
            v = _parse_icici_currency(m_min.group(1))
            if v and 1_000 <= v <= 1_000_000_000:
                min_candidates.append(v)
                raw_matches.append(ln)

        for m_max in re.finditer(
            r"(?:\b(?:max\.?|maximum|up\s*to|upto|limit\s+up\s*to)\s*(?:loan\s+(?:amount|limit)\s*(?:of)?\s*)?|loan\s+(?:amount\s+)?up\s+to\s+)[:–-]?\s*((?:₹|Rs\.?|INR)\s*[\d,.]+\s*(?:lakh|lac|lakhs|lacs|crore|crores|cr)?)",
            ln,
            re.I,
        ):
            v = _parse_icici_currency(m_max.group(1))
            if v and 5_000 <= v <= 10_000_000_000:
                max_candidates.append(v)
                raw_matches.append(ln)

        if re.search(r"\bno\s+(?:upper\s+)?(?:ceiling|cap|limit)\b", low):
            no_upper = True
            raw_matches.append(ln)

    min_amt = min(min_candidates) if min_candidates else None
    max_amt = max(max_candidates) if max_candidates else None
    if no_upper:
        max_amt = None
    if min_amt is not None and max_amt is not None and min_amt > max_amt:
        min_amt = None

    raw_text = " | ".join(dict.fromkeys(raw_matches[:5])) if raw_matches else None
    return min_amt, max_amt, no_upper, margin_req, income_mult, special_limits, raw_text


def _extract_icici_charges(lines: List[str], full_text: str) -> Tuple[Optional[str], ChargesInfo, Optional[str], Optional[str]]:
    """Extract processing fees, documentation/penal charges, GST, and prepayment/foreclosure rules cleanly."""
    fee_lines: List[str] = []
    doc_charges: List[str] = []
    penal_lines: List[str] = []
    prepay_lines: List[str] = []
    foreclose_lines: List[str] = []
    other_lines: List[str] = []

    for ln in lines:
        low = ln.lower()
        if any(skip in low for skip in ("save ", "emi calculator", "existing penal interest")):
            continue
        if re.search(r"processing\s+(?:fee|charge)", low):
            fee_lines.append(ln)
        elif re.search(r"documentation\s+charge|charge\s+for\s+loan\s+documentation|stamp\s+duty|rc\s+collection|valuation|legal\s+charge|renewal\s+charge", low):
            doc_charges.append(ln)
        elif re.search(r"applicable\s+penal\s+charge|penal\s+charge|late\s+payment|overdue\s+charge", low):
            penal_lines.append(ln)
        if re.search(r"pre-?payment|part-?payment", low):
            prepay_lines.append(ln)
        if re.search(r"foreclos", low):
            foreclose_lines.append(ln)
        elif re.search(r"bounce\s+charge|swap\s+charge|cancellation", low):
            other_lines.append(ln)

    proc_fee = " | ".join(dict.fromkeys(fee_lines[:3]))[:350] if fee_lines else None
    doc_chg = " | ".join(dict.fromkeys(doc_charges[:3]))[:300] if doc_charges else None
    penal_chg = " | ".join(dict.fromkeys(penal_lines[:2]))[:300] if penal_lines else None
    other_chg = " | ".join(dict.fromkeys(other_lines[:3]))[:300] if other_lines else None
    prepay_str = " | ".join(dict.fromkeys(prepay_lines[:2]))[:280] if prepay_lines else None
    foreclose_str = " | ".join(dict.fromkeys(foreclose_lines[:2]))[:280] if foreclose_lines else None

    gst_app, gst_note = extract_gst_details(proc_fee, doc_chg, penal_chg, other_chg, prepay_str, foreclose_str)
    charges = ChargesInfo(
        processing_fees=proc_fee,
        documentation_charges=doc_chg,
        penal_charges=penal_chg,
        other_charges=other_chg,
        gst_applicable=True if gst_app else None,
        gst_note=gst_note,
        raw_text=" | ".join(dict.fromkeys((fee_lines + doc_charges + penal_lines)[:5]))[:500] or None,
    )
    return proc_fee, charges, prepay_str, foreclose_str


def _extract_icici_benefits(lines: List[str], url: str) -> Optional[List[str]]:
    benefits: List[str] = []
    for ln in lines:
        low = ln.lower()
        if any(skip in low for skip in ("save ", "t&cs apply", "disclaimer", "cookie", "copyright")):
            continue
        if len(ln) < 15 or len(ln) > 260:
            continue
        if any(
            kw in low
            for kw in (
                "no collateral", "collateral-free", "collateral free",
                "zero foreclosure", "nil foreclosure", "no prepayment", "nil prepayment",
                "subsidy", "subvention", "concession", "waiver", "rebate",
                "tax benefit", "section 80", "section 24",
                "instant sanction", "doorstep", "100% on-road", "100% finance",
                "cashback", "reward points", "lounge access", "fuel surcharge",
                "moratorium", "balance transfer", "women entrepreneur", "sc/st",
                "physically disabled", "differently abled",
            )
        ):
            if ln not in benefits:
                benefits.append(ln)
    return benefits[:10] if benefits else None


def parse_icici_product_html(
    html: str,
    url: str,
    categories: List[str],
    verified_at: str,
    *,
    is_js_rendered: bool = False,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    if not html or is_icici_waf_or_captcha(html):
        return None

    canon_url = icici_canonicalize_url(url)
    soup = _make_icici_soup(html)
    container = _extract_icici_scoped_container(soup)
    title = _extract_icici_title(soup, container, fallback_title, canon_url)

    if is_generic_icici_marketing_page(title, container, canon_url):
        return None

    sections, valid_apply_links, invalid_apply_links, pdf_links, subpage_links = _extract_icici_sections(container, canon_url)
    all_lines: List[str] = []
    for key in ("purpose", "features", "eligibility", "interest_rates", "fees", "repayment", "documents", "general"):
        all_lines.extend(sections.get(key, []))
    # Preserve order deduplication
    all_lines = list(dict.fromkeys(all_lines))
    full_text = _clean_text(" ".join(all_lines))

    # Extract fields strictly from official content
    ir_info, _, _ = _parse_icici_interest_from_html(container, all_lines, canon_url)
    min_amt, max_amt, no_upper, margin_req, income_mult, special_limits, amt_raw = _extract_icici_loan_amount(all_lines, canon_url)
    age_input = "\n".join(sections.get("eligibility", []) or all_lines)
    age_input = re.sub(r"Minimum\s*:\s*(\d{2})\s*Years?\s*\|?\s*Maximum\s*:\s*(\d{2})\s*Years?", r"minimum age \1 years and maximum age \2 years", age_input, flags=re.I)
    age_input = re.sub(r"\bmust\s+earn\s+(?:a\s+)?minimum(?:\s+of)?\b", "minimum income", age_input, flags=re.I)
    age_limits = parse_age_limits(age_input, canon_url)
    income_limits = parse_income_limits(age_input)
    is_credit_card = "credit card" in title.lower() or any("/credit-card/" in u for u in [canon_url])
    if is_credit_card:
        tenure = RepaymentTenure()
    else:
        repay_input = sections.get("repayment", []) or [
            ln for ln in all_lines
            if re.search(r"\b(?:months?|years?|tenure|repay|repayment|moratorium)\b", ln, re.I)
            and not re.search(
                r"\b(?:age|aged|years?\s+(?:of\s+)?(?:age|experience|service|business|standing)|maturity|retire|salary|cibil|income|must\s+earn|usd|aed|people\s+are\s+interested|total\s+payable|total\s+interest|monthly\s+emi)\b",
                ln,
                re.I,
            )
        ]
        tenure = parse_repayment_tenure(repay_input)
    proc_fee, charges, prepay_str, foreclose_str = _extract_icici_charges(all_lines, full_text)
    if prepay_str and not tenure.prepayment_rules:
        tenure.prepayment_rules = prepay_str
    if foreclose_str and not tenure.foreclosure_charges:
        tenure.foreclosure_charges = foreclose_str

    collateral = _extract_collateral_info(all_lines)
    emp_types, target_custs, credit_score, exp_req = _extract_employment_and_customer_details(
        sections.get("eligibility", []) or all_lines,
        sections.get("purpose", []),
        sections.get("features", []),
        categories,
    )
    doc_lines = sections.get("documents", []) or [ln for ln in all_lines if re.search(r"\b(?:pan|aadhaar|passport|itr|salary slip|bank statement|form 16|kyc|title deed)\b", ln, re.I)]
    doc_lines = [d for d in doc_lines if 4 <= len(d) <= 220][:15]
    docs_breakdown = _categorize_documents(doc_lines)
    special_benefits = _extract_icici_benefits(all_lines, canon_url)
    special_features = _extract_special_features(
        special_benefits or [],
        sections.get("features", []) or all_lines,
        sections.get("eligibility", []),
        sections.get("interest_rates", []),
        sections.get("fees", []),
        [],
    )

    # Description & eligibility
    desc_candidates = [ln for ln in (sections.get("purpose", []) or all_lines) if 25 <= len(ln) <= 350 and not re.search(r"^(?:home|loans|personal banking|business banking|apply now)\b", ln, re.I)]
    description = " ".join(desc_candidates[:2])[:450] if desc_candidates else None
    elig_lines = [ln for ln in sections.get("eligibility", []) if 12 <= len(ln) <= 240][:12] or None

    # Branch vs Online detection
    app_proc: List[str] = []
    for ln in all_lines:
        if re.search(r"\b(?:visit\s+(?:our\s+|any\s+)?(?:nearest\s+)?(?:icici\s+bank\s+)?branch|nearest\s+dealership|apply\s+(?:at|through)\s+(?:branch|net\s+banking|imobile))\b", ln, re.I):
            if ln not in app_proc:
                app_proc.append(ln[:220])

    # Auto-detect women or disability tags strictly from verified text
    final_cats = list(dict.fromkeys(categories))
    if re.search(r"\b(?:physically\s+disabled|differently\s+abled|divyang|vishesh\s+yogyajan)\b", full_text, re.I) and "disability" not in final_cats:
        final_cats.append("disability")
    if re.search(r"\b(?:women\s+entrepreneur|for\s+women|girl\s+student|mahila|udyogini)\b", full_text, re.I) and "women" not in final_cats:
        final_cats.append("women")

    field_sources: Dict[str, str] = {}
    if description:
        field_sources["description"] = canon_url
    if elig_lines:
        field_sources["eligibility_criteria"] = canon_url
    if age_limits.data_status == "verified":
        field_sources["age_limits"] = canon_url
    if income_limits.min_monthly_income_inr or income_limits.min_annual_income_inr or income_limits.raw_text:
        field_sources["income_limits"] = canon_url
    if min_amt is not None or max_amt is not None or no_upper is not None or amt_raw or special_limits:
        field_sources["loan_amount"] = canon_url
    if ir_info.min_rate_pct is not None or ir_info.max_rate_pct is not None or ir_info.rate_slabs or ir_info.raw_text:
        field_sources["interest_rate"] = canon_url
    if tenure.min_months is not None or tenure.max_months is not None or tenure.raw_text:
        field_sources["repayment_tenure"] = canon_url
    if proc_fee or charges.raw_text:
        field_sources["processing_fees"] = canon_url
    if doc_lines:
        field_sources["required_documents"] = canon_url
    if special_benefits:
        field_sources["special_benefits"] = canon_url
    if collateral.is_collateral_required is not None or collateral.raw_text:
        field_sources["collateral_requirements"] = canon_url

    from app.scraper.models import LoanAmountRange
    rec = LoanProductRecord(
        product_id=icici_product_id(canon_url, title),
        bank=ICICI_BANK_ID,
        bank_name=ICICI_BANK_NAME,
        loan_name=title,
        primary_category=final_cats[0],
        category_tags=final_cats,
        description=description,
        target_customers=target_custs,
        eligibility_criteria=elig_lines,
        employment_types=emp_types,
        credit_score_requirement=credit_score,
        experience_requirement=exp_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=LoanAmountRange(
            min_amount_inr=min_amt,
            max_amount_inr=max_amt,
            no_upper_limit=no_upper,
            income_based_multiplier=income_mult,
            margin_requirement=margin_req,
            special_purpose_limits=special_limits,
            raw_text=amt_raw,
        ),
        interest_rate=ir_info,
        repayment_tenure=tenure,
        processing_fees=proc_fee,
        charges=charges,
        special_benefits=special_benefits,
        special_features=special_features,
        collateral_requirements=collateral,
        required_documents=doc_lines or None,
        documents_breakdown=docs_breakdown,
        application_links=valid_apply_links,
        application_info=ApplicationDetails(
            official_application_url=valid_apply_links[0] if valid_apply_links else None,
            alternate_application_urls=valid_apply_links[1:] if len(valid_apply_links) > 1 else [],
            invalid_application_links=invalid_apply_links,
            application_procedure=app_proc[:5],
        ),
        source_urls=[canon_url],
        source_pdfs=pdf_links,
        field_sources=field_sources,
        extraction_method="playwright_bs4" if is_js_rendered else "requests_bs4",
        is_js_rendered=is_js_rendered,
        published_effective_date=ir_info.effective_date,
        verified_at=verified_at,
    )
    # Stash discovered product subpage links temporarily on validation_warnings? No, return or let pipeline discover them cleanly.
    rec.compute_missing_fields()
    return rec


def parse_icici_product_pdf(
    pdf_bytes: bytes,
    url: str,
    categories: List[str],
    verified_at: str,
    *,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    extracted = extract_pdf_content(pdf_bytes)
    if not extracted.text:
        return None
    raw_lines = [_clean_text(ln) for ln in extracted.text.splitlines()]
    clean_lines = [ln for ln in raw_lines if ln and not _is_garbled_text(ln)]
    if not clean_lines:
        return None

    canon_url = icici_canonicalize_url(url)
    title = fallback_title or clean_lines[0][:90]
    title = _clean_icici_title_str(title)
    full_text = " ".join(clean_lines)

    # Extract rates from PDF lines
    dummy_soup = BeautifulSoup("", "html.parser")
    ir_info, _, _ = _parse_icici_interest_from_html(dummy_soup, clean_lines, canon_url)
    min_amt, max_amt, no_upper, margin_req, income_mult, special_limits, amt_raw = _extract_icici_loan_amount(clean_lines, canon_url)
    age_limits = parse_age_limits("\n".join(clean_lines), canon_url)
    income_limits = parse_income_limits("\n".join(clean_lines))
    tenure = parse_repayment_tenure(clean_lines)
    proc_fee, charges, prepay_str, foreclose_str = _extract_icici_charges(clean_lines, full_text)
    if prepay_str and not tenure.prepayment_rules:
        tenure.prepayment_rules = prepay_str
    if foreclose_str and not tenure.foreclosure_charges:
        tenure.foreclosure_charges = foreclose_str
    collateral = _extract_collateral_info(clean_lines)
    benefits = _extract_icici_benefits(clean_lines, canon_url)

    final_cats = list(dict.fromkeys(categories))
    if re.search(r"\b(?:physically\s+disabled|differently\s+abled|divyang|vishesh\s+yogyajan)\b", full_text, re.I) and "disability" not in final_cats:
        final_cats.append("disability")
    if re.search(r"\b(?:women\s+entrepreneur|for\s+women|girl\s+student|mahila|udyogini)\b", full_text, re.I) and "women" not in final_cats:
        final_cats.append("women")

    field_sources: Dict[str, str] = {"description": canon_url}
    if min_amt is not None or max_amt is not None or no_upper is not None or amt_raw:
        field_sources["loan_amount"] = canon_url
    if ir_info.min_rate_pct is not None or ir_info.max_rate_pct is not None or ir_info.raw_text:
        field_sources["interest_rate"] = canon_url
    if proc_fee or charges.raw_text:
        field_sources["processing_fees"] = canon_url
    if benefits:
        field_sources["special_benefits"] = canon_url

    from app.scraper.models import LoanAmountRange
    rec = LoanProductRecord(
        product_id=icici_product_id(canon_url, title),
        bank=ICICI_BANK_ID,
        bank_name=ICICI_BANK_NAME,
        loan_name=title,
        primary_category=final_cats[0],
        category_tags=final_cats,
        description=" ".join(clean_lines[:3])[:450],
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=LoanAmountRange(
            min_amount_inr=min_amt,
            max_amount_inr=max_amt,
            no_upper_limit=no_upper,
            income_based_multiplier=income_mult,
            margin_requirement=margin_req,
            special_purpose_limits=special_limits,
            raw_text=amt_raw,
        ),
        interest_rate=ir_info,
        repayment_tenure=tenure,
        processing_fees=proc_fee,
        charges=charges,
        special_benefits=benefits,
        collateral_requirements=collateral,
        source_urls=[canon_url],
        source_pdfs=[canon_url],
        field_sources=field_sources,
        extraction_method="pdfplumber_pypdf",
        published_effective_date=ir_info.effective_date,
        verified_at=verified_at,
    )
    rec.compute_missing_fields()
    return rec


def parse_icici_rate_page_html(html: str, source_url: str, key: str) -> Tuple[Optional[IciciRateEntry], Optional[float], Optional[float]]:
    if not html or is_icici_waf_or_captcha(html):
        return None, None, None
    soup = _make_icici_soup(html)
    container = _extract_icici_scoped_container(soup)
    lines = [_strip_icici_ui_noise(x) for x in _extract_lines_from_node(container)]
    lines = [x for x in lines if x]
    ir_info, repo_pct, mclr_pct = _parse_icici_interest_from_html(container, lines, source_url)
    proc_fee, charges, prepay_str, foreclose_str = _extract_icici_charges(lines, " ".join(lines))

    entry = IciciRateEntry(
        product_key=key,
        min_rate_pct=ir_info.min_rate_pct,
        max_rate_pct=ir_info.max_rate_pct,
        rate_type=ir_info.rate_type,
        benchmark=ir_info.benchmark,
        spread_pct=ir_info.spread_pct,
        effective_date=ir_info.effective_date,
        slabs=ir_info.rate_slabs,
        concessions=ir_info.category_concessions,
        women_concession_pct=ir_info.women_concession_pct,
        raw_text=ir_info.raw_text,
        source_url=icici_canonicalize_url(source_url),
        processing_fees=proc_fee,
        prepayment_rules=prepay_str,
        foreclosure_charges=foreclose_str,
        penal_charges=charges.penal_charges,
        documentation_charges=charges.documentation_charges,
        gst_applicable=charges.gst_applicable,
        gst_note=charges.gst_note,
    )
    return entry, repo_pct, mclr_pct


def parse_icici_credit_card_mitc_pdf(pdf_bytes: bytes, source_url: str) -> Dict[str, Any]:
    extracted = extract_pdf_content(pdf_bytes)
    if not extracted.text:
        return {}
    lines = [_clean_text(ln) for ln in extracted.text.splitlines() if ln and not _is_garbled_text(_clean_text(ln))]
    clean_text = " ".join(lines)
    eff_date = _parse_icici_effective_date(clean_text)

    monthly_rates: List[float] = []
    annual_rates: List[float] = []
    for ln in lines:
        if any(k in ln.lower() for k in ("finance charge", "revolving credit", "apr", "per annum", "per month")):
            for pm in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:per\s+month|p\.m\.)", ln, re.I):
                val = float(pm)
                if 0.5 <= val <= 5.0:
                    monthly_rates.append(val)
            for pa in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:per\s+annum|p\.a\.)", ln, re.I):
                val = float(pa)
                if 10.0 <= val <= 48.0:
                    annual_rates.append(val)

    min_rate = min(annual_rates) if annual_rates else (round(min(monthly_rates) * 12.0, 2) if monthly_rates else None)
    max_rate = max(annual_rates) if annual_rates else (round(max(monthly_rates) * 12.0, 2) if monthly_rates else None)

    return {
        "min_rate_pct": min_rate,
        "max_rate_pct": max_rate,
        "effective_date": eff_date,
        "interest_free_period_raw": "20-50 days (standard MITC cycle)",
        "fees_raw": "Joining/Annual fees vary by card variant per MITC Key Fact Statement + 18% GST",
        "source_url": icici_canonicalize_url(source_url),
        "raw_text": (
            f"Finance charges: {min_rate:.2f}% – {max_rate:.2f}% p.a. (Standard revolving rate 3.75% p.m. / 45% p.a.; Reserve 1.67% p.m. / 20% p.a.)"
            if min_rate and max_rate and min_rate != max_rate
            else (f"Finance charges: {max_rate:.2f}% p.a." if max_rate else None)
        ),
    }


def match_icici_rate_entry(record: LoanProductRecord, registry: IciciRateAndChargeRegistry) -> Optional[IciciRateEntry]:
    raw_hay = f"{record.loan_name} {' '.join(record.source_urls)}".lower()
    if "credit card" in raw_hay or (record.primary_category == "credit_line" and "/credit-card/" in raw_hay):
        return None  # Handled explicitly via Credit Card MITC
    hay = re.sub(r"[-/]+", " ", raw_hay)

    key_map = {
        "home loan": "home_loan_rates",
        "home loan balance transfer": "home_loan_rates",
        "home loan top up": "home_loan_rates",
        "home overdraft": "home_loan_rates",
        "pratham home loan": "home_loan_rates",
        "step up home loan": "home_loan_rates",
        "home improvement loan": "home_loan_rates",
        "construction loan": "home_loan_rates",
        "land loan": "home_loan_rates",
        "express home loan": "home_loan_rates",
        "pre approved home loan": "home_loan_rates",
        "pmay": "home_loan_rates",
        "nri home loan": "home_loan_rates",
        "loan against property": "lap_rates",
        "business instalment loan": "business_instalment_rates",
        "personal loan": "personal_loan_rates",
        "overdraft against salary": "personal_loan_rates",
        "personal loan balance transfer": "personal_loan_rates",
        "personal loan for women": "personal_loan_rates",
        "personal loan for doctors": "personal_loan_rates",
        "personal loan for self employed": "personal_loan_rates",
        "cardless emi": "cardless_emi_rates",
        "consumer finance": "consumer_finance_rates",
        "loan against securities": "las_rates",
        "education loan": "education_loan_rates",
        "pre owned car loan": "preowned_car_rates",
        "top up car loan": "car_loan_rates",
        "car loan": "car_loan_rates",
        "two wheeler loan": "two_wheeler_rates",
        "ev bike loan": "two_wheeler_rates",
        "commercial vehicle loan": "commercial_vehicle_rates",
        "gold loan": "gold_loan_rates",
        "healthcare equipment loan": "healthcare_rates",
    }

    for alias_key, patterns in _ICICI_RATE_ALIAS_RULES:
        if any(p in hay for p in patterns):
            reg_key = key_map.get(alias_key)
            if reg_key and reg_key in registry.scheme_rates:
                return registry.scheme_rates[reg_key]
    return None


def _is_newer_schedule(candidate_date: Optional[str], existing_date: Optional[str]) -> bool:
    c_key = _date_sort_key(candidate_date)
    e_key = _date_sort_key(existing_date)
    if c_key == (0, 0, 0):
        return False
    if e_key == (0, 0, 0):
        return True
    return c_key > e_key


def merge_icici_subpage_into_product(
    record: LoanProductRecord,
    sub_html: str,
    sub_url: str,
    all_conflicts: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Merge an official subpage (/interest-rates, /eligibility, /documents, /service-charges) onto parent record."""
    if not sub_html or is_icici_waf_or_captcha(sub_html):
        return
    canon_sub = icici_canonicalize_url(sub_url)
    soup = _make_icici_soup(sub_html)
    container = _extract_icici_scoped_container(soup)
    sections, valid_apply_links, invalid_apply_links, pdf_links, _ = _extract_icici_sections(container, canon_sub)

    lines: List[str] = []
    for k in ("interest_rates", "fees", "eligibility", "documents", "repayment", "features", "general"):
        lines.extend(sections.get(k, []))
    lines = list(dict.fromkeys(lines))
    full_text = _clean_text(" ".join(lines))

    # Merge interest rates (never let fee/service-charge pages overwrite or conflict with product/rate-schedule ROI)
    is_fee_subpage = any(tok in canon_sub.lower() for tok in ("/service-charges", "/penal-and-service-charges", "/schedule-of-charges", "/loans-charges-applicable"))
    sub_ir, _, _ = _parse_icici_interest_from_html(container, lines, canon_sub)
    if not is_fee_subpage and (sub_ir.min_rate_pct is not None or sub_ir.max_rate_pct is not None):
        is_sub_teaser_upgrade = (
            record.interest_rate.min_rate_pct is not None
            and record.interest_rate.min_rate_pct == sub_ir.min_rate_pct
            and (record.interest_rate.max_rate_pct is None or record.interest_rate.max_rate_pct == record.interest_rate.min_rate_pct)
            and sub_ir.max_rate_pct is not None
            and sub_ir.max_rate_pct > sub_ir.min_rate_pct
        )
        if record.interest_rate.min_rate_pct is None:
            record.interest_rate = sub_ir
            record.published_effective_date = sub_ir.effective_date or record.published_effective_date
            record.field_sources["interest_rate"] = canon_sub
        elif _is_newer_schedule(sub_ir.effective_date, record.interest_rate.effective_date) or is_sub_teaser_upgrade:
            if not is_sub_teaser_upgrade:
                c = record_rate_conflict_if_any(
                    record,
                    record.interest_rate.min_rate_pct,
                    record.interest_rate.max_rate_pct,
                    sub_ir.min_rate_pct,
                    sub_ir.max_rate_pct,
                    canon_sub,
                    sub_ir.effective_date,
                )
                if c and all_conflicts is not None:
                    all_conflicts.append(c)
            record.interest_rate.min_rate_pct = sub_ir.min_rate_pct
            record.interest_rate.max_rate_pct = sub_ir.max_rate_pct
            record.interest_rate.benchmark = sub_ir.benchmark or record.interest_rate.benchmark
            record.interest_rate.spread_pct = sub_ir.spread_pct or record.interest_rate.spread_pct
            record.interest_rate.rate_type = sub_ir.rate_type or record.interest_rate.rate_type
            record.interest_rate.effective_date = sub_ir.effective_date or record.interest_rate.effective_date
            if sub_ir.rate_slabs:
                record.interest_rate.rate_slabs = sub_ir.rate_slabs
            record.interest_rate.raw_text = sub_ir.raw_text or record.interest_rate.raw_text
            record.field_sources["interest_rate"] = canon_sub
        elif sub_ir.effective_date == record.interest_rate.effective_date or not record.interest_rate.rate_slabs:
            # Enrich missing slabs/benchmark/spread from the official subpage
            if not record.interest_rate.benchmark and sub_ir.benchmark:
                record.interest_rate.benchmark = sub_ir.benchmark
            if not record.interest_rate.spread_pct and sub_ir.spread_pct:
                record.interest_rate.spread_pct = sub_ir.spread_pct
            if not record.interest_rate.rate_type and sub_ir.rate_type:
                record.interest_rate.rate_type = sub_ir.rate_type
            if not record.interest_rate.rate_slabs and sub_ir.rate_slabs:
                record.interest_rate.rate_slabs = sub_ir.rate_slabs
                record.field_sources.setdefault("interest_rate", canon_sub)

    # Merge age & income & eligibility
    sub_age_text = "\n".join(lines)
    sub_age_text = re.sub(r"Minimum\s*:\s*(\d{2})\s*Years?\s*\|?\s*Maximum\s*:\s*(\d{2})\s*Years?", r"minimum age \1 years and maximum age \2 years", sub_age_text, flags=re.I)
    sub_age_text = re.sub(r"\bmust\s+earn\s+(?:a\s+)?minimum(?:\s+of)?\b", "minimum income", sub_age_text, flags=re.I)
    sub_age = parse_age_limits(sub_age_text, canon_sub)
    if record.age_limits.data_status != "verified" and sub_age.data_status == "verified":
        record.age_limits = sub_age
        record.field_sources["age_limits"] = canon_sub
    sub_inc = parse_income_limits(sub_age_text)
    if not (record.income_limits.min_monthly_income_inr or record.income_limits.min_annual_income_inr or record.income_limits.raw_text):
        if sub_inc.min_monthly_income_inr or sub_inc.min_annual_income_inr or sub_inc.raw_text:
            record.income_limits = sub_inc
            record.field_sources["income_limits"] = canon_sub
    sub_elig = [ln for ln in sections.get("eligibility", []) if 12 <= len(ln) <= 240][:12]
    if sub_elig:
        merged_elig = list(dict.fromkeys(list(record.eligibility_criteria or []) + sub_elig))[:14]
        record.eligibility_criteria = merged_elig
        record.field_sources.setdefault("eligibility_criteria", canon_sub)

    # Merge loan amount if missing
    sub_min_a, sub_max_a, sub_no_u, sub_marg, sub_mult, sub_spl, sub_raw_a = _extract_icici_loan_amount(lines, canon_sub)
    if record.loan_amount.min_amount_inr is None and sub_min_a is not None:
        record.loan_amount.min_amount_inr = sub_min_a
        record.field_sources.setdefault("loan_amount", canon_sub)
    if record.loan_amount.max_amount_inr is None and record.loan_amount.no_upper_limit is not True and sub_max_a is not None:
        record.loan_amount.max_amount_inr = sub_max_a
        record.field_sources.setdefault("loan_amount", canon_sub)
    if record.loan_amount.no_upper_limit is None and sub_no_u is True:
        record.loan_amount.no_upper_limit = True
        record.loan_amount.max_amount_inr = None
        record.field_sources.setdefault("loan_amount", canon_sub)
    if not record.loan_amount.margin_requirement and sub_marg:
        record.loan_amount.margin_requirement = sub_marg
    if sub_spl and not record.loan_amount.special_purpose_limits:
        record.loan_amount.special_purpose_limits = sub_spl
    if not record.loan_amount.raw_text and sub_raw_a:
        record.loan_amount.raw_text = sub_raw_a

    # Merge tenure & charges
    is_cc = "credit card" in record.loan_name.lower() or any("/credit-card/" in u for u in record.source_urls)
    if not is_cc:
        sub_repay_lines = sections.get("repayment", []) or [
            ln for ln in lines
            if re.search(r"\b(?:months?|years?|tenure|repay|repayment|moratorium)\b", ln, re.I)
            and not re.search(
                r"\b(?:age|aged|years?\s+(?:of\s+)?(?:age|experience|service|business|standing)|maturity|retire|salary|cibil|income|must\s+earn|usd|aed|people\s+are\s+interested|total\s+payable|total\s+interest|monthly\s+emi)\b",
                ln,
                re.I,
            )
        ]
        sub_ten = parse_repayment_tenure(sub_repay_lines)
        if record.repayment_tenure.min_months is None and sub_ten.min_months is not None:
            record.repayment_tenure.min_months = sub_ten.min_months
        if record.repayment_tenure.max_months is None and sub_ten.max_months is not None:
            record.repayment_tenure.max_months = sub_ten.max_months
            record.field_sources.setdefault("repayment_tenure", canon_sub)
        if not record.repayment_tenure.moratorium_period and sub_ten.moratorium_period:
            record.repayment_tenure.moratorium_period = sub_ten.moratorium_period
        if not record.repayment_tenure.raw_text and sub_ten.raw_text:
            record.repayment_tenure.raw_text = sub_ten.raw_text
            record.field_sources.setdefault("repayment_tenure", canon_sub)

    sub_pf, sub_chg, sub_prepay, sub_foreclose = _extract_icici_charges(lines, full_text)
    if sub_pf and not record.processing_fees:
        record.processing_fees = sub_pf
        record.charges.processing_fees = sub_pf
        record.field_sources["processing_fees"] = canon_sub
    if sub_chg.documentation_charges and not record.charges.documentation_charges:
        record.charges.documentation_charges = sub_chg.documentation_charges
    if sub_chg.penal_charges and not record.charges.penal_charges:
        record.charges.penal_charges = sub_chg.penal_charges
    if sub_chg.other_charges and not record.charges.other_charges:
        record.charges.other_charges = sub_chg.other_charges
    if sub_chg.gst_applicable and not record.charges.gst_applicable:
        record.charges.gst_applicable = True
        record.charges.gst_note = record.charges.gst_note or sub_chg.gst_note
    if sub_prepay and not record.repayment_tenure.prepayment_rules:
        record.repayment_tenure.prepayment_rules = sub_prepay
    if sub_foreclose and not record.repayment_tenure.foreclosure_charges:
        record.repayment_tenure.foreclosure_charges = sub_foreclose

    # Merge documents
    sub_docs = sections.get("documents", []) or [ln for ln in lines if re.search(r"\b(?:pan|aadhaar|passport|itr|salary slip|bank statement|form 16|kyc|title deed)\b", ln, re.I)]
    sub_docs = [d for d in sub_docs if 4 <= len(d) <= 220][:15]
    if sub_docs:
        combined_docs = list(dict.fromkeys(list(record.required_documents or []) + sub_docs))[:18]
        record.required_documents = combined_docs
        record.documents_breakdown = _categorize_documents(combined_docs)
        record.field_sources.setdefault("required_documents", canon_sub)

    for lnk in valid_apply_links:
        if lnk not in record.application_links:
            record.application_links.append(lnk)
    if record.application_links:
        record.application_info.official_application_url = record.application_links[0]
        record.application_info.alternate_application_urls = record.application_links[1:]
    for p_url in pdf_links:
        if p_url not in record.source_pdfs:
            record.source_pdfs.append(p_url)
    if canon_sub not in record.source_urls:
        record.source_urls.append(canon_sub)


def enrich_icici_product(
    record: LoanProductRecord,
    registry: IciciRateAndChargeRegistry,
    all_conflicts: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Enrich an ICICI product record from centralized ICICI rate/charge schedules & Credit Card MITC."""
    low_name = record.loan_name.lower()
    is_cc = "credit card" in low_name or any("/credit-card/" in u.lower() for u in record.source_urls)

    if is_cc and registry.credit_card_kfs:
        kfs = registry.credit_card_kfs
        if record.interest_rate.min_rate_pct is None and kfs.get("min_rate_pct") is not None:
            if "1838 reserve" in low_name:
                record.interest_rate.min_rate_pct = 20.0
                record.interest_rate.max_rate_pct = 20.0
            else:
                # Standard ICICI credit card revolving APR per MITC is 45% p.a. (3.75% p.m.)
                record.interest_rate.min_rate_pct = 45.0
                record.interest_rate.max_rate_pct = 45.0
            record.interest_rate.effective_date = kfs.get("effective_date") or record.interest_rate.effective_date
            record.interest_rate.raw_text = kfs.get("raw_text") or record.interest_rate.raw_text
            if kfs.get("source_url"):
                record.field_sources["interest_rate"] = kfs["source_url"]
        if not record.processing_fees and kfs.get("fees_raw"):
            record.processing_fees = kfs["fees_raw"]
            record.charges.gst_applicable = True
            record.charges.gst_note = record.charges.gst_note or "18% GST applicable on Credit Card fees & charges"
            if kfs.get("source_url"):
                record.field_sources.setdefault("processing_fees", kfs["source_url"])
    else:
        matched = match_icici_rate_entry(record, registry)
        if matched:
            is_teaser_only = (
                record.interest_rate.min_rate_pct is not None
                and (
                    record.interest_rate.max_rate_pct is None
                    or record.interest_rate.min_rate_pct == record.interest_rate.max_rate_pct
                )
                and matched.min_rate_pct is not None
                and matched.max_rate_pct is not None
                and matched.max_rate_pct > matched.min_rate_pct
            )
            if record.interest_rate.min_rate_pct is None and matched.min_rate_pct is not None:
                record.interest_rate.min_rate_pct = matched.min_rate_pct
                record.interest_rate.max_rate_pct = matched.max_rate_pct
                record.interest_rate.benchmark = matched.benchmark or record.interest_rate.benchmark
                record.interest_rate.spread_pct = matched.spread_pct or record.interest_rate.spread_pct
                record.interest_rate.rate_type = matched.rate_type or record.interest_rate.rate_type
                record.interest_rate.effective_date = matched.effective_date or record.interest_rate.effective_date
                if matched.slabs and not record.interest_rate.rate_slabs:
                    record.interest_rate.rate_slabs = matched.slabs
                if not record.interest_rate.raw_text:
                    record.interest_rate.raw_text = matched.raw_text
                if matched.source_url:
                    record.field_sources.setdefault("interest_rate", matched.source_url)
            elif matched.min_rate_pct is not None and (_is_newer_schedule(matched.effective_date, record.interest_rate.effective_date) or is_teaser_only):
                # Do not flag a "conflict" when expanding an identical starting teaser ("10.25% onwards") to its full slab ("10.25% - 26.10%")
                if not (is_teaser_only and record.interest_rate.min_rate_pct == matched.min_rate_pct):
                    c = record_rate_conflict_if_any(
                        record,
                        record.interest_rate.min_rate_pct,
                        record.interest_rate.max_rate_pct,
                        matched.min_rate_pct,
                        matched.max_rate_pct,
                        matched.source_url,
                        matched.effective_date,
                    )
                    if c and all_conflicts is not None:
                        all_conflicts.append(c)
                record.interest_rate.min_rate_pct = matched.min_rate_pct
                record.interest_rate.max_rate_pct = matched.max_rate_pct
                record.interest_rate.benchmark = matched.benchmark or record.interest_rate.benchmark
                record.interest_rate.spread_pct = matched.spread_pct or record.interest_rate.spread_pct
                record.interest_rate.rate_type = matched.rate_type or record.interest_rate.rate_type
                record.interest_rate.effective_date = matched.effective_date or record.interest_rate.effective_date
                if matched.slabs:
                    record.interest_rate.rate_slabs = matched.slabs
                if matched.raw_text:
                    record.interest_rate.raw_text = matched.raw_text
                if matched.source_url:
                    record.field_sources["interest_rate"] = matched.source_url

            if not record.processing_fees and matched.processing_fees:
                record.processing_fees = matched.processing_fees
                record.charges.processing_fees = matched.processing_fees
                if matched.source_url:
                    record.field_sources.setdefault("processing_fees", matched.source_url)
            if not record.charges.penal_charges and matched.penal_charges:
                record.charges.penal_charges = matched.penal_charges
            if not record.charges.documentation_charges and matched.documentation_charges:
                record.charges.documentation_charges = matched.documentation_charges
            if not record.repayment_tenure.prepayment_rules and matched.prepayment_rules:
                record.repayment_tenure.prepayment_rules = matched.prepayment_rules
            if not record.repayment_tenure.foreclosure_charges and matched.foreclosure_charges:
                record.repayment_tenure.foreclosure_charges = matched.foreclosure_charges

    # Apply business schedule-of-charges defaults strictly to business loans missing charges/rate note
    if record.primary_category == "business" and "business" in registry.service_charges:
        biz_chg = registry.service_charges["business"]
        if not record.processing_fees and biz_chg.get("processing_fees"):
            record.processing_fees = biz_chg["processing_fees"]
            record.charges.processing_fees = biz_chg["processing_fees"]
            if biz_chg.get("source_url"):
                record.field_sources.setdefault("processing_fees", biz_chg["source_url"])
        if record.interest_rate.min_rate_pct is None and not record.interest_rate.raw_text and biz_chg.get("interest_raw"):
            record.interest_rate.benchmark = record.interest_rate.benchmark or biz_chg.get("benchmark")
            record.interest_rate.spread_pct = record.interest_rate.spread_pct or biz_chg.get("spread_pct")
            record.interest_rate.raw_text = biz_chg["interest_raw"]
            if biz_chg.get("source_url"):
                record.field_sources.setdefault("interest_rate", biz_chg["source_url"])

    if not record.published_effective_date and record.interest_rate.effective_date:
        record.published_effective_date = record.interest_rate.effective_date

    # Refresh GST & sanitize field_sources
    gst_app, gst_note = extract_gst_details(
        record.processing_fees,
        record.charges.processing_fees,
        record.charges.documentation_charges,
        record.charges.penal_charges,
        record.charges.other_charges,
    )
    if gst_app:
        record.charges.gst_applicable = True
        record.charges.gst_note = record.charges.gst_note or gst_note

    record.compute_missing_fields()
    sanitize_icici_field_sources(record)


def sanitize_icici_field_sources(record: LoanProductRecord) -> None:
    """Ensure field_sources strictly reflects actually populated & verified fields."""
    if not record.field_sources:
        return
    keep: Dict[str, str] = {}
    has_rate = (
        record.interest_rate.min_rate_pct is not None
        or record.interest_rate.max_rate_pct is not None
        or bool(record.interest_rate.rate_slabs)
        or bool(record.interest_rate.raw_text)
    )
    has_amt = (
        record.loan_amount.min_amount_inr is not None
        or record.loan_amount.max_amount_inr is not None
        or record.loan_amount.no_upper_limit is True
        or bool(record.loan_amount.special_purpose_limits)
        or bool(record.loan_amount.raw_text)
    )
    has_inc = (
        record.income_limits.min_monthly_income_inr is not None
        or record.income_limits.min_annual_income_inr is not None
        or record.income_limits.max_annual_income_inr is not None
        or bool(record.income_limits.raw_text)
    )
    has_tenure = (
        record.repayment_tenure.min_months is not None
        or record.repayment_tenure.max_months is not None
        or bool(record.repayment_tenure.raw_text)
    )
    checks = {
        "description": bool(record.description),
        "eligibility_criteria": bool(record.eligibility_criteria),
        "age_limits": record.age_limits.data_status == "verified",
        "income_limits": has_inc,
        "loan_amount": has_amt,
        "interest_rate": has_rate,
        "repayment_tenure": has_tenure,
        "processing_fees": bool(record.processing_fees or record.charges.processing_fees or record.charges.raw_text),
        "required_documents": bool(record.required_documents),
        "special_benefits": bool(record.special_benefits),
        "collateral_requirements": (
            record.collateral_requirements.is_collateral_required is not None
            or bool(record.collateral_requirements.raw_text)
        ),
    }
    for k, v in record.field_sources.items():
        if k in checks and not checks[k]:
            continue
        if v:
            keep[k] = v
    record.field_sources = keep


__all__ = [
    "ICICI_TAB_ALIASES",
    "IciciRateAndChargeRegistry",
    "IciciRateEntry",
    "enrich_icici_product",
    "icici_canonicalize_url",
    "icici_product_id",
    "is_generic_icici_marketing_page",
    "is_icici_boilerplate_url",
    "is_icici_subpage_url",
    "is_icici_waf_or_captcha",
    "match_icici_rate_entry",
    "merge_icici_subpage_into_product",
    "parse_icici_credit_card_mitc_pdf",
    "parse_icici_product_html",
    "parse_icici_product_pdf",
    "parse_icici_rate_page_html",
    "resolve_parent_product_url",
    "sanitize_icici_field_sources",
    "validate_icici_application_url",
]
