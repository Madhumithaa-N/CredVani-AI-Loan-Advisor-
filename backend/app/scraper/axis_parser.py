"""HTML, rate-table, PDF, and subpage parser for official Axis Bank loan pages."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Comment, Tag

from app.scraper.axis_config import (
    AXIS_ALLOWED_HOSTS,
    AXIS_ALLOWED_SUFFIXES,
    AXIS_BANK_ID,
    AXIS_BANK_NAME,
    AXIS_BASE_URL,
    AXIS_BOILERPLATE_PATTERNS,
    AXIS_CANONICAL_HOSTS,
    AXIS_CANONICAL_PATH_ALIASES,
    AXIS_CATEGORY_HUB_PATHS,
    AXIS_NOISE_PATTERNS,
    AXIS_NON_APPLY_PATHS,
    AXIS_SEO_CLONE_PATTERNS,
    AXIS_SUBPAGE_SUFFIXES,
    AXIS_TAB_ALIASES,
)
from app.scraper.html_parser import (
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
from app.scraper.http_client import is_captcha_challenge
from app.scraper.models import (
    ApplicationDetails,
    ChargesInfo,
    InterestRateInfo,
    LoanAmountRange,
    LoanProductRecord,
    RepaymentTenure,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.validator import (
    canonicalize_url,
    record_rate_conflict_if_any,
    validate_application_url,
)

_AXIS_NOISE_RES = tuple(re.compile(p, re.I) for p in AXIS_NOISE_PATTERNS)


@dataclass
class AxisRateEntry:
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
    documentation_charges: Optional[str] = None
    penal_charges: Optional[str] = None
    prepayment_rules: Optional[str] = None
    foreclosure_charges: Optional[str] = None
    min_amount_inr: Optional[float] = None
    max_amount_inr: Optional[float] = None
    min_tenure_months: Optional[int] = None
    max_tenure_months: Optional[int] = None
    gst_applicable: Optional[bool] = None
    gst_note: Optional[str] = None


@dataclass
class AxisRateAndChargeRegistry:
    entries: Dict[str, AxisRateEntry] = field(default_factory=dict)
    repo_rate_pct: Optional[float] = None
    mclr_1yr_pct: Optional[float] = None
    mclr_3yr_pct: Optional[float] = None

    def match_for_product(self, record: LoanProductRecord) -> Optional[AxisRateEntry]:
        nl = record.loan_name.lower()
        ul = " ".join(record.source_urls).lower()
        combined = f"{nl} {ul}"

        # Most-specific rules first so e.g. Personal Loan for Home Renovation uses personal rates
        rules: Tuple[Tuple[Tuple[str, ...], str], ...] = (
            (("used car", "used-car"), "used_car_loan_rates"),
            (("two wheeler", "two-wheeler", "super bike", "super-bike"), "two_wheeler_loan_rates"),
            (("personal loan", "personal-loan", "emergency loan", "top-up personal", "unsecured loan"), "personal_loan_rates"),
            (("car loan", "car-loan", "loan against car", "loan-against-car"), "car_loan_rates"),
            (("education loan", "education-loan", "central scheme subsidy", "central-scheme-subsidy"), "education_loan_rates"),
            (("gold loan", "gold-loan"), "gold_loan_rates"),
            (("loan against securit", "loan-against-securit"), "las_rates"),
            (("loan against property", "loan-against-property", "lease rental", "reverse mortgage", "overdraft facility against property"), "lap_rates"),
            (("home loan", "home-loan", "asha", "shubh aarambh", "saakaar", "quikpay", "super saver", "fast forward", "pmay", "pradhan mantri awas"), "home_loan_rates"),
        )
        for tokens, key in rules:
            if any(t in combined for t in tokens) and key in self.entries:
                return self.entries[key]

        cat_map = {
            "home": "home_loan_rates",
            "personal": "personal_loan_rates",
            "education": "education_loan_rates",
            "vehicle": "car_loan_rates",
            "gold": "gold_loan_rates",
            "lap": "lap_rates",
        }
        fallback = cat_map.get(record.primary_category)
        if fallback and fallback in self.entries:
            return self.entries[fallback]
        return None


def axis_canonicalize_url(url: str) -> str:
    from urllib.parse import parse_qsl, urlencode

    canon = canonicalize_url(
        url,
        base_url=AXIS_BASE_URL,
        canonical_hosts=AXIS_CANONICAL_HOSTS,
        path_aliases=AXIS_CANONICAL_PATH_ALIASES,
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


def is_axis_waf_or_captcha(html: str) -> bool:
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
        )
        if any(m in low for m in waf_markers):
            return True
    return False


def is_axis_boilerplate_url(url: str) -> bool:
    low = url.lower()
    if any(p in low for p in AXIS_BOILERPLATE_PATTERNS):
        return True
    if any(p in low for p in AXIS_SEO_CLONE_PATTERNS):
        return True
    path = urlparse(low).path
    if path.endswith((".jpg", ".jpeg", ".png", ".svg", ".gif", ".webp", ".css", ".js", ".ico", ".woff2", ".xml")):
        return True
    return False


def is_axis_subpage_url(url: str) -> bool:
    path = urlparse(url.lower()).path.rstrip("/")
    return any(path.endswith(suf) for suf in AXIS_SUBPAGE_SUFFIXES)


def resolve_axis_parent_product_url(url: str) -> Optional[str]:
    canon = axis_canonicalize_url(url)
    parsed = urlparse(canon)
    path = parsed.path.rstrip("/")
    for suf in AXIS_SUBPAGE_SUFFIXES:
        if path.lower().endswith(suf):
            parent_path = path[: -len(suf)].rstrip("/")
            if parent_path and parent_path != "/":
                return urlunparse((parsed.scheme, parsed.netloc, parent_path, "", "", ""))
    return None


def validate_axis_application_url(url: str) -> Tuple[bool, Optional[str]]:
    ok, reason = validate_application_url(
        url,
        allowed_hosts=AXIS_ALLOWED_HOSTS,
        allowed_suffixes=AXIS_ALLOWED_SUFFIXES,
    )
    if not ok:
        return False, reason
    low = url.lower()
    if any(tok in low for tok in AXIS_NON_APPLY_PATHS):
        return False, "irrelevant_utility_link"
    parsed = urlparse(low)
    path = parsed.path.rstrip("/")
    if path in AXIS_CATEGORY_HUB_PATHS or path == "":
        host = parsed.hostname or ""
        if not host.startswith(("application.", "digital.", "maximus.")):
            return False, "hub_or_homepage_link"
    return True, None


def extract_axis_pagination_links(html: str, current_url: str) -> List[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: List[str] = []
    seen = {axis_canonicalize_url(current_url)}
    candidates: List[Tag] = []
    candidates.extend(soup.find_all("a", attrs={"rel": lambda v: v and "next" in (v if isinstance(v, list) else [v])}))
    for sel in (".pagination a[href]", "nav[aria-label*='pag' i] a[href]", "a[aria-label*='next' i][href]", "a[href*='page=']"):
        candidates.extend(soup.select(sel))
    for a in candidates:
        href = html_lib.unescape(str(a.get("href") or "").strip())
        if not href or href.startswith("#") or href.lower().startswith(("javascript:", "mailto:", "tel:")):
            continue
        full = axis_canonicalize_url(urljoin(current_url, href))
        if not full or full in seen or is_axis_boilerplate_url(full):
            continue
        seen.add(full)
        found.append(full)
    return found


def _strip_axis_chrome(soup: BeautifulSoup) -> Tag:
    """Extract <main> cleanly and strip Sitefinity nav/footer/form/calculator chrome."""
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    # Grab <main> BEFORE decomposing <header>/<nav>, so nothing wraps/removes <main>
    root = soup.find("main") or soup.select_one("#main-content, .sfPublicWrapper") or soup.body or soup

    for sel in (
        "header",
        "footer",
        "nav",
        "script",
        "style",
        "noscript",
        "iframe",
        "svg",
        "form",
        ".breadcrumb",
        ".calculator",
        ".emi-calculator",
        ".modal",
        ".popup",
        ".cookie-banner",
        ".related-blogs",
        ".blog-section",
        ".axis-chatbot",
    ):
        for el in root.select(sel):
            el.decompose()
    return root


def _clean_axis_lines(lines: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for ln in lines:
        c = _clean_text(ln)
        if not c or len(c) < 3:
            continue
        if any(pat.search(c) for pat in _AXIS_NOISE_RES):
            continue
        low = c.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(c)
    return out


def _extract_effective_date(text: str) -> Optional[str]:
    m = re.search(
        r"(?:effective(?:\s+from)?|w\.?e\.?f\.?|last\s+updated(?:\s+on)?|as\s+on|revised\s+on|disbursed)\s*[:\-–]?\s*"
        r"(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+,?\s*\d{4}|\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|[A-Za-z]{3,9}\s*['’]?\d{2}(?:\s*-\s*[A-Za-z]{3,9}\s*['’]?\d{2})?|[A-Za-z]+\s+\d{4})",
        text,
        re.I,
    )
    if m:
        return _clean_text(m.group(1))
    # Axis titles often state "(Dec 2026)"
    m_hdr = re.search(r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b", text, re.I)
    if m_hdr:
        return _clean_text(m_hdr.group(1))
    return None


def _extract_axis_benchmark(text: str) -> Tuple[Optional[str], Optional[float], Optional[float], Optional[float], Optional[str]]:
    """Extract (benchmark_label, repo_pct, mclr_1yr_pct, mclr_3yr_pct, spread_pct) without guessing."""
    repo_pct: Optional[float] = None
    mclr_1yr: Optional[float] = None
    mclr_3yr: Optional[float] = None
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None

    m_repo = re.search(r"(?:policy\s+)?repo(?:\s+rate)?\s*(?:=|:|is|at|-|–)\s*(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if m_repo:
        val = float(m_repo.group(1))
        if 4.0 <= val <= 10.5:
            repo_pct = val
            benchmark = f"Repo Rate ({val:.2f}%)"

    m_m1 = re.search(r"1\s*[- ]?(?:yr|year)\s*mclr[^%\d]{0,20}(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if m_m1:
        val = float(m_m1.group(1))
        if 4.0 <= val <= 15.0:
            mclr_1yr = val
            if not benchmark:
                benchmark = f"1-Year MCLR ({val:.2f}%)"

    m_m3 = re.search(r"3\s*[- ]?(?:yr|year)\s*mclr[^%\d]{0,20}(\d{1,2}\.\d{1,2})\s*%", text, re.I)
    if m_m3:
        val = float(m_m3.group(1))
        if 4.0 <= val <= 15.0:
            mclr_3yr = val
            if not benchmark:
                benchmark = f"3-Year MCLR ({val:.2f}%)"

    m_spread = re.search(
        r"(?:repo(?:\s+rate)?\s*\+\s*\d{1,2}\.\d{1,2}\s*%(?:\s*(?:to|-|–)\s*(?:repo(?:\s+rate)?\s*\+\s*)?\d{1,2}\.\d{1,2}\s*%)?)",
        text,
        re.I,
    )
    if m_spread:
        spread_pct = _clean_text(m_spread.group(0))
        if not benchmark:
            benchmark = "Repo Rate"

    if not benchmark:
        low = text.lower()
        for kw, label in (
            ("repo rate", "Repo Rate"),
            ("repo +", "Repo Rate"),
            ("eblr", "EBLR (External Benchmark Lending Rate)"),
            ("mclr", "MCLR"),
            ("rplr", "RPLR"),
        ):
            if kw in low:
                benchmark = label
                break

    return benchmark, repo_pct, mclr_1yr, mclr_3yr, spread_pct


def _parse_axis_interest_rate_info(text: str) -> InterestRateInfo:
    info = InterestRateInfo()
    if not text:
        return info

    info.effective_date = _extract_effective_date(text)
    bm, repo_pct, m1, m3, spread = _extract_axis_benchmark(text)
    info.benchmark = bm
    info.spread_pct = spread

    low = text.lower()
    has_floating = any(k in low for k in ("floating", "variable", "repo", "eblr", "mclr"))
    has_fixed = "fixed rate" in low or "fixed interest" in low or "no reset" in low
    if has_floating and has_fixed:
        info.rate_type = "Floating / Fixed"
    elif has_floating:
        info.rate_type = "Floating"
    elif has_fixed:
        info.rate_type = "Fixed"

    # Explicit women concession % only when published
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

    # Explicit rate ranges (skip spreads after "REPO +", GST, processing fee, penal, margin, LTV, subvention)
    rate_candidates: List[Tuple[float, Optional[float], str]] = []
    for m in re.finditer(
        r"(\d{1,2}(?:\.\d{1,2})?)\s*%?\s*(?:to|-|–|—)\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)?",
        text,
        re.I,
    ):
        ctx_before = text[max(0, m.start() - 55): m.start()].lower()
        ctx_after = text[m.end(): min(len(text), m.end() + 30)].lower()
        if re.search(r"(?:repo(?:\s+rate)?|mclr|eblr|rplr|base\s+rate)\*?\s*\+\s*$", ctx_before):
            continue
        if any(
            bad in ctx_before
            for bad in (
                "processing", "foreclosure", "prepayment", "part payment", "penal", "overdue",
                "margin", "ltv", "gst", "cashback", "subsidy", "subvention", "spread", "funding",
                "financing", "down payment", "reward", "discount", "delayed payment",
            )
        ) or any(
            bad in ctx_after
            for bad in ("margin", "ltv", "gst", "processing", "cashback", "subsidy", "subvention", "per month", "p.m.")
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

    # Single "starting at X%" / "X% onwards" (keep max_rate_pct=None)
    m_start = re.search(
        r"(?:starting\s+(?:at|from)|starts\s+(?:at|from)|from|@)\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:\*|\s)*(?:p\.?\s*a\.?|per\s+annum|onwards)?|"
        r"(\d{1,2}(?:\.\d{1,2})?)\s*%\s*\*?\s*(?:p\.?\s*a\.?|per\s+annum)?\s+onwards",
        text,
        re.I,
    )
    if m_start:
        ctx = text[max(0, m_start.start() - 45): min(len(text), m_start.end() + 30)].lower()
        if not any(bad in ctx for bad in ("processing", "foreclosure", "prepayment", "penal", "gst", "margin", "ltv", "repo", "cashback", "discount", "subvention", "subsidy")):
            val = float(m_start.group(1) or m_start.group(2))
            if 5.0 <= val <= 45.0:
                info.min_rate_pct = val
                info.max_rate_pct = None
                info.raw_text = _clean_text(m_start.group(0))[:200]
                return info

    # Single explicitly labelled ROI
    m_single = re.search(
        r"(?:interest\s+rate|rate\s+of\s+interest|roi)\s*(?:is|of|:|\-|–)?\s*(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)?",
        text,
        re.I,
    )
    if m_single:
        ctx = text[max(0, m_single.start() - 35): min(len(text), m_single.end() + 35)].lower()
        val = float(m_single.group(1))
        if 5.0 <= val <= 45.0 and not any(bad in ctx for bad in ("subvention", "subsidy", "gst", "penal", "delayed", "per month", "p.m.", "cashback", "mclr", "repo")):
            if not (repo_pct and abs(val - repo_pct) < 0.01) and not (m1 and abs(val - m1) < 0.01) and not (m3 and abs(val - m3) < 0.01):
                info.min_rate_pct = val
                info.raw_text = _clean_text(m_single.group(0))[:200]
    return info


def _parse_axis_loan_amount(lines: List[str]) -> LoanAmountRange:
    res = LoanAmountRange()
    candidate_lines = [
        ln for ln in lines
        if re.search(r"(?:loan\s+amount|quantum|borrow|upto|up\s+to|maximum|minimum|limit|lakh|crore|cr\b|rs\.?|₹)", ln, re.I)
        and not re.search(r"\b(?:salary|income|turnover|earning|net\s+take\s+home|per\s+month|p\.m\.|itr|annual\s+income)\b", ln, re.I)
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
        if re.search(
            r"\b(?:processing\s+fee|processing\s+charge|admin\s+charge|stamp\s+duty|section\s+80|section\s+24|deduction|penalty|emi\s+of|subsidy|subvention|grant|rebate|waiver|cashback|save\s+up\s+to|assistance|pmay|whichever\s+is)\b",
            ln,
            re.I,
        ):
            continue

        for m in re.finditer(rf"{amt_token}\s*(?:to|-|–)\s*{amt_token}", ln, re.I):
            v1 = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
            v2 = _parse_indian_currency_to_inr(m.group(3), m.group(4) or "")
            if v1 and v2 and 10_000 <= v1 <= 10_000_000_000 and 10_000 <= v2 <= 10_000_000_000:
                min_vals.append(min(v1, v2))
                max_vals.append(max(v1, v2))
                raw_hits.append(ln[:180])

        for m in re.finditer(rf"(?:minimum|min\.?|starts?\s+(?:at|from))\s*(?:loan\s+amount\s*)?(?:of|is|:|-|–)?\s*{amt_token}", ln, re.I):
            val = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
            if val and 10_000 <= val <= 10_000_000_000:
                min_vals.append(val)
                raw_hits.append(ln[:180])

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


def _parse_axis_charges(lines: List[str], full_text: str) -> Tuple[Optional[str], ChargesInfo]:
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
        elif re.search(r"\badmin(?:istrative)?\s+(?:fee|charge)|\blogin\s+fee|\bconversion\s+fee", low):
            admin_lines.append(ln)
        elif re.search(r"\bpenal\s+(?:charge|interest)|\blate\s+payment\s+(?:charge|fee)|\boverdue\s+charge", low):
            penal_lines.append(ln)
        elif re.search(r"\b(?:return|bounce|nach|ecs|swap|cancellation|duplicate\s+(?:no\s+dues|statement|repayment))\s+(?:fee|charge)", low):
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
        charges.processing_fees, charges.documentation_charges,
        charges.administrative_charges, charges.penal_charges,
        charges.other_charges, full_text[:4000],
    )
    if gst_app:
        charges.gst_applicable = True
        charges.gst_note = gst_note
    if proc_lines or doc_lines or penal_lines or other_lines:
        charges.raw_text = " | ".join(dict.fromkeys((proc_lines + doc_lines + penal_lines + other_lines)[:4]))[:400]
    return charges.processing_fees, charges


def _parse_axis_repayment(lines: List[str]) -> RepaymentTenure:
    tenure_safe = [
        ln for ln in lines
        if not re.search(
            r"\b(?:age|years?\s+old|at\s+(?:loan\s+)?maturity|retirement|minimum\s+age|maximum\s+age|experience|vintage|itr|continuity)\b",
            ln,
            re.I,
        )
    ]
    ten = parse_repayment_tenure(tenure_safe)
    for ln in lines:
        low = ln.lower()
        if not ten.moratorium_period and "moratorium" in low:
            ten.moratorium_period = _clean_text(ln)[:200]
        if not ten.repayment_frequency and any(k in low for k in ("emi", "monthly instalment", "quarterly", "half-yearly", "bullet repayment")):
            ten.repayment_frequency = _clean_text(ln)[:180]
        if not ten.prepayment_rules and any(k in low for k in ("prepayment", "part payment", "part-payment", "pre-payment", "partpayment")):
            ten.prepayment_rules = _clean_text(ln)[:240]
        if not ten.foreclosure_charges and any(k in low for k in ("foreclosure", "pre-closure", "preclosure")):
            ten.foreclosure_charges = _clean_text(ln)[:240]
    return ten


def _extract_credit_score(text: str) -> Optional[str]:
    m = re.search(
        r"(?:cibil|credit\s+score)[^.\n]{0,45}?(?:of|above|minimum|at\s+least|>=?|score|-)?\s*(\d{3}(?:\s*(?:\+|and\s+above|or\s+above|to\s+\d{3}))?)",
        text,
        re.I,
    )
    if m:
        num = int(re.match(r"\d{3}", m.group(1)).group(0))
        if 550 <= num <= 900:
            return _clean_text(m.group(0))[:120]
    return None


def parse_axis_rate_page_html(
    html: str,
    url: str,
    product_key: str,
) -> Tuple[Optional[AxisRateEntry], Optional[float], Optional[float], Optional[float]]:
    """Parse Axis Bank's structured Effective ROI / Min-Max ROI / MCLR / Repo Rate tables accurately."""
    if not html or is_axis_waf_or_captcha(html):
        return None, None, None, None
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    container = _strip_axis_chrome(soup)
    lines = _clean_axis_lines(_extract_lines_from_node(container))
    full_text = " ".join(lines)
    canon_url = axis_canonicalize_url(url)

    bm, repo_pct, m1, m3, spread = _extract_axis_benchmark(full_text)
    eff_date = _extract_effective_date(full_text)

    slabs: List[Dict[str, Any]] = []
    min_candidates: List[float] = []
    max_candidates: List[float] = []
    entry_min_amt: Optional[float] = None
    entry_max_amt: Optional[float] = None
    entry_min_ten: Optional[int] = None
    entry_max_ten: Optional[int] = None

    for table in container.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        # Detect banner row + optional 2-row sub-header (like Axis Personal Loan's Min/Max ROI + Mean Rate)
        header_idx = 0
        headers = [_clean_text(c.get_text(" ")).lower() for c in rows[0].find_all(["th", "td"])]
        if len(headers) == 1 and len(rows) >= 3:
            header_idx = 1
            headers = [_clean_text(c.get_text(" ")).lower() for c in rows[1].find_all(["th", "td"])]
        header_str = " ".join(headers)

        # Check for Axis Gold Loan "Parameters | Min | Max" summary table
        if "parameters" in header_str and "min" in header_str and "max" in header_str:
            for tr in rows[header_idx + 1:]:
                cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
                if len(cells) >= 3:
                    lbl = cells[0].lower()
                    if "interest rate" in lbl:
                        p1 = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", cells[1])
                        p2 = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", cells[2])
                        if p1:
                            min_candidates.append(float(p1.group(1)))
                        if p2:
                            max_candidates.append(float(p2.group(1)))
                    elif "loan amount" in lbl:
                        a1 = re.search(r"(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l)?", cells[1], re.I)
                        a2 = re.search(r"(?:₹|rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l)?", cells[2], re.I)
                        if a1:
                            entry_min_amt = _parse_indian_currency_to_inr(a1.group(1), a1.group(2) or "")
                        if a2:
                            entry_max_amt = _parse_indian_currency_to_inr(a2.group(1), a2.group(2) or "")
                    elif "tenure" in lbl:
                        t_info = _parse_axis_repayment([f"{cells[1]} to {cells[2]}"])
                        entry_min_ten = t_info.min_months
                        entry_max_ten = t_info.max_months
            continue

        # Identify Effective ROI / Min ROI / Max ROI / Mean columns so we NEVER leak MCLR/Spread/Mean!
        effective_cols = [
            i for i, h in enumerate(headers)
            if any(k in h for k in ("effective rate", "effective roi", "effective interest"))
        ]
        # Handle 2-row merged headers (Personal Loan: Min ROI per annum | Max ROI per annum | Mean Rate)
        data_start = header_idx + 1
        if not effective_cols and data_start < len(rows):
            sub_headers = [_clean_text(c.get_text(" ")).lower() for c in rows[data_start].find_all(["th", "td"])]
            if any("min roi" in sh or "max roi" in sh for sh in sub_headers):
                min_roi_idx = next((i for i, sh in enumerate(sub_headers) if "min" in sh and "roi" in sh), None)
                max_roi_idx = next((i for i, sh in enumerate(sub_headers) if "max" in sh and "roi" in sh), None)
                for tr in rows[data_start + 1:]:
                    cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
                    # Row may have leading Product cell shifting indices by +1
                    offset = 1 if len(cells) == len(sub_headers) + 1 else 0
                    if min_roi_idx is not None and (min_roi_idx + offset) < len(cells):
                        m1_r = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", cells[min_roi_idx + offset])
                        m2_r = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", cells[max_roi_idx + offset]) if (max_roi_idx is not None and (max_roi_idx + offset) < len(cells)) else None
                        if m1_r:
                            lo = float(m1_r.group(1))
                            hi = float(m2_r.group(1)) if m2_r else None
                            if 5.0 <= lo <= 45.0:
                                min_candidates.append(lo)
                            if hi and 5.0 <= hi <= 45.0:
                                max_candidates.append(hi)
                            slabs.append({"tier": cells[0][:100], "min_rate_pct": lo, "max_rate_pct": hi})
                continue

        if not effective_cols and not any(k in header_str for k in ("interest rate", "rate of interest", "roi")):
            continue

        # Identify excluded columns (MCLR, Repo, Benchmark, EBLR, Spread, Mean, Reset, Processing, Doc)
        excluded_cols = {
            i for i, h in enumerate(headers)
            if any(bad in h for bad in ("mclr", "repo", "benchmark", "eblr", "spread", "mean", "avg", "reset", "processing", "document", "charge", "fee", "tenure"))
        }
        target_cols = effective_cols if effective_cols else [i for i in range(1, len(headers)) if i not in excluded_cols]

        for tr in rows[data_start:]:
            cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            row_label = cells[0]
            if re.match(r"^\d+$", row_label.strip()):
                continue
            if re.search(r"\b(?:processing|foreclosure|prepayment|partpayment|penal|admin|duplicate|swap|return|gst|stamp|cibil\s+(?:charge|fee|report))\b", row_label, re.I):
                continue

            row_rates: List[float] = []
            for ci in target_cols:
                if ci >= len(cells):
                    continue
                cell = cells[ci]
                if "repo +" in cell.lower() and "=" not in cell:
                    continue
                pcts = [float(x) for x in re.findall(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", cell) if 6.0 <= float(x) <= 45.0]
                row_rates.extend(pcts)

            if row_rates:
                rmin = min(row_rates)
                rmax = max(row_rates) if len(set(row_rates)) > 1 else None
                min_candidates.append(rmin)
                if rmax is not None:
                    max_candidates.append(rmax)
                slabs.append({"tier": row_label[:120], "min_rate_pct": rmin, "max_rate_pct": rmax})

    text_info = _parse_axis_interest_rate_info(full_text)
    if not min_candidates and text_info.min_rate_pct is not None:
        min_candidates.append(text_info.min_rate_pct)
    if not max_candidates and text_info.max_rate_pct is not None:
        max_candidates.append(text_info.max_rate_pct)

    proc_fee, charges = _parse_axis_charges(lines, full_text)
    ten = _parse_axis_repayment(lines)

    # Derive Repo Rate = Effective Min - Spread Min when Axis shows "REPO + 2.00% to REPO + 2.85% | 8.00% to 8.85%"
    if repo_pct is None and "repo" in full_text.lower():
        m_derive = re.search(
            r"repo(?:\s+rate)?\s*\+\s*(\d{1,2}\.\d{1,2})\s*%\s*(?:to|-|–)\s*(?:repo(?:\s+rate)?\s*\+\s*)?\d{1,2}\.\d{1,2}\s*%[^%\d]{0,15}(\d{1,2}\.\d{1,2})\s*%\s*(?:to|-|–)",
            full_text,
            re.I,
        )
        if m_derive:
            derived = round(float(m_derive.group(2)) - float(m_derive.group(1)), 2)
            if 4.0 <= derived <= 9.0:
                repo_pct = derived
                bm = f"Repo Rate ({derived:.2f}%)"

    entry = AxisRateEntry(
        product_key=product_key,
        min_rate_pct=min(min_candidates) if min_candidates else None,
        max_rate_pct=max(max_candidates) if max_candidates else None,
        rate_type=text_info.rate_type,
        benchmark=bm or text_info.benchmark,
        spread_pct=spread or text_info.spread_pct,
        effective_date=eff_date or text_info.effective_date,
        slabs=slabs[:20],
        concessions=text_info.category_concessions,
        women_concession_pct=text_info.women_concession_pct,
        raw_text=text_info.raw_text or (" | ".join(f"{s['tier']}: {s['min_rate_pct']}%" for s in slabs[:4]) or None),
        source_url=canon_url,
        processing_fees=proc_fee,
        documentation_charges=charges.documentation_charges,
        penal_charges=charges.penal_charges,
        prepayment_rules=ten.prepayment_rules,
        foreclosure_charges=ten.foreclosure_charges,
        min_amount_inr=entry_min_amt,
        max_amount_inr=entry_max_amt,
        min_tenure_months=entry_min_ten,
        max_tenure_months=entry_max_ten,
        gst_applicable=charges.gst_applicable,
        gst_note=charges.gst_note,
    )
    if entry.min_rate_pct is None and not entry.processing_fees and not entry.slabs and not repo_pct and not m1 and not m3:
        return None, repo_pct, m1, m3
    return entry, repo_pct, m1, m3


def _extract_axis_sections(container: Tag, base_url: str) -> Tuple[Dict[str, List[str]], List[str], List[Dict[str, str]], List[str]]:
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
            if is_axis_boilerplate_url(full):
                continue
            if full.lower().split("?")[0].endswith(".pdf"):
                if full not in pdf_links:
                    pdf_links.append(full)
                continue
            if is_apply_bucket or any(k in label for k in ("apply now", "apply online", "get started", "instant apply")) or any(
                h in full.lower() for h in ("application.axis.bank.in", "application.axisbank.com", "digital.axis.bank.in", "digital.axisbank.com", "jansamarth.in", "pmvidyalaxmi.co.in")
            ):
                ok, reason = validate_axis_application_url(full)
                if ok:
                    clean_apply = axis_canonicalize_url(full)
                    if clean_apply and clean_apply not in valid_apply_links:
                        valid_apply_links.append(clean_apply)
                elif reason and reason != "irrelevant_utility_link":
                    invalid_apply_links.append({"url": full, "reason": reason})

    _collect_links(container)

    # Key-value tables
    for table in container.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                k = cells[0].lower().rstrip(":")
                row_txt = f"{cells[0]}: {' | '.join(cells[1:])}"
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

    # Heading-based slicing (Sitefinity uses clean h2/h3 sections)
    for h in container.find_all(["h2", "h3"]):
        title_low = _clean_text(h.get_text(" ")).lower().rstrip(":")
        bucket = next((v for k, v in AXIS_TAB_ALIASES.items() if k in title_low), None)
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
        cleaned = _clean_axis_lines(collected)
        if cleaned:
            sections.setdefault(bucket, []).extend(cleaned)

    return sections, valid_apply_links, invalid_apply_links, pdf_links


def _extract_axis_title(soup: BeautifulSoup, container: Tag, fallback_title: Optional[str], url: str) -> str:
    bad_h1 = (
        "access denied", "documents checklist", "frequently asked", "terms and conditions",
        "emi calculator", "eligibility criteria", "how to apply", "why choose us", "key features",
    )
    for sel in ("h1",):
        for h in (container.select(sel) or soup.select(sel)):
            title = _clean_text(h.get_text(" "))
            if title and 3 <= len(title) <= 140 and not any(b in title.lower() for b in bad_h1):
                # Strip date suffix like "(Dec 2026)"
                title = re.sub(r"\s*\((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2}\)\s*$", "", title, flags=re.I)
                return title.strip()
    if soup.title and soup.title.string:
        raw = _clean_text(soup.title.string)
        raw = re.split(r"\s*[|–—]\s*Axis", raw, maxsplit=1, flags=re.I)[0]
        raw = re.split(r"\s*-\s*(?:Apply|Check)\b", raw, maxsplit=1, flags=re.I)[0]
        if raw:
            return raw[:140]
    if fallback_title:
        return fallback_title
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return slug.replace("-", " ").title() or "Axis Bank Loan"


def parse_axis_product_html(
    html: str,
    url: str,
    categories: List[str],
    verified_at: str,
    *,
    is_js_rendered: bool = False,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    if not html or is_axis_waf_or_captcha(html):
        return None
    canon_url = axis_canonicalize_url(url)
    path = urlparse(canon_url).path.rstrip("/")
    if not path or path in AXIS_CATEGORY_HUB_PATHS or is_axis_boilerplate_url(canon_url):
        return None

    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    container = _strip_axis_chrome(soup)
    all_lines = _clean_axis_lines(_extract_lines_from_node(container))
    full_text = " ".join(all_lines)
    if len(full_text) < 40:
        return None

    loan_name = _extract_axis_title(soup, container, fallback_title, canon_url)
    if re.search(r"page not found|404|access denied", loan_name, re.I):
        return None

    sections, valid_apply_links, invalid_apply_links, pdf_links = _extract_axis_sections(container, canon_url)
    purpose_lines = sections.get("purpose", [])
    feature_lines = sections.get("features", [])
    elig_lines = _clean_axis_lines(sections.get("eligibility", []))
    doc_lines = _clean_axis_lines(sections.get("documents", []))
    benefit_lines = _clean_axis_lines(sections.get("benefits", []))
    rate_lines = _clean_axis_lines(sections.get("interest_rates", []))
    fee_lines = _clean_axis_lines(sections.get("fees", []))
    repay_lines = _clean_axis_lines(sections.get("repayment", []))
    quantum_lines = _clean_axis_lines(sections.get("quantum", []))
    apply_lines = _clean_axis_lines(sections.get("apply_online", []))
    collateral_lines = _clean_axis_lines(sections.get("collateral", []))

    desc_source = purpose_lines or feature_lines or all_lines[:5]
    description = " ".join(desc_source[:3])[:650] if desc_source else None
    loan_purpose = " ".join(purpose_lines[:2])[:400] if purpose_lines else None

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

    loan_amount = _parse_axis_loan_amount(quantum_lines + feature_lines + all_lines)
    interest_rate = _parse_axis_interest_rate_info(" ".join(rate_lines) if rate_lines else full_text[:5000])
    repayment_tenure = _parse_axis_repayment(repay_lines + feature_lines + all_lines)
    processing_fees, charges = _parse_axis_charges(fee_lines + all_lines, full_text)
    collateral_info = _extract_collateral_info(collateral_lines + feature_lines + elig_lines)
    special_features = _extract_special_features(
        benefit_lines, feature_lines, elig_lines, rate_lines,
        sections.get("terms", []), sections.get("faqs", []),
    )
    docs_breakdown = _categorize_documents(doc_lines)

    is_credit_card = "credit card" in loan_name.lower() and "loan on credit card" not in loan_name.lower()
    if valid_apply_links:
        app_status = "online_application_available"
    elif re.search(r"visit\s+(?:your\s+)?nearest\s+(?:axis\s+)?branch|apply\s+at\s+(?:the\s+)?branch", full_text, re.I):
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
        product_id=f"axis-{slug_digest}",
        bank=AXIS_BANK_ID,
        bank_name=AXIS_BANK_NAME,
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


def parse_axis_product_pdf(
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
    canon_url = axis_canonicalize_url(url)
    lines = _clean_axis_lines(re.split(r"(?<=[.!?])\s+|\n+", text))
    title = fallback_title or urlparse(canon_url).path.rsplit("/", 1)[-1].replace(".pdf", "").replace("-", " ").title()
    primary_cat = categories[0] if categories else "business"
    pdf_digest = hashlib.sha1(canon_url.encode("utf-8")).hexdigest()[:10]
    proc_fee, charges = _parse_axis_charges(lines, text)
    ir = _parse_axis_interest_rate_info(text)
    amt = _parse_axis_loan_amount(lines)
    ten = _parse_axis_repayment(lines)
    eff_date = parse_pdf_effective_date(text) or _extract_effective_date(text)
    elig_lines = [ln for ln in lines if re.search(r"eligib|applicant|cibil|credit score|salaried|borrower", ln, re.I)][:8]
    doc_lines = [ln for ln in lines if re.search(r"kyc|aadhaar|pan\b|salary slip|itr|document|statement|title deed", ln, re.I)][:10]
    rec = LoanProductRecord(
        product_id=f"axis-pdf-{pdf_digest}",
        bank=AXIS_BANK_ID,
        bank_name=AXIS_BANK_NAME,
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


def merge_axis_subpage_into_product(
    record: LoanProductRecord,
    html: str,
    subpage_url: str,
    all_conflicts: Optional[List[Dict[str, Any]]] = None,
) -> None:
    if not html or is_axis_waf_or_captcha(html):
        return
    canon = axis_canonicalize_url(subpage_url)
    low_u = canon.lower()
    if canon not in record.source_urls:
        record.source_urls.append(canon)
    if any(k in low_u for k in ("interest-rate", "fees-and-charges")):
        entry, _, _, _ = parse_axis_rate_page_html(html, canon, "subpage")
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
                record.interest_rate.min_rate_pct = entry.min_rate_pct
                if entry.max_rate_pct is not None:
                    record.interest_rate.max_rate_pct = entry.max_rate_pct
                record.field_sources["interest_rate"] = canon
            if entry.benchmark and not record.interest_rate.benchmark:
                record.interest_rate.benchmark = entry.benchmark
            if entry.spread_pct and not record.interest_rate.spread_pct:
                record.interest_rate.spread_pct = entry.spread_pct
            if entry.effective_date:
                record.interest_rate.effective_date = entry.effective_date
                record.published_effective_date = entry.effective_date
            if entry.slabs and not record.interest_rate.rate_slabs:
                record.interest_rate.rate_slabs = entry.slabs
            if entry.processing_fees:
                record.processing_fees = record.processing_fees or entry.processing_fees
                record.charges.processing_fees = record.charges.processing_fees or entry.processing_fees
                record.field_sources.setdefault("processing_fees", canon)
            if entry.documentation_charges and not record.charges.documentation_charges:
                record.charges.documentation_charges = entry.documentation_charges
            if entry.penal_charges and not record.charges.penal_charges:
                record.charges.penal_charges = entry.penal_charges
            if entry.prepayment_rules and not record.repayment_tenure.prepayment_rules:
                record.repayment_tenure.prepayment_rules = entry.prepayment_rules
            if entry.foreclosure_charges and not record.repayment_tenure.foreclosure_charges:
                record.repayment_tenure.foreclosure_charges = entry.foreclosure_charges
            if entry.min_amount_inr is not None and record.loan_amount.min_amount_inr is None:
                record.loan_amount.min_amount_inr = entry.min_amount_inr
            if entry.max_amount_inr is not None and record.loan_amount.max_amount_inr is None:
                record.loan_amount.max_amount_inr = entry.max_amount_inr
            if entry.min_tenure_months is not None and record.repayment_tenure.min_months is None:
                record.repayment_tenure.min_months = entry.min_tenure_months
            if entry.max_tenure_months is not None and record.repayment_tenure.max_months is None:
                record.repayment_tenure.max_months = entry.max_tenure_months
            if entry.gst_applicable:
                record.charges.gst_applicable = True
                record.charges.gst_note = record.charges.gst_note or entry.gst_note


def enrich_axis_product(
    record: LoanProductRecord,
    registry: AxisRateAndChargeRegistry,
    all_conflicts: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Enrich product from authoritative Axis rate-page registry without fabricating missing values."""
    entry = registry.match_for_product(record)
    if not entry:
        return
    if entry.min_rate_pct is not None and "credit card" not in record.loan_name.lower():
        if record.interest_rate.min_rate_pct is not None:
            conflict = record_rate_conflict_if_any(
                record=record,
                page_min=record.interest_rate.min_rate_pct,
                page_max=record.interest_rate.max_rate_pct,
                table_min=entry.min_rate_pct,
                table_max=entry.max_rate_pct,
                table_source_url=entry.source_url or "",
                table_eff_date=entry.effective_date,
            )
            if conflict and all_conflicts is not None:
                all_conflicts.append(conflict)
        # Prefer official dedicated rate page for core products when product page has missing or noisier range
        if record.interest_rate.min_rate_pct is None or (entry.source_url and entry.product_key in ("home_loan_rates", "personal_loan_rates", "car_loan_rates", "used_car_loan_rates", "two_wheeler_loan_rates", "education_loan_rates", "gold_loan_rates", "lap_rates", "las_rates")):
            record.interest_rate.min_rate_pct = entry.min_rate_pct
            record.interest_rate.max_rate_pct = entry.max_rate_pct
            if entry.source_url:
                record.field_sources["interest_rate"] = entry.source_url
                if entry.source_url not in record.source_urls:
                    record.source_urls.append(entry.source_url)
    if entry.benchmark and not record.interest_rate.benchmark:
        record.interest_rate.benchmark = entry.benchmark
    if entry.spread_pct and not record.interest_rate.spread_pct:
        record.interest_rate.spread_pct = entry.spread_pct
    if entry.rate_type and not record.interest_rate.rate_type:
        record.interest_rate.rate_type = entry.rate_type
    if entry.effective_date and not record.published_effective_date:
        record.published_effective_date = entry.effective_date
    if entry.slabs and not record.interest_rate.rate_slabs:
        record.interest_rate.rate_slabs = entry.slabs
    if entry.processing_fees and not record.processing_fees:
        record.processing_fees = entry.processing_fees
        record.charges.processing_fees = entry.processing_fees
        if entry.source_url:
            record.field_sources["processing_fees"] = entry.source_url
    if entry.documentation_charges and not record.charges.documentation_charges:
        record.charges.documentation_charges = entry.documentation_charges
    if entry.penal_charges and not record.charges.penal_charges:
        record.charges.penal_charges = entry.penal_charges
    if entry.prepayment_rules and not record.repayment_tenure.prepayment_rules:
        record.repayment_tenure.prepayment_rules = entry.prepayment_rules
    if entry.foreclosure_charges and not record.repayment_tenure.foreclosure_charges:
        record.repayment_tenure.foreclosure_charges = entry.foreclosure_charges
    if entry.min_amount_inr is not None and record.loan_amount.min_amount_inr is None:
        record.loan_amount.min_amount_inr = entry.min_amount_inr
    if entry.max_amount_inr is not None and record.loan_amount.max_amount_inr is None:
        record.loan_amount.max_amount_inr = entry.max_amount_inr
    if entry.min_tenure_months is not None and record.repayment_tenure.min_months is None:
        record.repayment_tenure.min_months = entry.min_tenure_months
    if entry.max_tenure_months is not None and record.repayment_tenure.max_months is None:
        record.repayment_tenure.max_months = entry.max_tenure_months
    if entry.gst_applicable:
        record.charges.gst_applicable = True
        record.charges.gst_note = record.charges.gst_note or entry.gst_note
    record.compute_missing_fields()
