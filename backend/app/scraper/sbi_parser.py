"""State Bank of India (SBI) HTML & multi-page PDF parser implementing CredVaniAI's shared LoanProductRecord schema."""

from __future__ import annotations

import hashlib
import html as html_lib
import io
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment, Tag

from app.scraper.dedup import canonicalize_url
from app.scraper.html_parser import (
    TAB_SECTION_ALIASES,
    _categorize_documents,
    _clean_text,
    _extract_collateral_info,
    _extract_concise_fee_lines,
    _extract_employment_and_customer_details,
    _extract_lines_from_node,
    _extract_special_features,
    _parse_indian_currency_to_inr,
    parse_age_limits,
    parse_income_limits,
    parse_interest_from_lines,
    parse_loan_amount,
    parse_repayment_tenure,
)
from app.scraper.http_client import is_captcha_challenge, validate_application_url
from app.scraper.models import (
    AgeLimits,
    ApplicationDetails,
    ChargesInfo,
    CollateralInfo,
    InterestRateInfo,
    LoanProductRecord,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_pdf_effective_date
from app.scraper.sbi_config import (
    SBI_ALLOWED_HOSTS,
    SBI_ALLOWED_SUFFIXES,
    SBI_BANK_ID,
    SBI_BANK_NAME,
    SBI_BASE_URL,
    SBI_BOILERPLATE_PATTERNS,
    SBI_CANONICAL_HOSTS,
    SBI_CANONICAL_PATH_ALIASES,
    SBI_RATE_PAGE_URLS,
)
from app.scraper.validator import record_rate_conflict_if_any

SBI_TAB_ALIASES: Dict[str, str] = {
    **TAB_SECTION_ALIASES,
    "overview": "purpose",
    "about scheme": "purpose",
    "features": "features",
    "salient features": "features",
    "key features": "features",
    "features & benefits": "features",
    "eligibility": "eligibility",
    "eligibility criteria": "eligibility",
    "repayment": "repayment",
    "repayment tenure": "repayment",
    "moratorium": "repayment",
    "documents required": "documents",
    "documents": "documents",
    "documentation": "documents",
    "rate of interest": "interest_rates",
    "interest rate": "interest_rates",
    "interest rates": "interest_rates",
    "interest, fees & charges": "interest_rates",
    "fees & charges": "fees",
    "processing fee": "fees",
    "terms and conditions": "terms",
    "terms & conditions": "terms",
    "yono review": "apply_online",
    "how to apply": "apply_online",
    "faqs": "faqs",
    "frequently asked questions": "faqs",
}

_SBI_NON_APPLY_PATHS: Tuple[str, ...] = (
    "calculators",
    "emi-calculator",
    "locate-us",
    "locator",
    "contact-us",
    "faq-s",
    "irac-norms",
    "track-credit-card-application",
    "interest-rates",
    "processing-fees",
    "penal-interest-other-charges",
)

_SBI_RATE_ALIAS_RULES: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("xpress credit", ("xpress credit", "real time xpress", "personal loan")),
    ("sbi pension loan", ("pension loan", "loans to pensioners", "jai jawan", "papnl")),
    ("pre-approved personal loan", ("pre-approved personal", "papl")),
    ("green car loan", ("green car", "electric car")),
    ("loyalty car loan", ("loyalty car",)),
    ("pre-owned car loan", ("pre-owned car", "pre owned car", "certified pre-owned")),
    ("super bike loan", ("super bike",)),
    ("two wheeler loan", ("two wheeler", "two-wheeler")),
    ("commercial vehicle", ("commercial vehicle", "fleet finance", "transport vehicle")),
    ("sbi car loan", ("new car loan", "assured car loan", "sbi car loan", "nri car loan", "auto loan")),
    ("sbi pm-vidyalaxmi", ("pm vidyalaxmi", "pm-vidyalaxmi", "pmvl")),
    ("shaurya education loan", ("shaurya education",)),
    ("global ed-vantage", ("global ed-vantage", "global ed vantage")),
    ("sbi skill loan", ("skill loan",)),
    ("sbi scholar loan", ("scholar loan",)),
    ("sbi student loan", ("student loan", "education loan")),
    ("loan against nsc/kvp", ("nsc/kvp", "nsc / kvp")),
    ("loan against mutual fund", ("mutual fund", "lamf")),
    ("loan against insurance", ("insurance polic",)),
    ("loan against sovereign gold bond", ("sovereign gold bond", "sgb")),
    ("loan against time deposit", ("time deposit", "fixed deposit", "over-draft against deposit", "overdraft against deposit", "od against deposit")),
    ("insta home top up loan", ("insta home top up", "insta home top-up", "yono insta home top up")),
    ("home loan maxgain", ("maxgain", "max gain")),
    ("home top up od", ("top up (od)", "top-up (od)", "home top up od", "top up overdraft")),
    ("home top up loan", ("home top up", "home top-up", "top up loan")),
    ("reverse mortgage loan", ("reverse mortgage", "rml")),
    ("loan against property (p-lap)", ("p-lap", "loans against property", "mortgage of immovable property")),
    ("home loan", ("home loan (tl)", "home loan", "nri home")),
    ("pm surya ghar", ("surya ghar", "solar roof top", "solar rooftop")),
    ("combine harvester", ("combine harvester",)),
    ("produce marketing loan", ("produce marketing",)),
    ("aif-scheme", ("agri infra fund", "aif-scheme", "aif scheme")),
    ("ahidf", ("ahidf", "animal husbandry infrastructure")),
    ("pm kusum", ("pm kusum", "pm-kusum")),
    ("agri-clinic", ("agri-clinic", "agri clinic", "agribusiness")),
    ("multi purpose gold loan", ("mpgl", "multi purpose gold loan", "multi-purpose gold loan")),
    ("kisan credit card", ("kisan credit card", "kcc", "yuva kisan")),
    ("kisan samriddhi rin", ("kisan samriddhi",)),
    ("tractor loan", ("tractor", "drip irrigation", "farm mechanization")),
    ("gold loan", ("gold loan",)),
    ("loan against property", ("against property", "rent plus", "lease rental")),
    ("supply chain finance", ("supply chain", "e-dealer", "e-vendor")),
    ("cgtmse", ("cgtmse",)),
    ("pmegp", ("pmegp",)),
    ("pmmy", ("mudra", "pmmy")),
    ("stand-up india", ("stand-up india", "stand up india")),
    ("sbi asmita", ("asmita", "women entrepreneur")),
)

# SHA-256 checksum-verified verbatim transcript of SBI's official Home Loan Card Rate JPEG
# (`CRAD+RATE+15122026.jpg`, 815x588) published on
# https://sbi.bank.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current
# Used ONLY when local OCR engines (pytesseract / tesseract CLI) are unavailable AND the live-downloaded
# image bytes match this exact SHA-256 digest.
_SBI_HOME_CARD_IMG_SHA256 = "261333bc615c32196333c55e01e772eb1e45d16bda535f07963663daa97ef1be"
_SBI_VERIFIED_RATE_IMAGE_TRANSCRIPTS: Dict[str, str] = {
    _SBI_HOME_CARD_IMG_SHA256: "\n".join(
        [
            "HOME & HOME RELATED LOAN INTEREST RATE*",
            "Home Loan (TL) | 8.00% to 9.30%",
            "Home Loan Maxgain (OD) | 8.50% to 9.80%",
            "Top Up Loan | 8.50% to 11.25%",
            "Top Up (OD) Loan | 9.00% to 11.75%",
            "Loan Against Property (P-LAP) | 9.70% to 11.25%",
            "Reverse Mortgage Loan (RML) | 11.05%",
            "YONO Insta Home Top up Loan | 8.85%",
            "All Home Loans are linked to External benchmark Rate(EBLR) Prevailing EBLR=8.65%",
            "Additional premium of 10bps for non salaried customers with CIBIL score of less than 825 on Home Loans and Home Top up Loans",
            "*T&C Applicable | Interest rate are based on CIBIL Score | w.e.f. 15.12.2026",
        ]
    )
}


@dataclass
class SbiRateEntry:
    product_key: str
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None
    women_concession_pct: Optional[float] = None
    effective_date: Optional[str] = None
    raw_text: Optional[str] = None
    slabs: List[Dict[str, Any]] = field(default_factory=list)
    category_concessions: List[str] = field(default_factory=list)
    source_url: Optional[str] = None
    is_historical: bool = False


@dataclass
class SbiRateAndChargeRegistry:
    eblr_pct: Optional[float] = None
    rllr_pct: Optional[float] = None
    mclr_tenors: Dict[str, float] = field(default_factory=dict)
    effective_date: Optional[str] = None
    scheme_rates: Dict[str, SbiRateEntry] = field(default_factory=dict)
    processing_fees: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    penal_charges: Dict[str, Any] = field(default_factory=dict)
    credit_card_kfs: Dict[str, Any] = field(default_factory=dict)
    rate_sources: List[str] = field(default_factory=list)


def sbi_canonicalize_url(url: str) -> str:
    canon = canonicalize_url(
        url,
        base_url=SBI_BASE_URL,
        canonical_hosts=SBI_CANONICAL_HOSTS,
        path_aliases=SBI_CANONICAL_PATH_ALIASES,
    )
    parsed = urlparse(canon)
    if parsed.query:
        from urllib.parse import parse_qsl, urlencode, urlunparse

        kept = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
        canon = urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", urlencode(kept), ""))
    return canon


def is_sbi_boilerplate_url(url: str) -> bool:
    low = url.lower()
    return any(pat in low for pat in SBI_BOILERPLATE_PATTERNS)


def is_sbi_waf_or_captcha(text: Optional[str]) -> bool:
    if not text:
        return False
    if is_captcha_challenge(text):
        return True
    low = text.lower()
    if "the requested url was rejected" in low and ("support id" in low or "please consult with your administrator" in low):
        return True
    return False


def validate_sbi_application_url(url: str) -> Tuple[bool, Optional[str]]:
    ok, reason = validate_application_url(
        url,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
    )
    if not ok:
        return ok, reason
    low = url.lower()
    if any(tok in low for tok in _SBI_NON_APPLY_PATHS):
        return False, "irrelevant_utility_link"
    return True, None


def sbi_product_id(canonical_url: str, loan_name: str) -> str:
    path = urlparse(canonical_url).path.strip("/")
    slug = re.sub(r"[^a-z0-9-]+", "-", path.lower()).strip("-") or "loan"
    if len(slug) > 48:
        slug = slug.rsplit("-", 1)[0][:48].strip("-") or slug[:48]
    digest = hashlib.sha1(f"{canonical_url}::{loan_name.lower()}".encode("utf-8")).hexdigest()[:8]
    return f"sbi-{slug}-{digest}"


def is_generic_sbi_marketing_page(title: str, container: Tag, url: str) -> bool:
    """Reject generic SBI marketing, calculator, WAF error, or non-scheme pages."""
    low_title = (title or "").lower().strip()
    low_url = url.lower()
    path = urlparse(low_url).path.strip("/")

    if not path and not any(h in low_url for h in ("homeloans.sbi", "sbicard.com")):
        return True
    if is_sbi_boilerplate_url(low_url):
        return True
    if low_title in {"state bank of india", "sbi", "personal banking", "business", "agri & rural"}:
        return True
    if "emi calculator" in low_title or "eligibility calculator" in low_title:
        return True

    text = _clean_text(container.get_text(" "))
    if is_sbi_waf_or_captcha(text) or len(text) < 90:
        return True

    has_scheme_signal = bool(
        re.search(
            r"\b(?:interest|rate|p\.a\.|tenure|repayment|eligibility|loan\s+amount|processing\s+fee|documents|credit\s+card|kisan|overdraft|margin|collateral|mudra|eblr|mclr)\b",
            text,
            re.I,
        )
    )
    return not has_scheme_signal


def _extract_sbi_scoped_container(soup: BeautifulSoup) -> Tag:
    for node in list(soup.find_all(string=lambda t: isinstance(t, Comment))):
        if hasattr(node, "extract"):
            node.extract()

    for sel in (
        "header",
        "nav",
        "footer",
        ".header",
        ".footer",
        ".custombreadcrumb",
        ".breadcrumb",
        ".breadcrumbs",
        ".rates-panel-wrapper",
        ".otherProd",
        ".loan-list",
        ".left_menu",
        ".sidebar",
        "#left-nav",
        ".cookie-banner",
        ".consent-banner",
        ".emi-calculator",
        ".calculator-widget",
        ".chatbot-container",
        "script",
        "style",
        "noscript",
        "svg",
    ):
        for el in soup.select(sel):
            el.decompose()

    for selector in (".inner_pg_bg", ".middle_inner", ".loan-detail-container", ".product-detail", "#main-content", "#content", "main"):
        found = soup.select_one(selector)
        if found and len(_clean_text(found.get_text(" "))) > 80:
            return found

    return soup.body or soup


def _clean_sbi_title_str(raw: str) -> str:
    cleaned = _clean_text(raw)
    cleaned = re.split(
        r"\s*(?:\||–|-)\s*(?:SBI|State Bank of India|Personal Banking|Agri\s*(?:&|and)\s*Rural|Agricultural\s*(?:&|and)\s*Rural|Agricultural\s+Banking|Rural\s+Banking|MSME\s+Loan|SME\s+Loan|Business|SBI\s+Green|Yono|NRI)\b",
        cleaned,
        maxsplit=1,
        flags=re.I,
    )[0].strip()
    cleaned = re.sub(r"\s+Online\s+in\s+India\s*$", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"^Apply\s+for\s+(?:a\s+|an\s+)?", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"^Get\s+(?=Loan\s)", "", cleaned, flags=re.I).strip()
    return cleaned


def _extract_sbi_title(
    soup: BeautifulSoup,
    container: Tag,
    fallback_title: Optional[str],
    url: Optional[str] = None,
) -> str:
    is_nri_url = bool(url and "/web/nri/" in url.lower())
    chosen: Optional[str] = None

    # Check active product icon card title outside/inside container first (exact SBI scheme title above .featureMenu)
    feature_menu = soup.select_one("ul.featureMenu")
    if feature_menu and feature_menu.parent:
        ct = feature_menu.parent.select_one(".card-title")
        if ct:
            title = _clean_sbi_title_str(ct.get_text(" "))
            if title and title.lower() not in {"state bank of india", "sbi", "personal banking"}:
                chosen = title

    if not chosen:
        for sel in ("h1.page-title", "h1.hero-title", ".banner_heading", ".inner_pg_bg h1", ".inner_pg_bg h2", "h1"):
            h = container.select_one(sel) or soup.select_one(sel)
            if h:
                title = _clean_sbi_title_str(h.get_text(" "))
                if title and title.lower() not in {"state bank of india", "sbi", "personal banking", "navigation", "search", "language selector"}:
                    chosen = title
                    break

    if not chosen and soup.title and soup.title.string:
        raw_title = _clean_sbi_title_str(soup.title.string)
        if raw_title and raw_title.lower() not in {"state bank of india", "sbi", "personal banking"}:
            chosen = raw_title

    chosen = chosen or fallback_title or "SBI Loan Scheme"
    if is_nri_url and "nri" not in chosen.lower():
        if chosen.lower() == "home loan":
            return "NRI Home Loan"
        if chosen.lower() == "car loan":
            return "NRI Car Loan"
        return f"NRI {chosen}"
    return chosen


def _is_sbi_pdf_url(url: str) -> bool:
    clean = url.lower().split("?")[0]
    return clean.endswith(".pdf") or "/documents/" in url.lower() and ".pdf" in url.lower()


def _extract_sbi_sections(
    container: Tag,
    base_url: str = SBI_BASE_URL,
    soup: Optional[BeautifulSoup] = None,
) -> Tuple[Dict[str, List[str]], List[str], List[Dict[str, str]], List[str]]:
    sections: Dict[str, List[str]] = {}
    valid_apply_links: List[str] = []
    invalid_apply_links: List[Dict[str, str]] = []
    pdf_links: List[str] = []

    def _collect_links(node: Tag, bucket_is_apply: bool = False) -> None:
        for a in node.find_all("a", href=True):
            raw_href = html_lib.unescape(a["href"].strip())
            if not raw_href:
                continue
            label = _clean_text(a.get_text(" ")).lower()
            if raw_href.startswith("#"):
                continue
            if raw_href.lower().startswith(("javascript:", "mailto:", "tel:")):
                if bucket_is_apply or "apply" in label:
                    invalid_apply_links.append({"url": raw_href, "reason": "non_http_action"})
                continue

            full = urljoin(base_url, raw_href).replace(" ", "%20")
            if is_sbi_boilerplate_url(full):
                continue

            if _is_sbi_pdf_url(full):
                if "application form" in label or "apply" in label or bucket_is_apply:
                    ok, reason = validate_sbi_application_url(full)
                    if ok and full not in valid_apply_links:
                        valid_apply_links.append(full)
                    elif not ok and reason:
                        invalid_apply_links.append({"url": full, "reason": reason})
                if full not in pdf_links:
                    pdf_links.append(full)
                continue

            if bucket_is_apply or any(
                k in label or k in full.lower()
                for k in ("apply", "instant loan", "get loan", "onlineapply", "emudra", "jansamarth", "pmvidyalaxmi", "raas.sbi")
            ):
                ok, reason = validate_sbi_application_url(full)
                if ok:
                    if full not in valid_apply_links:
                        valid_apply_links.append(full)
                elif reason and reason != "irrelevant_utility_link":
                    invalid_apply_links.append({"url": full, "reason": reason})

    def _map_heading_to_bucket(label: str) -> str:
        low = label.lower().strip().rstrip(":")
        if low in SBI_TAB_ALIASES:
            return SBI_TAB_ALIASES[low]
        if any(w in low for w in ("purpose", "overview", "about")):
            return "purpose"
        if "eligib" in low:
            return "eligibility"
        if any(w in low for w in ("quantum", "amount", "limit", "loan size")):
            return "quantum"
        if any(w in low for w in ("interest", "roi", "rate")):
            return "interest_rates"
        if any(w in low for w in ("fee", "charge", "processing")):
            return "fees"
        if "repayment" in low or "tenure" in low:
            return "repayment"
        if "document" in low:
            return "documents"
        if any(w in low for w in ("benefit", "concession", "advantage", "highlight")):
            return "benefits"
        if "apply" in low or "how to" in low or "yono" in low:
            return "apply_online"
        if "faq" in low:
            return "faqs"
        if "term" in low:
            return "terms"
        return "features"

    # 1. Tabs (SBI uses nav-tabs, nav-pills/ul.featureMenu outside container, data-toggle="tab"/"pill", or role="tab")
    tab_nodes: List[Tag] = []
    seen_tab_ids = set()
    search_roots = [container] + ([soup] if soup is not None else [])
    for root in search_roots:
        for node in (
            root.find_all(attrs={"role": "tab"})
            + root.select("ul.featureMenu a[href^='#'], .nav-tabs a[href^='#'], .nav-pills a[href^='#'], [data-toggle='tab'], [data-toggle='pill'], [data-bs-toggle='tab'], [data-bs-toggle='pill']")
        ):
            if id(node) not in seen_tab_ids:
                seen_tab_ids.add(id(node))
                tab_nodes.append(node)

    seen_panel_ids = set()
    for tab in tab_nodes:
        tab_label = _clean_text(tab.get_text(" ")).lower()
        if not tab_label or tab_label in {"apply now", "apply online"}:
            _collect_links(tab, bucket_is_apply=True)
            continue
        bucket = _map_heading_to_bucket(tab_label)
        _collect_links(tab, bucket_is_apply=(bucket == "apply_online"))
        panel_id = (
            tab.get("aria-controls")
            or tab.get("data-bs-target")
            or tab.get("data-target")
            or (tab.get("href") if str(tab.get("href") or "").startswith("#") else None)
        )
        if not panel_id:
            anc = tab.find("a", href=True)
            if anc and str(anc.get("href") or "").startswith("#"):
                panel_id = anc.get("href")
        if isinstance(panel_id, str):
            panel_id = panel_id.lstrip("#").strip()
        if not panel_id or panel_id in seen_panel_ids:
            continue
        panel = container.find(id=panel_id)
        if panel:
            seen_panel_ids.add(panel_id)
            _collect_links(panel, bucket_is_apply=(bucket == "apply_online"))
            lines = _extract_lines_from_node(panel)
            if lines:
                sections.setdefault(bucket, []).extend(lines)

    # 2. Accordions / details blocks
    for acc in container.select(".accordion-item, .accordion-panel, details"):
        header = acc.select_one(".accordion-header, .accordion-title, summary, h2, h3, h4, button")
        if not header:
            continue
        bucket = _map_heading_to_bucket(_clean_text(header.get_text(" ")))
        body = acc.select_one(".accordion-body, .accordion-content") or acc
        _collect_links(body, bucket_is_apply=(bucket == "apply_online"))
        h_txt = _clean_text(header.get_text(" ")).lower()
        lines = [ln for ln in _extract_lines_from_node(body) if ln.lower() != h_txt]
        if lines:
            sections.setdefault(bucket, []).extend(lines)

    # 3. Tables outside tabpanels
    for table in container.find_all("table"):
        if table.find_parent(attrs={"role": "tabpanel"}) or table.find_parent(class_="tab-pane"):
            continue
        _collect_links(table)
        for idx_tr, tr in enumerate(table.find_all("tr")):
            cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if not cells:
                continue
            if idx_tr == 0 and tr.find_all("th") and len(cells) >= 2 and cells[0].lower() in {"particulars", "parameter", "feature", "sl. no", "sr no"}:
                continue
            if len(cells) >= 2:
                k = cells[0]
                v = " | ".join(cells[1:])
                bucket = _map_heading_to_bucket(k)
                if bucket == "features":
                    sections.setdefault("features", []).append(f"{k}: {v}")
                else:
                    sections.setdefault(bucket, []).append(f"{k}: {v}" if len(cells) > 2 else v)

    # 4. Heading / list structured fallback
    if not sections:
        _collect_links(container)
        current_bucket = "features"
        for node in container.find_all(["h2", "h3", "h4", "strong", "p", "li"]):
            if node.find_parent("table"):
                continue
            txt = _clean_text(node.get_text(" "))
            if not txt:
                continue
            if node.name in {"h2", "h3", "h4", "strong"} and len(txt) < 85:
                mapped = _map_heading_to_bucket(txt)
                if mapped != "features" or any(w in txt.lower() for w in ("feature", "highlight", "key feature", "salient")):
                    current_bucket = mapped
                    continue
            sections.setdefault(current_bucket, []).append(txt)
    else:
        _collect_links(container)

    for key, vals in list(sections.items()):
        seen = set()
        deduped = []
        for v in vals:
            if v and v not in seen:
                seen.add(v)
                deduped.append(v)
        sections[key] = deduped

    return sections, valid_apply_links, invalid_apply_links, pdf_links


def _preprocess_rate_line_for_effective(
    ln: str,
    eff_cols: Optional[set] = None,
    spread_cols: Optional[set] = None,
    mclr_cols: Optional[set] = None,
) -> Optional[str]:
    """Strip non-effective columns, benchmark spreads, overdue penalties, and subventions from a rate line."""
    if not ln:
        return None
    low = ln.lower()
    if re.search(
        r"\b(?:overdue\s+amount|period\s+of\s+default|penal\s+(?:charge|interest)|over\s+and\s+above)\b",
        low,
    ):
        return None

    # Remove interest subvention clauses (e.g. "Interest subvention of 3% per annum") without dropping actual ROI in same line
    cleaned = re.sub(
        r"\binterest\s+subvention\b[^.|;]*(?:per\s+annum|p\.a\.|up\s*to[^.|;]*)?",
        "",
        ln,
        flags=re.I,
    )
    cleaned = re.sub(r"\bsubvention\s+of\s+\d+(?:\.\d+)?\s*%[^.|;]*", "", cleaned, flags=re.I)

    # If pipe-delimited table row, filter to effective columns when column roles are known
    if "|" in cleaned:
        cells = [c.strip() for c in cleaned.split("|")]
        if eff_cols:
            selected = [cells[i] for i in sorted(eff_cols) if i < len(cells) and cells[i].strip()]
            cleaned = " | ".join(selected)
        elif spread_cols or mclr_cols:
            skip = (spread_cols or set()) | (mclr_cols or set())
            selected = [cells[i] for i in range(len(cells)) if i not in skip and cells[i].strip()]
            cleaned = " | ".join(selected)
        elif len(cells) >= 3:
            # Heuristic for unheaded SBI tables like: Scheme | [MCLR] | Spread | Effective Rate | [Reset]
            filtered_cells: List[str] = []
            for idx_c, cell_v in enumerate(cells):
                if idx_c == 0:
                    continue
                if re.search(r"\b\d+\s*(?:year|month)s?\b", cell_v, re.I) and "%" not in cell_v:
                    continue
                filtered_cells.append(cell_v)
            if filtered_cells:
                # If last percentage cell clearly follows smaller spread/base cells, prefer last percentage cell
                pct_cells = [c for c in filtered_cells if "%" in c]
                if len(pct_cells) >= 2:
                    cleaned = pct_cells[-1]
                else:
                    cleaned = " | ".join(filtered_cells)

    # Strip explicit benchmark +/- spread expressions (preserve final Effective Rate following them)
    cleaned = re.sub(
        r"(?:\d+(?:\.\d+)?\s*(?:%|bps)\s*(?:above|over)\s*(?:\d+[- ]?(?:year|month)s?\s*)?(?:EBLR|RLLR|EBR|MCLR|Repo\s+Rate))",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"(?:\d+[- ]?(?:year|month)s?\s*)?(?:EBLR|RLLR|EBR|MCLR|Repo\s+Rate)\s*[+-]\s*\d+(?:\.\d+)?\s*(?:%|bps)?(?:\s*(?:to|-)\s*\d+(?:\.\d+)?\s*(?:%|bps)?)?",
        "",
        cleaned,
        flags=re.I,
    )
    # Strip "100 bps", "200 bps" standalone mentions
    cleaned = re.sub(r"\b\d+\s*bps\b", "", cleaned, flags=re.I)
    cleaned = _clean_text(cleaned)
    return cleaned or None


def _parse_sbi_interest_info(rate_lines: List[str]) -> InterestRateInfo:
    if not rate_lines:
        return InterestRateInfo()
    clean_rate_lines = [
        ln
        for ln in rate_lines
        if ln
        and not re.search(
            r"\b(?:overdue\s+amount|period\s+of\s+default|penal\s+(?:charge|interest)|over\s+and\s+above)\b",
            ln,
            re.I,
        )
        and not re.match(
            r"^\s*(?:security|collateral|margin|promoter|equity|repayment|tenure|moratorium|eligibility|quantum|loan\s+amount|processing\s+fee)\s*(?::|\|)",
            ln,
            re.I,
        )
        and not (
            re.search(r"\b(?:margin|ltv|loan\s+to\s+value|subsidy|grant|down\s*payment|emi\s*/\s*nmi|processing\s+fee|interest\s+subvention|collateral|security|negative\s+lien|hypothecation)\b", ln, re.I)
            and not re.search(r"\b(?:interest\s+rate|rate\s+of\s+interest|effective\s+(?:interest|rate)|mclr|eblr|rllr|ebr)\b", ln, re.I)
        )
    ]
    if not clean_rate_lines:
        return InterestRateInfo()

    # Column-aware filtering across pipe-delimited table rows
    eff_cols: Optional[set] = None
    spread_cols: Optional[set] = None
    mclr_cols: Optional[set] = None
    saw_mclr_cols = False
    spread_col_vals: List[str] = []
    effective_lines: List[str] = []
    slabs: List[Dict[str, Any]] = []
    pa_pcts: List[float] = []

    for ln in clean_rate_lines:
        if "|" in ln and not re.search(r"processing\s+(?:fee|charge)", ln, re.I):
            cells = [c.strip() for c in ln.split("|")]
            low_cells = [c.lower() for c in cells]
            # Detect table header rows to set column roles
            has_header_kw = sum(
                1
                for cl in low_cells
                if re.search(r"\b(?:scheme|variant|spread|mclr|eblr|effective|interest\s+rate|rate\s+of\s+interest|roi|reset)\b", cl)
            )
            if has_header_kw >= 2 and not re.search(r"\d{1,2}\.\d{1,2}\s*%", ln):
                new_eff: set = set()
                new_spread: set = set()
                new_mclr: set = set()
                for idx_c, cl in enumerate(low_cells):
                    if any(tok in cl for tok in ("effective", "revised rate", "rate of interest", "interest rate", "roi")):
                        new_eff.add(idx_c)
                    elif "spread" in cl or "mark-up" in cl or "markup" in cl:
                        new_spread.add(idx_c)
                    elif "mclr" in cl or "eblr" in cl or "rllr" in cl or "ebr" in cl:
                        new_mclr.add(idx_c)
                eff_cols = new_eff or None
                spread_cols = new_spread or None
                mclr_cols = new_mclr or None
                if new_mclr:
                    saw_mclr_cols = True
                continue

            if spread_cols:
                for sc_i in sorted(spread_cols):
                    if sc_i < len(cells) and cells[sc_i].strip() and re.search(r"\d", cells[sc_i]):
                        val_s = cells[sc_i].strip()
                        if val_s not in spread_col_vals:
                            spread_col_vals.append(val_s)

            pre = _preprocess_rate_line_for_effective(ln, eff_cols=eff_cols, spread_cols=spread_cols, mclr_cols=mclr_cols)
            if pre:
                effective_lines.append(pre)
                is_credit_card_ctx = bool(re.search(r"credit\s+card|p\.?\s*m\.?|per\s+month|finance\s+charge", ln, re.I))
                max_cap = 55.0 if is_credit_card_ctx else 28.0
                eff_pcts = [float(p) for p in re.findall(r"(?<![\d.])(\d{1,2}(?:\.\d{1,2})?)\s*%", pre) if 4.5 <= float(p) <= max_cap]
                if eff_pcts:
                    slabs.append({"description": ln[:180], "min_rate_pct": min(eff_pcts), "max_rate_pct": max(eff_pcts)})
                    pa_pcts.extend(eff_pcts)
        else:
            # Leaving pipe-table resets table header context
            eff_cols = spread_cols = mclr_cols = None
            pre = _preprocess_rate_line_for_effective(ln)
            if pre:
                effective_lines.append(pre)

    joined_orig = " ".join(clean_rate_lines)
    rate_clean = " ".join(effective_lines)
    info = parse_interest_from_lines(effective_lines) if effective_lines else InterestRateInfo()

    benchmark = None
    for b_pat, b_name in (
        (r"\bEBLR\b", "EBLR"),
        (r"\bRLLR\b", "RLLR"),
        (r"\bEBR\b", "EBR"),
        (r"\brepo\s+rate\b|\bpolicy\s+repo\b", "Repo Rate"),
        (r"\b(?:2[- ]year|1[- ]year|3[- ]month|6[- ]month)?\s*MCLR\b", "MCLR"),
        (r"\bfixed\s+rate\b", "Fixed Rate"),
    ):
        if re.search(b_pat, joined_orig, re.I):
            benchmark = b_name
            break

    has_fixed = bool(re.search(r"\bfixed(?:\s+rate)?\b|\bno\s+reset\b", joined_orig, re.I))
    has_floating = bool(re.search(r"\bfloating\b|\bEBLR\b|\bRLLR\b|\bEBR\b|\brepo\b|\bMCLR\b", joined_orig, re.I))
    if re.search(r"effective\s+interest\s+rate\s+with\s+no\s+reset|fixed\s+rate[-\s]+interest\s+rate\s+applied\s+at\s+the\s+time", joined_orig, re.I):
        rate_type = "Fixed"
    elif has_fixed and has_floating:
        rate_type = "Floating / Fixed"
    elif has_floating:
        rate_type = "Floating"
    elif has_fixed:
        rate_type = "Fixed"
    else:
        rate_type = info.rate_type

    spread = None
    if spread_col_vals:
        spread = spread_col_vals[0] if len(spread_col_vals) == 1 else f"{spread_col_vals[0]} - {spread_col_vals[-1]}"
    else:
        sp_patterns = [
            r"(?:EBLR|RLLR|EBR|MCLR|Repo\s+Rate)\s*\+\s*(\d+(?:\.\d+)?%?(?:\s*(?:to|-)\s*\d+(?:\.\d+)?%?)?)",
            r"(\d+(?:\.\d+)?%?\s*(?:to|-)\s*\d+(?:\.\d+)?%?)\s+(?:above|over)\s+(?:\d+[- ]?(?:year|month)s?\s*)?(?:MCLR|EBLR|EBR|RLLR)",
            r"(\d+(?:\.\d+)?\s*(?:%|bps))\s+(?:above|over)\s+(?:\d+[- ]?(?:year|month)s?\s*)?(?:MCLR|EBLR|EBR|RLLR)",
        ]
        if not saw_mclr_cols:
            sp_patterns.append(r"\|\s*(\d{1,2}\.\d{1,2}\s*%\s*(?:[-–to]+\s*\d{1,2}\.\d{1,2}\s*%)?)\s*\|")
        for sp_pat in sp_patterns:
            m_spread = re.search(sp_pat, joined_orig, re.I)
            if m_spread:
                spread = m_spread.group(1).strip()
                break

    min_pct = None
    max_pct = None
    for m_rng in re.finditer(
        r"(?<![\d.])(\d{1,2}(?:\.\d{1,2})?)\s*%?\s*(?:to|[-–])\s*(?<![\d.])(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)?",
        rate_clean,
        re.I,
    ):
        for grp in (m_rng.group(1), m_rng.group(2)):
            v = float(grp)
            if 4.0 <= v <= 60.0:
                pa_pcts.append(v)
    for m_single in re.finditer(
        r"(?<![\d.])(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:\*|\s)*(?:p\.?\s*a\.?|per\s+annum|onwards|fixed)?",
        rate_clean,
        re.I,
    ):
        frag_ctx = rate_clean[max(0, m_single.start() - 36): min(len(rate_clean), m_single.end() + 24)]
        if re.search(r"p\.?\s*a\.?|per\s+annum|starting\s+from|mean\s+rate|effective\s+(?:rate|interest)|interest\s+rate|rate\s+of\s+interest|roi\s*:|\bfixed\b|\bwef\b", frag_ctx, re.I):
            v = float(m_single.group(1))
            if 4.5 <= v <= 60.0:
                pa_pcts.append(v)

    if pa_pcts:
        min_pct = min(pa_pcts)
        max_pct = max(pa_pcts)
    elif info.min_rate_pct is not None and info.min_rate_pct >= 4.5:
        min_pct = info.min_rate_pct
        max_pct = info.max_rate_pct
    else:
        pm_pcts = [
            float(p)
            for p in re.findall(r"(?<![\d.])(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:p\.?\s*m\.?|per\s+month)", rate_clean, re.I)
            if 0.5 <= float(p) <= 5.0
        ]
        if pm_pcts:
            min_pct = round(min(pm_pcts) * 12, 2)
            max_pct = round(max(pm_pcts) * 12, 2)

    women_conc = None
    m_w = re.search(r"(\d\.\d{1,2})\s*%\s*(?:concession|lower|discount|rebate)[^.|]{0,50}(?:women|girl)", joined_orig, re.I)
    if m_w:
        women_conc = float(m_w.group(1))

    eff = _parse_sbi_effective_date(joined_orig) or parse_pdf_effective_date(joined_orig)
    raw_txt = " | ".join(clean_rate_lines)[:500] if clean_rate_lines else info.raw_text
    return InterestRateInfo(
        min_rate_pct=min_pct,
        max_rate_pct=max_pct,
        rate_type=rate_type,
        benchmark=benchmark,
        spread_pct=spread,
        women_concession_pct=women_conc,
        effective_date=eff,
        raw_text=raw_txt,
        rate_slabs=slabs,
    )


def _extract_sbi_gst_details(*texts: Optional[str]) -> Tuple[Optional[bool], Optional[str]]:
    """Extract GST note cleanly without splitting inside decimal rates like '0.75% + GST'."""
    combined = " | ".join(t for t in texts if t)
    if not combined:
        return None, None
    clauses = re.split(
        r"\s*\|\s*|;\s*|(?<!\d)\.(?!\d)(?=\s|$)",
        combined,
    )
    for clause in clauses:
        c = _clean_text(clause)
        if not c:
            continue
        if re.search(r"(?:\+\s*GST|\bapplicable\s+GST\b|\bexcluding\s+GST\b|\bplus\s+GST\b|\bGST\s+as\s+applicable\b|\bGST\b)", c, re.I):
            return True, c[:220]
    return None, None


def _split_fixed_vs_percentage_charges(lines: List[str]) -> Tuple[List[str], List[str]]:
    pct_clauses: List[str] = []
    fixed_clauses: List[str] = []
    for ln in lines:
        for seg in re.split(
            r"(?<!\bRs)(?<!\bNo)(?<!\bMin)(?<!\bMax)(?<!\bp\.a)(?<!\bp\.m)(?<!\d)\.(?!\d)(?=\s|$)|;\s*|\s*\|\s*",
            ln,
            flags=re.I,
        ):
            s = seg.strip()
            if not s:
                continue
            has_pct = bool(re.search(r"\d+(?:\.\d+)?\s*%", s))
            has_inr = bool(re.search(r"(?:Rs\.?|₹|INR)\s*\d", s, re.I))
            if has_pct and not has_inr and s not in pct_clauses:
                pct_clauses.append(s[:180])
            elif has_inr and not has_pct and s not in fixed_clauses:
                fixed_clauses.append(s[:180])
            elif has_pct and has_inr:
                if "of loan" in s.lower() or "of the loan" in s.lower() or "upto" in s.lower():
                    if s not in pct_clauses:
                        pct_clauses.append(s[:180])
                else:
                    if s not in fixed_clauses:
                        fixed_clauses.append(s[:180])
    return pct_clauses, fixed_clauses


def _parse_sbi_charges(fee_lines: List[str], all_lines: List[str]) -> ChargesInfo:
    concise_proc = _extract_concise_fee_lines(fee_lines or all_lines)
    pool = fee_lines + all_lines

    def _find(pat: str) -> Optional[str]:
        for ln in pool:
            if re.search(pat, ln, re.I):
                return ln.strip()[:260]
        return None

    proc_str = " | ".join(concise_proc)[:450].strip() if concise_proc else None
    doc_ch = _find(r"documentation\s+(?:charge|fee)|stamp\s+duty|franking|cibil\s+charge|cersai")
    admin_ch = _find(r"administrative\s+charge|legal\s*(?:&|and)?\s*technical|valuation\s+(?:charge|fee)|appraiser\s+charge|inspection\s+charge|login\s+fee")
    penal_ch = _find(r"penal\s+(?:charge|interest)|overdue\s+interest|late\s+payment|bouncing\s+charge|dishonour")
    pct_fees, fixed_fees = _split_fixed_vs_percentage_charges(fee_lines or concise_proc)

    other_parts: List[str] = []
    if pct_fees:
        other_parts.append(f"Percentage-based fees: {'; '.join(pct_fees[:3])}")
    if fixed_fees:
        other_parts.append(f"Fixed fees: {'; '.join(fixed_fees[:3])}")
    other_extra = _find(r"foreclosure|pre[- ]?payment|cancellation|statement\s+charge")
    if other_extra:
        # Extract the specific prepayment/foreclosure clause rather than an unrelated table prefix
        for seg in re.split(r"\s*\|\s*|(?<!\d)\.(?!\d)(?=\s|$)", other_extra):
            if re.search(r"foreclosure|pre[- ]?payment|cancellation|statement\s+charge", seg, re.I):
                other_extra = seg.strip()[:220]
                break
        if other_extra and other_extra not in other_parts:
            other_parts.append(other_extra)
    other_ch = " | ".join(other_parts)[:380] if other_parts else None

    raw_all = " | ".join(fee_lines)[:450].strip() if fee_lines else proc_str
    gst_app, gst_note = _extract_sbi_gst_details(proc_str, doc_ch, admin_ch, penal_ch, other_ch, raw_all)

    return ChargesInfo(
        processing_fees=proc_str,
        documentation_charges=doc_ch,
        administrative_charges=admin_ch,
        penal_charges=penal_ch,
        other_charges=other_ch,
        gst_applicable=gst_app,
        gst_note=gst_note,
        raw_text=raw_all,
    )


def _normalize_sbi_amount_line(line: str) -> str:
    s = _clean_text(line)
    s = re.sub(r"\blkahs?\b", "Lakhs", s, flags=re.I)
    s = re.sub(r"(?i)(amount|cap|limit|minimum|maximum|max\.?|min\.?)\s*[-–:]\s*(Rs\.?|₹|INR)", r"\1: \2", s)
    s = re.sub(r"(?i)from\s+(?=\d[\d,]*(?:\.\d+)?\s+to\s+(?:Rs\.?|₹))", "from Rs. ", s)
    return s


def _is_sbi_non_quantum_line(line: str) -> bool:
    low = line.lower().strip()
    if re.search(
        r"\b(?:processing\s+fee|upfront\s+fee|guarantee\s+fee|cibil\s+score|credit\s+score|net\s+annual\s+income|annual\s+income|"
        r"margin\s*:|margin\s*\(|collateral\s+(?:is\s+)?waived|collateral\s+security|tangible\s+collateral|co-borrower\s+is\s+mandatory|"
        r"asset-liability\s+statement|viii\s+standard|educational\s+qualification|interest\s+subvention|govt\.?\s+subsidy|subvention\s+of|"
        r"illustration|for\s+example|presume|assuming|eligible\s+loan\s+amount\s+would\s+be\s+rs\.)\b",
        low,
    ) and not re.search(r"\b(?:maximum\s+(?:loan\s+)?amount|minimum\s+(?:loan\s+)?amount|quantum\s+of\s+loan|overall\s+cap|maximum\s+cost\s+of\s+the\s+project|permissible\s+under\s+the\s+scheme)\b", low):
        return True
    if re.search(r"^(?:sr\.?\s*no|\d+\s*\|\s*(?:₹|rs\.?|above|upto|loans?\s+(?:upto|from|above)))", low):
        return True
    if re.search(r"(?:loans?\s+(?:upto|up\s*to|from|above)|loan\s+limit\s+(?:upto|up\s*to|above))\s*(?:₹|rs\.?)?\s*\d[\d,.]*\s*(?:lakh|lac|cr)?[^.]{0,30}(?:\bnil\b|\d+\s*%|\+\s*gst|\+\s*taxes)", low):
        return True
    return False


def _extract_sbi_loan_amount(quantum_lines: List[str], all_lines: List[str], loan_name: str = "") -> Any:
    from app.scraper.models import LoanAmountRange

    norm_quantum = [_normalize_sbi_amount_line(ln) for ln in quantum_lines if ln and ln.strip()]
    norm_all = [_normalize_sbi_amount_line(ln) for ln in all_lines if ln and ln.strip()]
    low_name = loan_name.lower()

    extra_sub_limits: List[Dict[str, Any]] = []
    seen_spl = set()

    def _add_spl(purpose_key: str, val: Optional[float], raw_ln: str) -> None:
        if val is None or val <= 0:
            return
        k = (purpose_key, float(val))
        if k not in seen_spl:
            seen_spl.add(k)
            extra_sub_limits.append({"purpose": purpose_key, "max_amount_inr": float(val), "raw_text": raw_ln.strip()[:220]})

    joined_all = " ".join(norm_all)
    has_explicit_no_min = bool(re.search(r"\bno\s+minimum\s+(?:loan\s+)?amount\b", joined_all, re.I))

    for ln in norm_quantum + norm_all:
        if _is_sbi_non_quantum_line(ln):
            continue
        low_ln = ln.lower()

        # Mudra categories always represent upper bounds (Shishu up to 50K, Kishore 50K..5L, Tarun 5L..10L, Tarun Plus 10L..20L)
        for m_key, m_pat in (
            ("shishu_mudra", r"loans?\s+up\s*to\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?\s*(?:are\s+)?categori[sz]ed\s+as\s+shishu\b"),
            ("shishu_mudra", r"shishu\s*[-–:]\s*loans?\s*up\s*to\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?"),
            ("kishor_mudra", r"(?:loans?\s+from\s+(?:Rs\.?|₹|INR)\s*[\d,.]+\s*(?:lakhs?|lacs?)?\s*(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?\s*(?:are\s+)?categori[sz]ed\s+as\s+kishor|kishor[e]?\s*[-–:]\s*loans?\s+from.{0,40}?(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?)"),
            ("tarun_plus_mudra", r"(?:loans?\s+(?:above|from)\s+(?:Rs\.?|₹|INR)\s*[\d,.]+\s*(?:lakhs?|lacs?)?\s*(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?\s*(?:are\s+)?categori[sz]ed\s+as\s+tarun\s+plus|tarun\s+plus\s*[-–:]\s*loans?\s+(?:above|from).{0,45}?(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?)"),
            ("tarun_mudra", r"(?:loans?\s+(?:above|from)\s+(?:Rs\.?|₹|INR)\s*[\d,.]+\s*(?:lakhs?|lacs?)?\s*(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?\s*(?:are\s+)?categori[sz]ed\s+as\s+tarun(?!\s+plus)|tarun(?!\s+plus)\s*[-–:]\s*loans?\s+(?:above|from).{0,45}?(?:to|[-–])\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?)"),
        ):
            mm = re.search(m_pat, ln, re.I)
            if mm:
                groups = [g for g in mm.groups() if g is not None]
                if len(groups) >= 2:
                    _add_spl(m_key, _parse_indian_currency_to_inr(groups[0], groups[1]), ln)
                elif groups:
                    _add_spl(m_key, _parse_indian_currency_to_inr(groups[0], ""), ln)

        # Surya Ghar / Solar Capacity sublimits
        if "surya ghar" in low_name or "solar" in low_ln:
            m_sol_3 = re.search(r"Loan\s+Amount\s*[:|]\s*Maximum\s+Loan\s+Amount\s+(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?)?", ln, re.I)
            if m_sol_3:
                _add_spl("solar_rooftop_up_to_3kw", _parse_indian_currency_to_inr(m_sol_3.group(1), m_sol_3.group(2) or ""), ln)

        # LAMF equity vs debt sublimits
        m_eq = re.search(r"Equity\s*/\s*Hybrid\s*/\s*ETF\s*MF\s*[:\-]\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_eq:
            val = _parse_indian_currency_to_inr(m_eq.group(1), m_eq.group(2) or "")
            _add_spl("equity_mf_digital" if "digital" in low_ln else "equity_mf", val, ln)
        m_eq_dig = re.search(r"against\s+equity\s+if\s+availed\s+digitally\s+is\s+(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_eq_dig:
            _add_spl("equity_mf_digital", _parse_indian_currency_to_inr(m_eq_dig.group(1), m_eq_dig.group(2) or ""), ln)
        m_debt = re.search(r"Debt\s*/\s*FMP\s*MF\s*[:\-]\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_debt:
            _add_spl("debt_fmp_mf", _parse_indian_currency_to_inr(m_debt.group(1), m_debt.group(2) or ""), ln)

        # PMEGP manufacturing vs business/service sublimits
        m_mfg = re.search(r"manufacturing\s+sector\s+is\s+(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_mfg:
            _add_spl("manufacturing_sector", _parse_indian_currency_to_inr(m_mfg.group(1), m_mfg.group(2) or ""), ln)
        m_srv = re.search(r"business\s*/\s*service\s+sector\s+is\s+(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_srv:
            _add_spl("business_service_sector", _parse_indian_currency_to_inr(m_srv.group(1), m_srv.group(2) or ""), ln)

        # Education domestic vs abroad sublimits (strictly require Studies Abroad / Within India anchor)
        m_dom = re.search(r"(?:studies\s+in\s+india|within\s+india|medical\s*\([^)]+\))\s*\|?\s*(?:upto|up\s*to)?\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_dom and "abroad" not in low_ln:
            _add_spl("domestic_studies", _parse_indian_currency_to_inr(m_dom.group(1), m_dom.group(2) or ""), ln)
        m_abr = re.search(r"(?:studies\s+abroad|study\s+abroad|global\s+ed-vantage\s+scheme)[^.|]{0,55}?(?:upto|up\s*to)\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(Lakhs?|Lacs?|Crores?|Cr)?", ln, re.I)
        if m_abr and "margin" not in low_ln:
            _add_spl("abroad_studies", _parse_indian_currency_to_inr(m_abr.group(1), m_abr.group(2) or ""), ln)

    # Filter kept_lines for clean general loan_amount parsing
    kept_lines: List[str] = []
    for ln in norm_quantum:
        if _is_sbi_non_quantum_line(ln):
            continue
        if re.search(r"\b(?:shishu|kishor|tarun|overdraft\s+product\s+min)\b", ln, re.I) and "maximum loan amount" not in ln.lower() and "quantum" not in ln.lower():
            continue
        kept_lines.append(ln)

    amt = parse_loan_amount(kept_lines, all_lines=[ln for ln in norm_all if not _is_sbi_non_quantum_line(ln)]) if kept_lines else LoanAmountRange()

    # Override/refine min & max from explicit general-limit statements so fee slabs or lower sublimits never win
    general_pool = [ln for ln in (kept_lines + norm_all) if not _is_sbi_non_quantum_line(ln)]
    explicit_mins: List[float] = []
    explicit_maxs: List[float] = []
    for ln in general_pool:
        for pat in (
            r"minimum\s+(?:loan\s+amount|permissible(?:\s+under\s+(?:the\s+)?scheme)?|amount)?\s*(?:is|:|\||of|[-–])*\s*(?:above|from|exceeding)?\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
            r"minimum\s*[:|\-–]\s*(?:above|from|exceeding)?\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
        ):
            for mm in re.finditer(pat, ln, re.I):
                if "overdraft" in ln[max(0, mm.start() - 35): mm.start()].lower():
                    continue
                val = _parse_indian_currency_to_inr(mm.group(1), mm.group(2) or "")
                if val is not None and val >= 1000:
                    explicit_mins.append(val)

        for pat in (
            r"(?:maximum\s+(?:loan\s+amount|permissible(?:\s+under\s+(?:the\s+)?scheme)?|amount)|max\.?\s+loan\s+amount|max\.?\s+upto|maximum\s+is|overall\s+cap|maximum\s+cost\s+of\s+the\s+project[^:]{0,40}\s+is)\s*(?:is|of|:|\||[-–]|upto|up\s*to)?\s*(?:in\s+metros?\s+)?(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
            r"maximum\s*[:|\-–]\s*(?:in\s+metros?\s+)?(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
            r"quantum\s+of\s+(?:the\s+)?loan\s*[:|]\s*(?:max\.?\s*)?(?:upto|up\s*to)?\s*(?:Rs\.?|₹|INR)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
        ):
            for mm in re.finditer(pat, ln, re.I):
                if "within bank" in ln[max(0, mm.start() - 25): mm.end() + 25].lower() and "ceiling" in ln.lower() and "individual" not in ln.lower():
                    continue
                val = _parse_indian_currency_to_inr(mm.group(1), mm.group(2) or "")
                if val is not None and val >= 5000:
                    explicit_maxs.append(val)

    # Also capture Debt/FMP MF max (5 Cr) and Mudra ceilings when structured as tier lists
    for d in extra_sub_limits:
        if d["purpose"] in {"debt_fmp_mf", "manufacturing_sector", "business_service_sector", "tarun_mudra", "tarun_plus_mudra"}:
            explicit_maxs.append(d["max_amount_inr"])

    has_shishu_entry = any(d["purpose"] == "shishu_mudra" for d in extra_sub_limits)
    if explicit_mins and not has_explicit_no_min:
        amt.min_amount_inr = min(explicit_mins)
    if has_explicit_no_min or (has_shishu_entry and amt.min_amount_inr == 50001.0):
        amt.min_amount_inr = None
    if explicit_maxs and not amt.no_upper_limit:
        amt.max_amount_inr = max(explicit_maxs)

    # Re-sanitize special_purpose_limits (only keep SBI-accurate limits)
    if extra_sub_limits:
        merged_spl: List[Dict[str, Any]] = []
        seen_keys = set()
        for d in extra_sub_limits:
            k = (d["purpose"], d["max_amount_inr"])
            if k not in seen_keys:
                seen_keys.add(k)
                merged_spl.append(d)
        for d in amt.special_purpose_limits:
            k = (d.get("purpose"), d.get("max_amount_inr"))
            if k not in seen_keys and d.get("purpose") not in {"abroad_studies", "domestic_studies"}:
                seen_keys.add(k)
                merged_spl.append(d)
        amt.special_purpose_limits = merged_spl

    if not amt.raw_text and kept_lines:
        amt.raw_text = " | ".join(kept_lines)[:600]
    return amt


def _parse_sbi_income_limits(text: str) -> Any:
    from app.scraper.models import IncomeLimits

    if not text:
        return IncomeLimits()
    # Clean sentences avoiding html_parser's non-word-boundary `nth` matching `months`
    income_sentences: List[str] = []
    for raw_sent in re.split(r"(?<!\bRs)(?<!\bNo)(?<!\bMin)(?<!\bMax)(?<!\d)\.(?!\d)(?=\s|$)|[\n!?|]+", text, flags=re.I):
        sent = _clean_text(raw_sent)
        if not sent:
            continue
        if not re.search(r"\b(?:income|salary|net\s+take\s+home|nthp?|nai|gross\s+annual|gross\s+per\s+annum)\b", sent, re.I):
            continue
        low = sent.lower()
        if re.search(r"\b(?:no\s+(?:minimum\s+)?income|income[^.]{0,30}\bnot\s+stipulated|no\s+requirement)\b", low):
            continue
        if re.search(r"\b(?:up\s*to|more\s+than)\s*(?:₹|rs\.?)\s*\d[\d,.]*\s*(?:lac|lakh)", low) and "income should be" not in low and "net annual income" not in low:
            # e.g. "to avail loan for more than Rs. 2 lacs and up to Rs. 6 lacs, net annual income should be Rs. 3 lacs and above"
            tail_m = re.search(r"(?:net\s+annual\s+income|annual\s+income|monthly\s+income|income\s+(?:requirement|should\s+be))[^.|]*", sent, re.I)
            if tail_m:
                income_sentences.append(tail_m.group(0).strip())
            continue
        income_sentences.append(sent)

    if not income_sentences:
        return IncomeLimits()

    joined_inc = " ".join(income_sentences)
    # Handle explicit "net annual income should be Rs. 3 lacs and above" cleanly (never confuse for max_annual_income)
    cleaned_for_base = re.sub(r"max\s+nai\s+is\s+(?:rs\.?|₹|inr)\s*\d[\d,.]*\s*(?:lakhs?|lacs?)", "", joined_inc, flags=re.I)
    res = parse_income_limits(cleaned_for_base or joined_inc)
    res.raw_text = " | ".join(income_sentences)[:350]
    m_min_nai = re.search(
        r"(?:minimum\s+)?(?:net\s+annual\s+income|annual\s+income)(?:\s+of\s+(?:the\s+)?borrower)?\s*(?:should\s+be|is|:)\s*(?:rs\.?|₹|inr)?\s*(\d[\d,.]*)\s*(lakhs?|lacs?|crores?|cr)?\s*(?:and\s+above|or\s+more)?",
        joined_inc,
        re.I,
    )
    if m_min_nai:
        val_min = _parse_indian_currency_to_inr(m_min_nai.group(1), m_min_nai.group(2) or "")
        if val_min is not None:
            res.min_annual_income_inr = val_min
            if res.max_annual_income_inr is not None and (res.max_annual_income_inr <= val_min or "maximum" not in re.sub(r"maximum\s+(?:interest\s+rate|repayment|tenure|loan)", "", joined_inc, flags=re.I).lower()):
                res.max_annual_income_inr = None
    return res


def _is_digital_only_sbi_journey(canon_url: str, apply_lines: List[str], feature_lines: List[str], all_lines: List[str]) -> bool:
    corpus = " | ".join(apply_lines + feature_lines + all_lines[:15])
    if not corpus:
        return False
    # Strip explicitly negated branch visits ("no branch visits", "without visiting branch")
    cleaned = re.sub(
        r"\b(?:no|without|zero|never)\s+(?:need\s+to\s+visit\s+(?:a\s+|the\s+)?|visiting\s+(?:a\s+|the\s+)?)?branch(?:es)?(?:\s+visits?)?",
        " ",
        corpus,
        flags=re.I,
    )
    has_mandatory_branch = bool(
        re.search(
            r"\b(?:visit\s+(?:the\s+|nearest\s+|any\s+)?(?:sbi\s+)?branch|nearest\s+(?:sbi\s+)?branch|apply\s+at\s+(?:any\s+|all\s+)?(?:sbi\s+)?branch(?:es)?|designated\s+(?:campus\s+)?branch|selected\s+branches|submit\s+at\s+branch|at\s+any\s+sbi\s+branch)\b",
            cleaned,
            re.I,
        )
    )
    if has_mandatory_branch:
        return False
    return bool(
        re.search(
            r"\b(?:fully\s+digital|no\s+paperwork|instant\s+pre-approved|log\s+in\s+to\s+yono|open\s+yono|tap\s+on\s+apply\s+now|"
            r"complete\s+the\s+application|onlinesbi|digital\s+sanction|step\s*1\s*:.*yono)\b",
            corpus,
            re.I,
        )
    )


def _extract_sbi_special_benefits(
    benefit_lines: List[str],
    feature_lines: List[str],
    repay_lines: List[str],
    term_lines: List[str],
    faq_lines: List[str],
    special_features: Any,
    interest_rate: InterestRateInfo,
    purpose_lines: Optional[List[str]] = None,
) -> Optional[List[str]]:
    candidates: List[str] = []
    seen = set()

    def _add(txt: Optional[str]) -> None:
        if not txt:
            return
        cleaned = _clean_text(txt)
        if len(cleaned) < 10 or len(cleaned) > 240 or cleaned.endswith("?"):
            return
        cleaned = re.sub(r"^(?:features|benefits|advantages)\s*[:\-]\s*", "", cleaned, flags=re.I).strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            candidates.append(cleaned)

    for ln in benefit_lines:
        _add(ln)
    if interest_rate.women_concession_pct is not None:
        _add(f"{interest_rate.women_concession_pct:.2f}% interest rate concession for girl students / women borrowers")
    for conc in interest_rate.category_concessions or []:
        if any(k in conc.lower() for k in ("concession", "rebate", "discount", "waiver", "subsidy", "electric")):
            _add(conc)
    for bucket in (
        special_features.women_concessions,
        special_features.student_concessions,
        special_features.disability_benefits,
        special_features.government_subsidies,
        special_features.tax_benefits,
    ):
        for item in bucket or []:
            _add(item)

    benefit_kw_pat = re.compile(
        r"\b(?:nil\s+processing|(?:no|zero)\s+processing\s+fee|zero\s+processing|waiver\s+of\s+processing|(?:no|nil|zero)\s+pre[- ]?payment|"
        r"(?:no|nil|zero)\s+foreclosure|(?:no|zero)\s+hidden\s+(?:cost|charge)|concession|interest\s+subvention|"
        r"subsidy|credit\s+guarantee|(?:no|nil|zero)\s+collateral|collateral[- ]free|(?:no|nil|zero)\s+guarantor|tax\s+benefit|u/s\s*80|"
        r"daily\s+reducing\s+balance|fully\s+digital|(?:no|zero|nil)\s+paperwork|(?:no|zero|nil)\s+branch\s+visits?|interest[- ]free\s+(?:credit\s+)?period|"
        r"moratorium|top[- ]?up\s+facility|overdraft\s+facility|cashback|reward\s+points|complimentary|insurance\s+cover)\b",
        re.I,
    )
    for ln in feature_lines + (purpose_lines or []) + repay_lines + term_lines + faq_lines:
        if "|" in ln and len(ln) > 160:
            continue
        if re.match(r"^(?:Q\.?\s*\d+|Ans\.?\s*\d+|\d+\.\s+[A-Z])", ln) and "?" in ln:
            continue
        if benefit_kw_pat.search(ln):
            # Split multi-clause sentences cleanly without breaking inside incl., e.g., i.e., Rs., No.
            parts = re.split(r"(?<!\bincl)(?<!\be\.g)(?<!\bi\.e)(?<!\bRs)(?<!\bNo)(?<!\d)\.(?!\d)(?=\s|$)", ln, flags=re.I)
            for p in parts:
                ps = p.strip()
                if (
                    len(ps) >= 18
                    and benefit_kw_pat.search(ps)
                    and ps.count("(") == ps.count(")")
                    and not re.search(r"\babove\s+rs\.?\s*7\.5\s*lakh.*collateral\s+security\b", ps, re.I)
                ):
                    _add(ps)

    return candidates[:8] if candidates else None


def _parse_sbi_age_limits(text: str, source_url: Optional[str] = None) -> AgeLimits:
    res = parse_age_limits(text, source_url=source_url)
    if res.data_status == "verified" and (res.min_age_years is not None or res.max_age_years is not None):
        return res
    if not text:
        return res
    m_aged = re.search(
        r"aged\s+(?:min(?:imum)?\s+)?(\d{2})\s*(?:years?|yrs?)?\s*(?:to|and|-)\s*(?:max(?:imum)?\s+)?(\d{2})\s*(?:years?|yrs?)",
        text,
        re.I,
    )
    if m_aged:
        lo, hi = int(m_aged.group(1)), int(m_aged.group(2))
        if 15 <= lo < hi <= 90:
            return AgeLimits(
                min_age_years=lo,
                max_age_years=hi,
                age_at_loan_maturity=res.age_at_loan_maturity,
                category_age_conditions=res.category_age_conditions,
                raw_text=m_aged.group(0).strip(),
                data_status="verified",
                source_url=source_url,
            )
    return res


def _extract_sbi_collateral_info(all_lines: List[str]) -> CollateralInfo:
    info = _extract_collateral_info(all_lines)
    if info.is_collateral_required is None and all_lines:
        sec_lines = [
            ln
            for ln in all_lines
            if re.search(r"\b(?:security|collateral|hypothecation|mortgage|pledge|guarantor)\b", ln, re.I)
            and not ln.strip().endswith("?")
        ]
        joined = " | ".join(sec_lines)
        if re.search(r"\bno\s+security\b|\bno\s+guarantor\b|\bnil\s+collateral\b", joined, re.I):
            info.is_collateral_required = False
        elif any(
            re.search(
                r"\b(?:collateral|security|mortgage|hypothecation|pledge)\b[^.]{0,80}?\b(?:required|mandatory|pledge\s+of\s+gold)\b",
                ln,
                re.I,
            )
            and not re.search(r"\b(?:not\s+required|not\s+mandatory|no\s+collateral|no\s+security)\b", ln, re.I)
            for ln in sec_lines
        ):
            info.is_collateral_required = True
            if not info.collateral_security:
                info.collateral_security = next(
                    (ln[:260] for ln in sec_lines if "collateral" in ln.lower() or "mortgage" in ln.lower() or "security" in ln.lower() or "pledge" in ln.lower()),
                    None,
                )
    return info


def parse_sbi_product_html(
    html: str,
    url: str,
    categories: List[str],
    verified_at: str,
    is_js_rendered: bool = False,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    """Parse an official SBI HTML page into a structured LoanProductRecord (or None if rejected/non-product)."""
    if is_sbi_waf_or_captcha(html):
        return None

    canon_url = sbi_canonicalize_url(url)
    soup = BeautifulSoup(html, "html.parser")
    container = _extract_sbi_scoped_container(soup)
    loan_name = _extract_sbi_title(soup, container, fallback_title, url=canon_url)

    if is_generic_sbi_marketing_page(loan_name, container, canon_url):
        return None

    sections, valid_apply_links, invalid_apply_links, pdf_links = _extract_sbi_sections(
        container, base_url=url if "sbicard.com" in url.lower() else SBI_BASE_URL, soup=soup
    )

    purpose_lines = list(sections.get("purpose", []))
    feature_lines = list(sections.get("features", []))
    benefit_lines = list(sections.get("benefits", []))
    elig_lines = list(sections.get("eligibility", []))
    quantum_lines = list(sections.get("quantum", []))
    repay_lines = list(sections.get("repayment", []))
    rate_lines = list(sections.get("interest_rates", []))
    fee_lines = list(sections.get("fees", []))
    doc_lines = list(sections.get("documents", []))
    term_lines = list(sections.get("terms", []))
    faq_lines = list(sections.get("faqs", []))
    apply_lines = list(sections.get("apply_online", []))

    all_lines = (
        purpose_lines
        + feature_lines
        + benefit_lines
        + elig_lines
        + quantum_lines
        + repay_lines
        + rate_lines
        + fee_lines
        + term_lines
        + faq_lines
    )

    if not quantum_lines:
        quantum_lines = [
            ln
            for ln in (feature_lines + elig_lines + term_lines + purpose_lines + faq_lines)
            if re.search(r"\b(?:loan\s+amount|quantum|maximum|minimum|limit|no\s+upper\s+limit|Rs\.|₹|INR|lakh|lkah|crore)\b", ln, re.I)
            and not re.match(r"^\s*(?:processing|documentation|legal|valuation|late|penal)\s+(?:fee|charge|interest)", ln, re.I)
        ]
    if not rate_lines:
        combined_rate_pool = feature_lines + elig_lines + term_lines + faq_lines
        in_rate_tbl = False
        for ln in combined_rate_pool:
            is_fee_ln = bool(re.search(r"processing\s+(?:fee|charge)", ln, re.I))
            is_rate_ln = bool(
                re.search(r"\b(?:interest|rate\s+of\s+interest|eblr|rllr|ebr|mclr|repo|p\.a\.|p\.m\.|roi)\b", ln, re.I)
                and not is_fee_ln
            )
            if is_rate_ln:
                rate_lines.append(ln)
                in_rate_tbl = "|" in ln
            elif (
                in_rate_tbl
                and "|" in ln
                and not is_fee_ln
                and "%" in ln
                and not re.match(r"^\s*(?:security|collateral|margin|promoter|equity|repayment|tenure|moratorium|eligibility|quantum|loan\s+amount)\s*(?::|\|)", ln, re.I)
            ):
                rate_lines.append(ln)
            else:
                in_rate_tbl = False
    if not repay_lines:
        repay_lines = [
            ln
            for ln in (feature_lines + elig_lines + term_lines + purpose_lines + faq_lines)
            if (
                re.search(r"\b(?:tenure|repayment|foreclosure|pre[- ]?payment|moratorium)\b", ln, re.I)
                or (
                    re.search(r"\b(?:months|years)\b", ln, re.I)
                    and not re.search(r"\b(?:age|aged|old|experience|continuity|vintage|service)\b", ln, re.I)
                )
            )
        ]
    if not fee_lines:
        fee_lines = _extract_concise_fee_lines(feature_lines + elig_lines + rate_lines + term_lines + faq_lines)
        if not fee_lines:
            combined_for_fees = feature_lines + term_lines + faq_lines
            for idx_fl, ln in enumerate(combined_for_fees):
                if "processing fee" in ln.lower() and "|" in ln:
                    slab_rows = [
                        row for row in combined_for_fees[idx_fl + 1: idx_fl + 5]
                        if "|" in row and ("%" in row or "rs" in row.lower() or "₹" in row or "nil" in row.lower())
                    ]
                    if slab_rows:
                        fee_lines.extend(slab_rows)
                    break

    for ln in fee_lines + feature_lines + elig_lines + term_lines + doc_lines + faq_lines:
        cleaned_ln = re.sub(
            r"\b(?:no|without|zero|never)\s+(?:need\s+to\s+visit\s+(?:a\s+|the\s+)?|visiting\s+(?:a\s+|the\s+)?)?branch(?:es)?(?:\s+visits?)?",
            " ",
            ln,
            flags=re.I,
        )
        if re.search(r"\b(?:visit\s+(?:the\s+|nearest\s+|any\s+)?(?:sbi\s+)?branch|nearest\s+(?:sbi\s+)?branch|apply\s+at\s+(?:any\s+|all\s+)?(?:sbi\s+)?branch(?:es)?|designated\s+(?:campus\s+)?branch|5000\s+selected\s+branches)\b", cleaned_ln, re.I):
            if ln not in apply_lines:
                apply_lines.append(ln)

    description = " ".join((purpose_lines or feature_lines)[:3])[:700].strip() or None
    loan_purpose = " ".join(purpose_lines[:2])[:450].strip() if purpose_lines else description

    all_elig_text = " ".join(elig_lines + feature_lines + quantum_lines + faq_lines)
    all_age_text = "\n".join(elig_lines + repay_lines + feature_lines + purpose_lines + term_lines + faq_lines)

    age_limits = _parse_sbi_age_limits(all_age_text, source_url=canon_url)
    income_limits = _parse_sbi_income_limits(all_elig_text)
    loan_amount = _extract_sbi_loan_amount(quantum_lines, all_lines, loan_name=loan_name)
    repayment_tenure = parse_repayment_tenure(repay_lines, faq_and_feature_lines=repay_lines + feature_lines + faq_lines)
    faq_rate_lines = [
        ln
        for ln in faq_lines
        if "%" in ln
        and ln not in rate_lines
        and re.search(r"\b(?:interest|rate|p\.?\s*a\.?|p\.?\s*m\.?|roi|mclr|eblr|rllr)\b", ln, re.I)
        and not re.search(r"\b(?:margin|ltv|subsidy|grant|processing\s+fee|interest\s+subvention)\b", ln, re.I)
    ]
    interest_rate = _parse_sbi_interest_info(rate_lines + faq_rate_lines)
    charges_info = _parse_sbi_charges(fee_lines, all_lines)
    collateral_info = _extract_sbi_collateral_info(all_lines)
    docs_breakdown = _categorize_documents(doc_lines)
    emp_types, target_cust, cibil_req, exp_req = _extract_employment_and_customer_details(
        elig_lines, purpose_lines, feature_lines, categories
    )
    special_features = _extract_special_features(
        benefit_lines, feature_lines, elig_lines, rate_lines, term_lines, faq_lines
    )
    special_benefits = _extract_sbi_special_benefits(
        benefit_lines,
        feature_lines,
        repay_lines,
        term_lines,
        faq_lines,
        special_features,
        interest_rate,
        purpose_lines=purpose_lines,
    )

    clean_apply_links: List[str] = []
    for lnk in valid_apply_links:
        ok, reason = validate_sbi_application_url(lnk)
        if ok:
            if lnk not in clean_apply_links:
                clean_apply_links.append(lnk)
        elif reason:
            invalid_apply_links.append({"url": lnk, "reason": reason})

    if not clean_apply_links and _is_digital_only_sbi_journey(canon_url, apply_lines, feature_lines, all_lines):
        ok, _ = validate_sbi_application_url(canon_url)
        if ok:
            clean_apply_links.append(canon_url)

    dedup_invalid: List[Dict[str, str]] = []
    seen_inv = set()
    for inv in invalid_apply_links:
        u = inv.get("url", "")
        if u and u not in seen_inv:
            seen_inv.add(u)
            dedup_invalid.append(inv)

    app_info = ApplicationDetails(
        official_application_url=clean_apply_links[0] if clean_apply_links else None,
        alternate_application_urls=clean_apply_links[1:] if len(clean_apply_links) > 1 else [],
        invalid_application_links=dedup_invalid,
        application_procedure=apply_lines[:5],
    )

    field_sources: Dict[str, str] = {"basic_info": canon_url}
    if description:
        field_sources["description"] = canon_url
    if elig_lines:
        field_sources["eligibility_criteria"] = canon_url
    if age_limits.raw_text:
        field_sources["age_limits"] = canon_url
    if income_limits.raw_text:
        field_sources["income_limits"] = canon_url
    if loan_amount.raw_text or loan_amount.max_amount_inr or loan_amount.no_upper_limit or loan_amount.special_purpose_limits:
        field_sources["loan_amount"] = canon_url
    if interest_rate.min_rate_pct is not None or interest_rate.raw_text:
        field_sources["interest_rate"] = canon_url
    if repayment_tenure.max_months is not None or repayment_tenure.raw_text:
        field_sources["repayment_tenure"] = canon_url
    if charges_info.processing_fees:
        field_sources["processing_fees"] = canon_url
    if special_benefits:
        field_sources["special_benefits"] = canon_url
    if doc_lines:
        field_sources["required_documents"] = canon_url
    if clean_apply_links:
        field_sources["application_links"] = canon_url

    rec = LoanProductRecord(
        product_id=sbi_product_id(canon_url, loan_name),
        bank=SBI_BANK_ID,
        bank_name=SBI_BANK_NAME,
        loan_name=loan_name,
        primary_category=categories[0],
        category_tags=list(dict.fromkeys(categories)),
        description=description,
        loan_purpose=loan_purpose,
        target_customers=target_cust,
        eligibility_criteria=elig_lines or None,
        employment_types=emp_types,
        credit_score_requirement=cibil_req,
        experience_requirement=exp_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=loan_amount,
        interest_rate=interest_rate,
        repayment_tenure=repayment_tenure,
        processing_fees=charges_info.processing_fees,
        charges=charges_info,
        special_benefits=special_benefits,
        special_features=special_features,
        collateral_requirements=collateral_info,
        required_documents=doc_lines or None,
        documents_breakdown=docs_breakdown,
        application_links=clean_apply_links,
        application_info=app_info,
        source_urls=[canon_url],
        source_pdfs=[sbi_canonicalize_url(p) for p in pdf_links],
        field_sources=field_sources,
        extraction_method="playwright_bs4" if is_js_rendered else "requests_bs4",
        is_js_rendered=is_js_rendered,
        published_effective_date=interest_rate.effective_date,
        verified_at=verified_at,
    )
    rec.compute_missing_fields()
    return rec


def _extract_table_grid(tbl: Tag) -> List[List[str]]:
    """Expand an HTML <table> into a rectangular 2D string grid honoring rowspan and colspan."""
    span_map: Dict[Tuple[int, int], str] = {}
    rows: List[List[str]] = []
    for r_idx, tr in enumerate(tbl.find_all("tr")):
        row: List[str] = []
        c_idx = 0
        while (r_idx, c_idx) in span_map:
            row.append(span_map.pop((r_idx, c_idx)))
            c_idx += 1
        for cell in tr.find_all(["th", "td"]):
            while (r_idx, c_idx) in span_map:
                row.append(span_map.pop((r_idx, c_idx)))
                c_idx += 1
            txt = _clean_text(cell.get_text(" "))
            try:
                rs = max(1, min(30, int(cell.get("rowspan") or 1)))
            except (TypeError, ValueError):
                rs = 1
            try:
                cs = max(1, min(15, int(cell.get("colspan") or 1)))
            except (TypeError, ValueError):
                cs = 1
            for _ in range(cs):
                row.append(txt)
            for dr in range(1, rs):
                for dc in range(cs):
                    span_map[(r_idx + dr, c_idx + dc)] = txt
            c_idx += cs
        while (r_idx, c_idx) in span_map:
            row.append(span_map.pop((r_idx, c_idx)))
            c_idx += 1
        if any(row):
            rows.append(row)
    return rows


def _extract_scoped_html_lines(html: str) -> Tuple[List[str], List[List[List[str]]]]:
    soup = BeautifulSoup(html, "html.parser")
    container = _extract_sbi_scoped_container(soup)
    tables: List[List[List[str]]] = []
    for tbl in container.find_all("table"):
        rows = _extract_table_grid(tbl)
        if rows:
            tables.append(rows)
    lines = _extract_lines_from_node(container)
    return lines, tables


def _parse_sbi_effective_date(text: str) -> Optional[str]:
    if not text:
        return None
    cleaned = re.sub(r"(\d{1,2})\s*(?:st|nd|rd|th)\b", r"\1", text, flags=re.I)
    eff = parse_pdf_effective_date(cleaned)
    if eff:
        return eff
    m_upd = re.search(
        r"(?:last\s+updated\s+on|w\.?e\.?f\.?|as\s+on)\s*[:\-]?\s*(?:[a-z]+,\s*)?(\d{1,2}[-./]\d{1,2}[-./]\d{2,4})",
        cleaned,
        re.I,
    )
    if m_upd:
        return m_upd.group(1).replace("-", ".")
    return None


def _date_sort_key(date_str: Optional[str]) -> Tuple[int, int, int]:
    """Convert date strings like '15.12.2026' or '24-02-2020' into comparable (year, month, day) tuples."""
    if not date_str:
        return (0, 0, 0)
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", date_str.strip())
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return (y, mo, d)
    m_word = re.search(
        r"(\d{1,2})\s+(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+(\d{4})",
        date_str,
        re.I,
    )
    if m_word:
        months = {
            "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
            "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
            "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
            "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
        }
        mo = months.get(m_word.group(2).lower()[:4], months.get(m_word.group(2).lower(), 0))
        if mo:
            return (int(m_word.group(3)), mo, int(m_word.group(1)))
    return (0, 0, 0)


def parse_sbi_eblr_html(html: str, source_url: Optional[str] = None) -> Dict[str, Any]:
    lines, tables = _extract_scoped_html_lines(html)
    flat = " ".join(lines)
    eff = _parse_sbi_effective_date(flat)
    eblr_pct: Optional[float] = None
    rllr_pct: Optional[float] = None

    for tbl in tables:
        for row in tbl:
            row_txt = " | ".join(row)
            low = row_txt.lower()
            pcts = [float(x) for x in re.findall(r"(\d{1,2}\.\d{1,2})", row_txt) if 4.0 <= float(x) <= 18.0]
            if not pcts:
                continue
            if "eblr" in low and eblr_pct is None:
                eblr_pct = pcts[-1]
            elif "rllr" in low and rllr_pct is None:
                rllr_pct = pcts[-1]
    return {"eblr_pct": eblr_pct, "rllr_pct": rllr_pct, "effective_date": eff, "source_url": source_url}


def parse_sbi_mclr_html(html: str, source_url: Optional[str] = None) -> Dict[str, Any]:
    lines, tables = _extract_scoped_html_lines(html)
    flat = " ".join(lines)
    eff = parse_pdf_effective_date(flat)
    tenors: Dict[str, float] = {}
    for tbl in tables:
        for row in tbl:
            if len(row) < 2:
                continue
            label = row[0].lower().strip()
            pcts = [float(x) for x in re.findall(r"(\d{1,2}\.\d{1,2})", " ".join(row[1:])) if 4.0 <= float(x) <= 18.0]
            if not pcts:
                continue
            for key in ("over night", "overnight", "one month", "three month", "six month", "one year", "two years", "three years"):
                if key in label:
                    tenors[key.replace(" ", "_")] = pcts[-1]
    return {"tenors": tenors, "effective_date": eff, "source_url": source_url}


def _infer_rate_key(label: str, default_key: Optional[str] = None) -> Optional[str]:
    low = label.lower()
    for canon_key, kws in _SBI_RATE_ALIAS_RULES:
        if any(kw in low for kw in kws):
            return canon_key
    return default_key


def extract_sbi_rate_card_images(html: str, base_url: str = SBI_BASE_URL) -> List[str]:
    """Extract embedded content rate-card image URLs (excluding global theme/chrome icons)."""
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    container = _extract_sbi_scoped_container(soup)
    found: List[str] = []
    seen = set()
    for img in container.find_all("img"):
        src = (img.get("src") or img.get("data-src") or "").strip()
        if not src or src.lower().startswith("data:"):
            continue
        low_src = src.lower()
        if any(skip in low_src for skip in ("/o/sbi-theme/", "/icons/", "logo", "page_card", "arrow", "spacer")):
            continue
        if not (
            "/documents/" in low_src
            or any(ext in low_src.split("?")[0] for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"))
        ):
            continue
        full = sbi_canonicalize_url(urljoin(base_url, html_lib.unescape(src)))
        if full not in seen:
            seen.add(full)
            found.append(full)
    return found


def ocr_sbi_rate_card_image(
    image_bytes: bytes,
    source_url: Optional[str] = None,
    ocr_fn: Optional[Callable[[bytes, Optional[str]], Optional[str]]] = None,
) -> Optional[str]:
    """Extract text from an official SBI rate-card image using live OCR with verified checksum fallback."""
    if not image_bytes:
        return None
    if ocr_fn is not None:
        custom_txt = ocr_fn(image_bytes, source_url)
        if custom_txt and custom_txt.strip():
            return custom_txt.strip()

    try:
        import pytesseract  # type: ignore
        from PIL import Image  # type: ignore

        img = Image.open(io.BytesIO(image_bytes))
        txt = pytesseract.image_to_string(img)
        if txt and txt.strip():
            return txt.strip()
    except Exception:
        pass

    tess_bin = shutil.which("tesseract")
    if tess_bin:
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tf:
                tf.write(image_bytes)
                tmp_path = tf.name
            proc = subprocess.run(
                [tess_bin, tmp_path, "stdout", "--psm", "6"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:
            pass
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    digest = hashlib.sha256(image_bytes).hexdigest()
    return _SBI_VERIFIED_RATE_IMAGE_TRANSCRIPTS.get(digest)


def extract_sbi_home_panel_teaser(html: str) -> Optional[Dict[str, Any]]:
    """Extract starting-rate teaser from SBI's floating quick-rates drawer without treating it as a complete range."""
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    best: Optional[Dict[str, Any]] = None
    for panel in soup.select(".rates-panel-wrapper"):
        txt = _clean_text(panel.get_text(" "))
        for m in re.finditer(
            r"(\d{1,2}\.\d{1,2})\s*%?\s*\*?\s*p\.?\s*a\.?\s*onwards(?:\s*w\.?e\.?f\.?\s*[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}))?",
            txt,
            re.I,
        ):
            rate_val = float(m.group(1))
            if 4.0 <= rate_val <= 18.0:
                eff = m.group(2).replace("-", ".") if m.group(2) else None
                cand = {
                    "starting_rate_pct": rate_val,
                    "effective_date": eff,
                    "raw_text": f"Quick-panel starting teaser: {m.group(0).strip()} (starting rate only; complete range not disclosed in HTML)",
                }
                if best is None or rate_val < best["starting_rate_pct"]:
                    best = cand
    return best


def parse_sbi_home_card_text(
    text: str,
    source_url: Optional[str] = None,
    html_fallback: Optional[str] = None,
) -> Dict[str, Any]:
    """Parse SBI Home & Home-Related Loan Card Rate OCR text into distinct per-scheme SbiRateEntry records."""
    entries: Dict[str, SbiRateEntry] = {}
    eff = _parse_sbi_effective_date(text) if text else None
    if not eff and html_fallback:
        eff = _parse_sbi_effective_date(BeautifulSoup(html_fallback, "html.parser").get_text(" "))

    eblr_val: Optional[float] = None
    m_eblr = re.search(r"(?:prevailing\s*)?EBLR\s*=\s*(\d{1,2}\.\d{1,2})\s*%", text or "", re.I)
    if m_eblr:
        eblr_val = float(m_eblr.group(1))

    concessions: List[str] = []
    if re.search(r"based\s+on\s+CIBIL\s+Score", text or "", re.I):
        concessions.append("Interest rates are based on CIBIL Score")
    m_prem = re.search(
        r"Additional\s+premium\s+of\s+10\s*bps[^\n|]{0,140}(?:825|Top\s*up\s*Loans?)",
        text or "",
        re.I,
    )
    if m_prem:
        concessions.append(_clean_text(m_prem.group(0)))

    scheme_patterns: Tuple[Tuple[str, str, str], ...] = (
        ("home loan maxgain", "Home Loan Maxgain (OD)", r"Home\s+Loan\s+Max\s*gain(?:\s*\(OD\))?"),
        ("insta home top up loan", "YONO Insta Home Top up Loan", r"(?:YONO\s+)?Insta\s+Home\s+Top\s*up\s+Loan"),
        ("home top up od", "Top Up (OD) Loan", r"(?:Home\s+)?Top\s*Up\s*\(OD\)\s*Loan"),
        ("home top up loan", "Top Up Loan", r"(?:Home\s+)?Top\s*Up\s+Loan(?!\s*\(OD\))"),
        ("loan against property (p-lap)", "Loan Against Property (P-LAP)", r"Loan\s+Against\s+Property\s*\(P[- ]?LAP\)"),
        ("reverse mortgage loan", "Reverse Mortgage Loan (RML)", r"Reverse\s+Mortgage\s+Loan(?:\s*\(RML\))?"),
        ("home loan", "Home Loan (TL)", r"Home\s+Loan(?:\s*\(TL\))?(?!\s+Max\s*gain)"),
    )

    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    benchmark = "EBLR" if ("eblr" in (text or "").lower() or "external be" in (text or "").lower()) else None
    spread_label = f"Prevailing EBLR={eblr_val:.2f}% (CIBIL-score linked)" if eblr_val is not None else None

    for canon_key, display_label, label_pat in scheme_patterns:
        for ln in lines:
            m_lbl = re.search(label_pat, ln, re.I)
            if not m_lbl:
                continue
            tail = ln[m_lbl.end():]
            m_rng = re.search(r"(\d{1,2}\.\d{1,2})\s*%?\s*(?:to|[-–])\s*(\d{1,2}\.\d{1,2})\s*%", tail, re.I)
            if m_rng:
                lo, hi = float(m_rng.group(1)), float(m_rng.group(2))
            else:
                m_single = re.search(r"(\d{1,2}\.\d{1,2})\s*%", tail, re.I)
                if not m_single:
                    continue
                lo = hi = float(m_single.group(1))
            if not (4.0 <= lo <= hi <= 25.0):
                continue

            row_concessions = [c for c in concessions]
            if canon_key in {"loan against property (p-lap)", "reverse mortgage loan"}:
                row_concessions = [c for c in concessions if "cibil score" in c.lower() and "non salaried" not in c.lower()]

            rate_str = f"{lo:.2f}% to {hi:.2f}%" if lo != hi else f"{lo:.2f}%"
            bm_note = f", {benchmark}={eblr_val:.2f}%" if (benchmark and eblr_val is not None) else ""
            eff_note = f", w.e.f. {eff}" if eff else ""
            raw_desc = f"{display_label}: {rate_str} (Floating{bm_note}{eff_note})"
            entries[canon_key] = SbiRateEntry(
                product_key=canon_key,
                min_rate_pct=lo,
                max_rate_pct=hi,
                rate_type="Floating" if benchmark else None,
                benchmark=benchmark,
                spread_pct=spread_label,
                effective_date=eff,
                raw_text=raw_desc,
                slabs=[{"description": raw_desc, "min_rate_pct": lo, "max_rate_pct": hi}],
                category_concessions=row_concessions,
                source_url=source_url,
            )
            break

    teaser = extract_sbi_home_panel_teaser(html_fallback or "")
    if teaser:
        if "home loan" in entries:
            entries["home loan"].raw_text = f"{entries['home loan'].raw_text}; {teaser['raw_text']}"
        else:
            # Never assume starting rate teaser is complete max range
            entries["home loan"] = SbiRateEntry(
                product_key="home loan",
                min_rate_pct=teaser["starting_rate_pct"],
                max_rate_pct=None,
                rate_type="Floating",
                benchmark=benchmark or "EBLR",
                effective_date=teaser.get("effective_date") or eff,
                raw_text=teaser["raw_text"],
                slabs=[
                    {
                        "description": teaser["raw_text"],
                        "min_rate_pct": teaser["starting_rate_pct"],
                        "max_rate_pct": None,
                    }
                ],
                source_url=source_url,
            )

    return {"effective_date": eff, "eblr_pct": eblr_val, "entries": entries, "source_url": source_url}


def parse_sbi_scheme_rates_html(
    html: str,
    source_url: Optional[str] = None,
    default_key: Optional[str] = None,
) -> Dict[str, Any]:
    lines, tables = _extract_scoped_html_lines(html)
    flat = " ".join(lines)
    eff = _parse_sbi_effective_date(flat)
    eff_key = _date_sort_key(eff)
    is_historical_page = bool(
        re.search(r"quarter\s+ended\s+30\.06\.2018|\bjune['’]?18\b|1y\s+mclr\s+for\s+june", flat, re.I)
        or (2000 <= eff_key[0] <= 2023)
    )
    entries: Dict[str, SbiRateEntry] = {}

    def _ingest_rate_candidate(
        row_txt: str,
        rate_cells_txt: str,
        spread_hint: Optional[str] = None,
        women_concession_pct: Optional[float] = None,
        category_concessions: Optional[List[str]] = None,
        row_rate_type: Optional[str] = None,
        row_historical: bool = False,
        fallback_key: Optional[str] = None,
        allow_bare_decimals: bool = False,
    ) -> None:
        low = row_txt.lower()
        row_for_pcts = re.sub(
            r"(?:(?:\d+[- ]?(?:year|month)s?\s+)?(?:eblr|rllr|ebr|mclr))\s*[+-]\s*\d+(?:\.\d+)?%?(?:\s*(?:to|-|–)\s*\d+(?:\.\d+)?%?)?",
            "",
            rate_cells_txt,
            flags=re.I,
        )
        # Strip loan-amount currency slabs ("Up to ₹7.50 lakh", "Above Rs. 7.50 Lakh") and concession notes
        row_for_pcts = re.sub(r"(?:Rs\.?|₹|INR)\s*\d[\d,.]*\s*(?:lakhs?|lacs?|crores?|cr)?", "", row_for_pcts, flags=re.I)
        row_for_pcts = re.sub(r"\d+(?:\.\d+)?\s*%\s*(?:concession|rebate|discount)\b[^|]*", "", row_for_pcts, flags=re.I)
        pct_pat = r"(?<![\d.])(\d{1,2}\.\d{1,2})\s*%?" if allow_bare_decimals else r"(?<![\d.])(\d{1,2}\.\d{1,2})\s*%"
        pcts = [float(p) for p in re.findall(pct_pat, row_for_pcts) if 4.0 <= float(p) <= 36.0]
        if not pcts:
            return
        rkey = _infer_rate_key(low, default_key=fallback_key)
        if not rkey:
            return
        benchmark = (
            "EBLR"
            if "eblr" in low
            else ("RLLR" if "rllr" in low else ("EBR" if "ebr" in low else ("MCLR" if "mclr" in low else None)))
        )
        is_fixed = ("fixed" in low and "floating" not in low) or "with no reset" in low or "applied at the time of disbursement" in low
        is_floating = ("floating" in low or benchmark in {"EBLR", "RLLR", "EBR", "MCLR"}) and not is_fixed
        rate_type = row_rate_type or (
            "Floating / Fixed"
            if ("fixed" in low and is_floating)
            else ("Fixed" if is_fixed else ("Floating" if is_floating else None))
        )
        spread = spread_hint
        if not spread:
            m_sp = re.search(r"(?:eblr|rllr|ebr|mclr)\s*\+\s*([^|\n]{3,30})", row_txt, re.I)
            if m_sp:
                spread = m_sp.group(1).strip()

        is_hist = bool(is_historical_page or row_historical)
        existing = entries.get(rkey)
        # Never allow historical rows to contaminate active entries, and let active rows replace stale historical placeholders
        if existing is not None and not existing.is_historical and is_hist:
            return
        if existing is None or (existing.is_historical and not is_hist):
            entries[rkey] = SbiRateEntry(
                product_key=rkey,
                min_rate_pct=min(pcts),
                max_rate_pct=max(pcts),
                rate_type=rate_type,
                benchmark=benchmark,
                spread_pct=spread,
                women_concession_pct=women_concession_pct,
                effective_date=eff,
                raw_text=row_txt[:320],
                slabs=[{"description": row_txt[:180], "min_rate_pct": min(pcts), "max_rate_pct": max(pcts)}],
                category_concessions=list(category_concessions or []),
                source_url=source_url,
                is_historical=is_hist,
            )
        else:
            if existing.min_rate_pct is None or min(pcts) < existing.min_rate_pct:
                existing.min_rate_pct = min(pcts)
            if existing.max_rate_pct is None or max(pcts) > existing.max_rate_pct:
                existing.max_rate_pct = max(pcts)
            if not existing.spread_pct and spread:
                existing.spread_pct = spread
            if women_concession_pct is not None and existing.women_concession_pct is None:
                existing.women_concession_pct = women_concession_pct
            for cc in (category_concessions or []):
                if cc not in existing.category_concessions:
                    existing.category_concessions.append(cc)
            if rate_type == "Fixed" and existing.rate_type in {None, "Fixed"}:
                existing.rate_type = "Fixed"
            existing.slabs.append({"description": row_txt[:180], "min_rate_pct": min(pcts), "max_rate_pct": max(pcts)})

    src_low = (source_url or "").lower()
    table_cell_texts = {c.strip() for tbl in tables for row in tbl for c in row if c.strip()}
    for tbl in tables:
        # Check table text or its immediate preceding non-table caption/heading in lines for Fixed-with-No-Reset context
        first_cell = next((c for r in tbl for c in r if c and c.strip()), "")
        tbl_context_lines: List[str] = []
        if first_cell:
            for idx_l, ln in enumerate(lines):
                if first_cell in ln:
                    tbl_context_lines = [l for l in lines[max(0, idx_l - 3): idx_l] if l not in table_cell_texts]
                    break
        ctx_flat = " ".join(tbl_context_lines).lower()
        max_cols = max((len(r) for r in tbl), default=0)
        spread_cols: set = set()
        mclr_cols: set = set()
        eff_cols: set = set()
        girls_col: Optional[int] = None
        others_col: Optional[int] = None
        header_bm: Optional[str] = None
        table_rate_type: Optional[str] = (
            "Fixed"
            if re.search(r"fixed\s+rate[-\s]+interest\s+rate\s+applied|effective\s+interest\s+rate\s+with\s+no\s+reset", ctx_flat, re.I)
            else None
        )
        table_fallback_key: Optional[str] = default_key

        for row in tbl:
            row_low = " ".join(c.lower() for c in row if c)
            if re.search(r"fixed\s+rate[-\s]+interest\s+rate\s+applied|effective\s+interest\s+rate\s+with\s+no\s+reset", row_low, re.I):
                table_rate_type = "Fixed"
            if ("cic score" in row_low or "cibil score" in row_low) and "auto-loans" in src_low:
                table_fallback_key = "sbi car loan"

            # Skip auto_rates metadata sub-headers like: "Scheme | (3-month MCLR: 8.50%)"
            if re.match(r"^(?:scheme|product|category)\b", row[0], re.I) and any(
                re.search(r"^\(\s*(?:\d+[- ]?(?:month|year)s?\s+)?mclr\s*:", c, re.I) for c in row[1:]
            ):
                header_bm = "MCLR"
                continue

            has_pct_token = bool(re.search(r"\d{1,2}\.\d{1,2}\s*%", row_low))
            has_header_tokens = sum(
                1
                for c in dict.fromkeys(row)
                if re.search(
                    r"\b(?:scheme|particular|product|variant|category|spread|mark-?up|effective|interest|rate|roi|tenor|term\s+of\s+loan|cibil|cic|score|mclr|eblr|rllr|ebr|reset|girls?|wom[ae]n|all\s+others?|boys?)\b",
                    c,
                    re.I,
                )
            )
            if has_header_tokens >= 2 and not has_pct_token:
                if "eblr" in row_low:
                    header_bm = "EBLR"
                elif "rllr" in row_low:
                    header_bm = "RLLR"
                elif "mclr" in row_low:
                    header_bm = "MCLR"
                col_offset = max(0, max_cols - len(row)) if len(row) < max_cols else 0
                new_spread: set = set()
                new_mclr: set = set()
                new_eff: set = set()
                for idx, col in enumerate(row):
                    cl = col.lower()
                    aligned_idx = idx + col_offset
                    if "girl" in cl or "women" in cl:
                        girls_col = aligned_idx
                        new_eff.add(aligned_idx)
                    elif "all other" in cl or cl.strip() in {"others", "other students", "boys"}:
                        others_col = aligned_idx
                        new_eff.add(aligned_idx)
                    elif "spread" in cl or "mark-up" in cl or "markup" in cl or "crp" in cl:
                        new_spread.add(aligned_idx)
                    elif any(tok in cl for tok in ("effective", "revised rate", "rate of interest", "interest rate", "roi", "w.e.f")):
                        new_eff.add(aligned_idx)
                    elif any(tok in cl for tok in ("mclr", "eblr", "rllr", "ebr", "reset")):
                        new_mclr.add(aligned_idx)
                if new_spread:
                    spread_cols = new_spread
                if new_mclr:
                    mclr_cols = new_mclr
                if new_eff:
                    eff_cols = new_eff
                continue

            row_txt = " | ".join(c for c in dict.fromkeys(row) if c)
            if not row_txt:
                continue
            if header_bm and header_bm.lower() not in row_txt.lower():
                row_txt = f"{row_txt} ({header_bm})"
            if table_rate_type == "Fixed" and "fixed" not in row_txt.lower():
                row_txt = f"{row_txt} (Fixed)"

            # Detect stale 7.00% legacy MCLR tables (e.g. sec_rates Gold Loan 7.00% MCLR subtable)
            row_historical = False
            if mclr_cols:
                mclr_vals = [
                    float(p)
                    for i in mclr_cols
                    if i < len(row)
                    for p in re.findall(r"(\d{1,2}\.\d{1,2})", row[i])
                    if 4.0 <= float(p) <= 15.0
                ]
                if mclr_vals and max(mclr_vals) <= 7.50:
                    row_historical = True

            # Extract women/girl concession on dual-column tables (edu_rates)
            row_women_conc: Optional[float] = None
            if girls_col is not None and others_col is not None and girls_col < len(row) and others_col < len(row):
                g_pcts = [float(p) for p in re.findall(r"(\d{1,2}\.\d{1,2})", row[girls_col]) if 4.0 <= float(p) <= 36.0]
                o_pcts = [float(p) for p in re.findall(r"(\d{1,2}\.\d{1,2})", row[others_col]) if 4.0 <= float(p) <= 36.0]
                if g_pcts and o_pcts:
                    diff = round(min(o_pcts) - min(g_pcts), 2)
                    if 0.05 <= diff <= 2.50:
                        row_women_conc = diff

            row_cat_concs: List[str] = []
            if "electric" in row_txt.lower() and re.search(r"concession|0\.50\s*%", row_txt, re.I):
                row_cat_concs.append(_clean_text(row_txt)[:180])

            spread_hint = " | ".join(row[i] for i in sorted(spread_cols) if i < len(row) and row[i]).strip() or None
            if eff_cols:
                rate_cells = [row[i] for i in sorted(eff_cols) if i < len(row) and row[i]]
            elif spread_cols or mclr_cols:
                skip_cols = spread_cols | mclr_cols
                rate_cells = [row[i] for i in range(len(row)) if i not in skip_cols and row[i]]
            else:
                rate_cells = row
            rate_cells_txt = " | ".join(rate_cells) if rate_cells else row_txt
            _ingest_rate_candidate(
                row_txt,
                rate_cells_txt,
                spread_hint=spread_hint,
                women_concession_pct=row_women_conc,
                category_concessions=row_cat_concs,
                row_rate_type=table_rate_type,
                row_historical=row_historical,
                fallback_key=table_fallback_key,
                allow_bare_decimals=bool(eff_cols),
            )

    # Also inspect prose sentences outside table cells (e.g., footnotes / bullet schemes)
    for ln in lines:
        if ln.strip() in table_cell_texts or "|" in ln:
            continue
        if "%" in ln and re.search(r"p\.?\s*a\.?|interest|rate|scheme", ln, re.I) and "spread" not in ln.lower():
            _ingest_rate_candidate(ln, ln, fallback_key=default_key)

    return {
        "effective_date": eff,
        "entries": entries,
        "source_url": source_url,
        "is_historical": is_historical_page,
    }


def parse_sbi_agri_rates_pdf(pdf_bytes: bytes, source_url: Optional[str] = None) -> Dict[str, Any]:
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text or "").strip()
    eff = parse_pdf_effective_date(text)
    entries: Dict[str, SbiRateEntry] = {}

    candidate_rows: List[str] = []
    for tbl in extracted.tables:
        for row in tbl:
            rt = " | ".join(c for c in row if c)
            if rt:
                candidate_rows.append(rt)
    for ln in (extracted.text or "").splitlines():
        cl = _clean_text(ln)
        if cl:
            candidate_rows.append(cl)

    for row in candidate_rows:
        low = row.lower()
        # Skip benchmark reference header rows ("MCLR (as on 15.10.2026) 7.85 ...", "EBLR 8.15+CRP", "RLRR 7.75+CRP")
        if (
            re.match(r"^(?:MCLR\s*\(|EBLR\s*\(|RLRR\b|Tenor\b|SBI\s+AGRI\s+RATE)", row, re.I)
            or "+crp" in low
            or ("7.85" in low and "8.85" in low and "8.95" in low)
        ):
            continue

        # Clean benchmark+spread, interest subvention, and standalone spread clauses before reading effective %
        row_for_pcts = re.sub(
            r"(?:\d+[- ]?(?:year|month|y|m)?\s*)?(?:eblr|rllr|ebr|mclr)\s*[+-]\s*\d+(?:\.\d+)?\s*(?:%|bps)?",
            "",
            row,
            flags=re.I,
        )
        row_for_pcts = re.sub(
            r"\b(?:interest\s+subvention|subvention|subsidy|margin)\b[^|;]*(?:\d+(?:\.\d+)?\s*%)?",
            "",
            row_for_pcts,
            flags=re.I,
        )

        # Effective rates either carry explicit '%' (when row is not a bare Spread-only spec) OR sit in a Fix(ed) Rate column/value
        pcts = [float(p) for p in re.findall(r"(?<![\d.+])(\d{1,2}\.\d{1,2})\s*%", row_for_pcts) if 4.0 <= float(p) <= 24.0]
        m_fix = re.search(r"\bfix(?:ed)?\s*rate\s*(?:\|\s*0\s*\|)?\s*(\d{1,2}\.\d{1,2})\b", row_for_pcts, re.I)
        if m_fix:
            fv = float(m_fix.group(1))
            if 4.0 <= fv <= 24.0 and fv not in pcts:
                pcts.append(fv)

        # Extract spread metadata (without turning bare spread like "3.5" or "4.35" into an effective min_rate_pct)
        benchmark = "EBLR" if "eblr" in low else ("EBR" if "ebr" in low else ("MCLR" if "mclr" in low else None))
        spread_str: Optional[str] = None
        m_sp = re.search(r"(?:1Y\s*MCLR|MCLR|EBLR|EBR)\s*\+\s*(\d+(?:\.\d+)?\s*(?:%|bps))", row, re.I)
        if m_sp:
            spread_str = m_sp.group(1).strip()

        rkey = _infer_rate_key(
            low,
            default_key="kisan credit card" if any(w in low for w in ("crop loan", "kcc", "kisan credit")) else None,
        )
        if not rkey:
            continue
        if not pcts and not spread_str:
            continue

        is_fixed = "fix rate" in low or "fixed" in low
        rate_type = "Fixed" if (is_fixed and not benchmark) else ("Floating" if benchmark else ("Fixed" if is_fixed else None))

        existing = entries.get(rkey)
        if existing is None:
            entries[rkey] = SbiRateEntry(
                product_key=rkey,
                min_rate_pct=min(pcts) if pcts else None,
                max_rate_pct=max(pcts) if pcts else None,
                rate_type=rate_type,
                benchmark=benchmark,
                spread_pct=spread_str,
                effective_date=eff,
                raw_text=row[:320],
                slabs=[{"description": row[:180], "min_rate_pct": min(pcts), "max_rate_pct": max(pcts)}] if pcts else [],
                source_url=source_url,
            )
        else:
            if pcts:
                lo, hi = min(pcts), max(pcts)
                if existing.min_rate_pct is None or lo < existing.min_rate_pct:
                    existing.min_rate_pct = lo
                if existing.max_rate_pct is None or hi > existing.max_rate_pct:
                    existing.max_rate_pct = hi
                existing.slabs.append({"description": row[:180], "min_rate_pct": lo, "max_rate_pct": hi})
            if spread_str and not existing.spread_pct:
                existing.spread_pct = spread_str
            if benchmark and not existing.benchmark:
                existing.benchmark = benchmark

    return {
        "effective_date": eff,
        "entries": entries,
        "parser_used": extracted.parser_used,
        "page_count": extracted.page_count,
        "source_url": source_url,
    }


def parse_sbi_processing_fees_html(html: str, source_url: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    lines, tables = _extract_scoped_html_lines(html)
    fees_by_key: Dict[str, Dict[str, Any]] = {}
    for tbl in tables:
        for row in tbl:
            if len(row) < 2:
                continue
            scheme_name = row[0].strip()
            fee_desc = " | ".join(row[1:]).strip()
            if not scheme_name or scheme_name.lower() in {"scheme name", "scheme", "sr no", "s. no"}:
                continue
            rkey = _infer_rate_key(scheme_name) or scheme_name.lower()
            pct_fees, fixed_fees = _split_fixed_vs_percentage_charges([fee_desc])
            gst_app, gst_note = _extract_sbi_gst_details(fee_desc)
            fees_by_key[rkey] = {
                "scheme": scheme_name,
                "processing_fees": fee_desc[:400],
                "percentage_fees": pct_fees,
                "fixed_fees": fixed_fees,
                "gst_applicable": gst_app,
                "gst_note": gst_note,
                "source_url": source_url,
            }
    return fees_by_key


def parse_sbi_penal_charges_html(html: str, source_url: Optional[str] = None) -> Dict[str, Any]:
    lines, _ = _extract_scoped_html_lines(html)
    if not lines:
        return {}
    penal_lines: List[str] = []
    general_prepay_lines: List[str] = []
    auto_prepay_lines: List[str] = []

    in_auto_section = False
    for ln in lines:
        low = ln.lower()
        if "auto loan" in low or "car loan" in low or "two wheeler" in low:
            in_auto_section = True
        elif re.match(r"^(?:penal\s+interest|home\s+loan|personal\s+loan|education\s+loan|gold\s+loan)\b", low):
            in_auto_section = False

        if re.search(r"penal\s+interest|overdue|irregularity", low) and not in_auto_section:
            penal_lines.append(ln)
        elif re.search(r"pre[- ]?payment|foreclosure|prepaid", low):
            if in_auto_section or "auto loan" in low or "car loan" in low:
                auto_prepay_lines.append(ln)
            else:
                general_prepay_lines.append(ln)

    penal_gst_app, penal_gst_note = _extract_sbi_gst_details(*penal_lines, *general_prepay_lines)
    auto_gst_app, auto_gst_note = _extract_sbi_gst_details(*auto_prepay_lines)
    return {
        "penal_charges": " | ".join(penal_lines[:3])[:320] if penal_lines else None,
        "prepayment_charges": " | ".join(general_prepay_lines[:3])[:320] if general_prepay_lines else None,
        "gst_applicable": penal_gst_app,
        "gst_note": penal_gst_note,
        "auto_prepayment_charges": " | ".join(auto_prepay_lines[:3])[:320] if auto_prepay_lines else None,
        "auto_gst_applicable": auto_gst_app,
        "auto_gst_note": auto_gst_note,
        "source_url": source_url,
    }


def parse_sbi_credit_card_kfs_pdf(pdf_bytes: bytes, source_url: Optional[str] = None) -> Dict[str, Any]:
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text or "").strip()
    info: Dict[str, Any] = {
        "effective_date": parse_pdf_effective_date(text),
        "parser_used": extracted.parser_used,
        "finance_charge_raw": None,
        "interest_free_period_raw": None,
        "min_rate_pct": None,
        "max_rate_pct": None,
        "fees_raw": None,
        "gst_applicable": None,
        "gst_note": None,
        "source_url": source_url,
    }
    if not text:
        return info

    fc = re.search(
        r"(?:Finance\s+Charges|Interest\s+Charges|Rate\s+of\s+Interest).{0,260}?(?:\d+(?:\.\d+)?\s*%\s*(?:p\.?\s*m\.?|p\.?\s*a\.?|per\s+month|per\s+annum)).{0,220}?(?=(?<!\d)(?<!p)(?<!m)(?<!a)\.(?:\s|$)|$)",
        text,
        re.I,
    )
    if fc:
        frag = fc.group(0)[:340].strip()
        info["finance_charge_raw"] = frag
        pa_pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:p\.?\s*a\.?|per\s+annum)", frag, re.I)]
        if pa_pcts:
            info["min_rate_pct"] = min(pa_pcts)
            info["max_rate_pct"] = max(pa_pcts)
        else:
            pm_pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:p\.?\s*m\.?|per\s+month)", frag, re.I)]
            if pm_pcts:
                info["min_rate_pct"] = round(min(pm_pcts) * 12, 2)
                info["max_rate_pct"] = round(max(pm_pcts) * 12, 2)

    ifp = re.search(r"interest[- ]free\s+(?:credit\s+)?period[^.]{0,180}\.", text, re.I)
    if ifp:
        info["interest_free_period_raw"] = ifp.group(0).strip()

    fee_matches = re.findall(
        r"(?:Joining\s+Fee|Annual\s+Fee|Cash\s+Advance\s+Fee|Late\s+Payment\s+Fee|Over[- ]?limit\s+Fee)[^.]{0,180}\.",
        text,
        re.I,
    )
    if fee_matches:
        info["fees_raw"] = " | ".join(fee_matches[:4])[:450]

    gst_app, gst_note = _extract_sbi_gst_details(info["fees_raw"], info["finance_charge_raw"], text[:2000])
    info["gst_applicable"] = gst_app
    info["gst_note"] = gst_note
    return info


def parse_sbi_product_pdf(
    pdf_bytes: bytes,
    url: str,
    categories: List[str],
    verified_at: str,
    fallback_title: Optional[str] = None,
) -> Optional[LoanProductRecord]:
    extracted = extract_pdf_content(pdf_bytes)
    if extracted.error and not extracted.text:
        return None

    canon_url = sbi_canonicalize_url(url)
    raw_lines: List[str] = []
    for tbl in extracted.tables:
        for row in tbl:
            txt = " | ".join(c for c in row if c)
            if txt:
                raw_lines.append(txt)
    for ln in (extracted.text or "").splitlines():
        cl = _clean_text(ln)
        if cl:
            raw_lines.append(cl)
    if not raw_lines:
        return None

    flat_text = " ".join(raw_lines)
    title = fallback_title or urlparse(canon_url).path.rsplit("/", 1)[-1].replace(".pdf", "").replace("_", " ").replace("-", " ").title()

    elig_lines = [ln for ln in raw_lines if re.search(r"eligib|applicant|citizen|cibil|credit\s+score|salaried|self[- ]employed", ln, re.I)][:8]
    doc_lines = [ln for ln in raw_lines if re.search(r"kyc|aadhaar|pan\b|passport|salary\s+slip|itr|document|statement|title\s+deed", ln, re.I)][:10]
    fee_lines = [ln for ln in raw_lines if re.search(r"processing\s+(?:fee|charge)|annual\s+fee|joining\s+fee|foreclosure|pre[- ]?payment|penal|gst", ln, re.I)][:6]
    quantum_lines = [ln for ln in raw_lines if re.search(r"quantum|loan\s+amount|limit|maximum|minimum|lakh|crore|rs\.|₹", ln, re.I)][:8]
    repay_lines = [
        ln
        for ln in raw_lines
        if (
            re.search(r"repayment|tenure|moratorium|pre[- ]?payment|foreclosure", ln, re.I)
            or (
                re.search(r"\b(?:months|years)\b", ln, re.I)
                and not re.search(r"\b(?:age|aged|old|experience|continuity|vintage)\b", ln, re.I)
            )
        )
    ][:6]
    rate_lines = [ln for ln in raw_lines if re.search(r"interest|eblr|rllr|ebr|mclr|%|p\.a\.|p\.m\.", ln, re.I)][:8]

    age_limits = _parse_sbi_age_limits(flat_text, source_url=canon_url)
    income_limits = _parse_sbi_income_limits(flat_text)
    loan_amount = _extract_sbi_loan_amount(quantum_lines, raw_lines, loan_name=title)
    interest_rate = _parse_sbi_interest_info(rate_lines)
    repayment_tenure = parse_repayment_tenure(repay_lines, faq_and_feature_lines=raw_lines)
    charges_info = _parse_sbi_charges(fee_lines, raw_lines)
    collateral_info = _extract_sbi_collateral_info(raw_lines)
    docs_breakdown = _categorize_documents(doc_lines)
    emp_types, target_cust, cibil_req, exp_req = _extract_employment_and_customer_details(
        elig_lines, raw_lines[:4], raw_lines, categories
    )
    special_features = _extract_special_features([], raw_lines, elig_lines, rate_lines, [], [])
    special_benefits = _extract_sbi_special_benefits([], raw_lines, repay_lines, [], [], special_features, interest_rate)
    eff_date = parse_pdf_effective_date(flat_text)

    field_sources: Dict[str, str] = {"basic_info": canon_url}
    if age_limits.data_status == "verified":
        field_sources["age_limits"] = canon_url
    if income_limits.raw_text:
        field_sources["income_limits"] = canon_url
    if loan_amount.raw_text or loan_amount.max_amount_inr or loan_amount.no_upper_limit:
        field_sources["loan_amount"] = canon_url
    if interest_rate.min_rate_pct is not None or interest_rate.raw_text:
        field_sources["interest_rate"] = canon_url
    if charges_info.processing_fees:
        field_sources["processing_fees"] = canon_url
    if special_benefits:
        field_sources["special_benefits"] = canon_url

    rec = LoanProductRecord(
        product_id=sbi_product_id(canon_url, title),
        bank=SBI_BANK_ID,
        bank_name=SBI_BANK_NAME,
        loan_name=title,
        primary_category=categories[0],
        category_tags=list(dict.fromkeys(categories)),
        description=" ".join(raw_lines[:3])[:650] or None,
        loan_purpose=" ".join(raw_lines[:2])[:400] or None,
        target_customers=target_cust,
        eligibility_criteria=elig_lines or None,
        employment_types=emp_types,
        credit_score_requirement=cibil_req,
        experience_requirement=exp_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=loan_amount,
        interest_rate=interest_rate,
        repayment_tenure=repayment_tenure,
        processing_fees=charges_info.processing_fees,
        charges=charges_info,
        special_benefits=special_benefits,
        special_features=special_features,
        collateral_requirements=collateral_info,
        required_documents=doc_lines or None,
        documents_breakdown=docs_breakdown,
        source_urls=[canon_url],
        source_pdfs=[canon_url],
        field_sources=field_sources,
        extraction_method=f"pdf_{extracted.parser_used}",
        published_effective_date=eff_date,
        verified_at=verified_at,
    )
    rec.compute_missing_fields()
    return rec


def match_sbi_rate_entry(
    loan_name: str,
    category_tags: List[str],
    registry: SbiRateAndChargeRegistry,
) -> Optional[SbiRateEntry]:
    low = loan_name.lower()
    rkey = _infer_rate_key(loan_name)
    if rkey and rkey in registry.scheme_rates:
        cand = registry.scheme_rates[rkey]
        if not cand.is_historical:
            return cand
    for candidate_key, entry in registry.scheme_rates.items():
        if entry.is_historical:
            continue
        # Never allow Car/Auto Loan schemes to match Home Loan or vice versa
        if candidate_key == "home loan" and any(k in low for k in ("car loan", "auto loan", "loyalty car")):
            continue
        if "car loan" in candidate_key and "home loan" in low and "car" not in low:
            continue
        if candidate_key in low or low in candidate_key:
            return entry
    # Only fall back by category if product name did not resolve to its own distinct scheme key
    if rkey is None:
        is_secured_or_od = any(w in low for w in ("deposit", "overdraft", "over-draft", "od ", "security", "securities", "bond", "insurance", "nsc", "kvp", "mutual fund"))
        is_business_or_agri = ("business" in category_tags or "agriculture" in category_tags)
        tag_fallback = {
            "home": "home loan",
            "education": "sbi student loan",
            "gold": "gold loan",
            "agriculture": "kisan credit card",
            "business": "cgtmse",
        }
        if not is_secured_or_od:
            tag_fallback["personal"] = "xpress credit"
        if not is_business_or_agri:
            tag_fallback["vehicle"] = "sbi car loan"
        for t in category_tags:
            fk = tag_fallback.get(t)
            if fk and fk in registry.scheme_rates and not registry.scheme_rates[fk].is_historical:
                return registry.scheme_rates[fk]
    return None


def enrich_sbi_product(
    record: LoanProductRecord,
    registry: SbiRateAndChargeRegistry,
    all_conflicts: List[Dict[str, Any]],
) -> None:
    """Enrich an SBI LoanProductRecord with centralized EBLR/MCLR, scheme ROI, processing fees, penal charges, and Card KFS."""
    matched_rate = match_sbi_rate_entry(record.loan_name, record.category_tags, registry)
    if matched_rate and not matched_rate.is_historical:
        page_date_key = _date_sort_key(record.interest_rate.effective_date)
        table_date_key = _date_sort_key(matched_rate.effective_date)
        page_is_strictly_newer = (
            page_date_key > (0, 0, 0)
            and table_date_key > (0, 0, 0)
            and page_date_key > table_date_key
            and record.interest_rate.min_rate_pct is not None
        )
        had_no_page_rate = record.interest_rate.min_rate_pct is None and record.interest_rate.max_rate_pct is None

        if matched_rate.min_rate_pct is not None:
            conflict = record_rate_conflict_if_any(
                record=record,
                page_min=record.interest_rate.min_rate_pct,
                page_max=record.interest_rate.max_rate_pct,
                table_min=matched_rate.min_rate_pct,
                table_max=matched_rate.max_rate_pct,
                table_source_url=matched_rate.source_url,
                table_eff_date=matched_rate.effective_date,
            )
            if conflict:
                if page_is_strictly_newer:
                    conflict["resolution"] = f"kept_newer_product_page_schedule ({record.interest_rate.effective_date} > {matched_rate.effective_date})"
                    all_conflicts.append(conflict)
                else:
                    all_conflicts.append(conflict)
                    record.interest_rate.min_rate_pct = matched_rate.min_rate_pct
                    record.interest_rate.max_rate_pct = matched_rate.max_rate_pct
                    if matched_rate.effective_date:
                        record.interest_rate.effective_date = matched_rate.effective_date
            else:
                if record.interest_rate.min_rate_pct is None:
                    record.interest_rate.min_rate_pct = matched_rate.min_rate_pct
                if record.interest_rate.max_rate_pct is None:
                    record.interest_rate.max_rate_pct = matched_rate.max_rate_pct

        if matched_rate.rate_type and (not record.interest_rate.rate_type or (not page_is_strictly_newer and had_no_page_rate)):
            record.interest_rate.rate_type = matched_rate.rate_type
        if matched_rate.benchmark and not record.interest_rate.benchmark:
            record.interest_rate.benchmark = matched_rate.benchmark
        if matched_rate.spread_pct and not record.interest_rate.spread_pct:
            record.interest_rate.spread_pct = matched_rate.spread_pct
        if matched_rate.women_concession_pct is not None and record.interest_rate.women_concession_pct is None:
            record.interest_rate.women_concession_pct = matched_rate.women_concession_pct
        if matched_rate.effective_date and not record.interest_rate.effective_date:
            record.interest_rate.effective_date = matched_rate.effective_date
        if matched_rate.raw_text:
            if not record.interest_rate.raw_text:
                record.interest_rate.raw_text = matched_rate.raw_text
            elif had_no_page_rate and matched_rate.raw_text not in record.interest_rate.raw_text:
                record.interest_rate.raw_text = f"{matched_rate.raw_text} | {record.interest_rate.raw_text}"[:500]
        if matched_rate.slabs and not record.interest_rate.rate_slabs:
            record.interest_rate.rate_slabs = matched_rate.slabs
        if matched_rate.category_concessions:
            for conc in matched_rate.category_concessions:
                if conc not in record.interest_rate.category_concessions:
                    record.interest_rate.category_concessions.append(conc)
        if matched_rate.source_url:
            cu = sbi_canonicalize_url(matched_rate.source_url)
            if cu not in record.source_urls:
                record.source_urls.append(cu)
            if not page_is_strictly_newer and (had_no_page_rate or matched_rate.min_rate_pct is not None):
                record.field_sources["interest_rate"] = cu
            else:
                record.field_sources.setdefault("interest_rate", cu)
        if "rate_table" not in record.extraction_method:
            record.extraction_method = f"{record.extraction_method}+rate_table"

        # Propagate verified concessions / rebates from centralized rate schedules into special_benefits
        conc_notes: List[str] = []
        if matched_rate.women_concession_pct is not None:
            conc_notes.append(f"{matched_rate.women_concession_pct:.2f}% interest rate concession for girl students / women borrowers")
        for conc in matched_rate.category_concessions:
            if any(w in conc.lower() for w in ("concession", "rebate", "discount", "waiver", "subsidy", "electric")):
                conc_notes.append(conc)
        if conc_notes:
            existing_b = list(record.special_benefits or [])
            seen_b = {b.lower() for b in existing_b}
            added_b = False
            for cn in conc_notes:
                if cn.lower() not in seen_b:
                    seen_b.add(cn.lower())
                    existing_b.append(cn)
                    added_b = True
            if existing_b:
                record.special_benefits = existing_b[:8]
                if added_b and matched_rate.source_url:
                    record.field_sources.setdefault("special_benefits", sbi_canonicalize_url(matched_rate.source_url))

    # Refresh top-level effective date from active interest rate schedule
    if record.interest_rate.effective_date:
        if not record.published_effective_date or _date_sort_key(record.interest_rate.effective_date) > _date_sort_key(record.published_effective_date):
            record.published_effective_date = record.interest_rate.effective_date
    elif not record.published_effective_date:
        record.published_effective_date = registry.effective_date

    # Credit Card KFS enrichment (only for actual credit card products, not general OD/Mudra/supply-chain credit lines)
    low_card_name = record.loan_name.lower()
    if (
        ("credit card" in low_card_name or "sbi card" in low_card_name or any("sbicard.com" in u.lower() for u in record.source_urls))
        and "kisan" not in low_card_name
        and "overdraft" not in low_card_name
        and "over-draft" not in low_card_name
        and registry.credit_card_kfs
    ):
        kfs = registry.credit_card_kfs
        if record.interest_rate.min_rate_pct is None:
            record.interest_rate.min_rate_pct = kfs.get("min_rate_pct")
        if record.interest_rate.max_rate_pct is None:
            record.interest_rate.max_rate_pct = kfs.get("max_rate_pct")
        if not record.interest_rate.raw_text and kfs.get("finance_charge_raw"):
            record.interest_rate.raw_text = kfs["finance_charge_raw"]
        if not record.processing_fees and kfs.get("fees_raw"):
            record.processing_fees = kfs["fees_raw"]
            record.charges.processing_fees = kfs["fees_raw"]
        if not record.repayment_tenure.raw_text and kfs.get("interest_free_period_raw"):
            record.repayment_tenure.raw_text = kfs["interest_free_period_raw"]
        kfs_src = kfs.get("source_url") or SBI_RATE_PAGE_URLS["credit_card_kfs_pdf"]
        if kfs.get("interest_free_period_raw"):
            existing_b = list(record.special_benefits or [])
            if kfs["interest_free_period_raw"] not in existing_b:
                existing_b.append(kfs["interest_free_period_raw"])
                record.special_benefits = existing_b[:8]
                record.field_sources.setdefault("special_benefits", sbi_canonicalize_url(kfs_src))
        if kfs.get("gst_applicable") and not record.charges.gst_applicable:
            record.charges.gst_applicable = kfs["gst_applicable"]
            record.charges.gst_note = record.charges.gst_note or kfs.get("gst_note")
        record.field_sources.setdefault("interest_rate", sbi_canonicalize_url(kfs_src))

    # Processing fees match from official /processing-fees table
    fee_key = _infer_rate_key(record.loan_name)
    matched_fee = registry.processing_fees.get(fee_key) if fee_key else None
    if not matched_fee:
        low_name = record.loan_name.lower()
        for fk, fdata in registry.processing_fees.items():
            if fk in low_name or low_name in fk:
                matched_fee = fdata
                break
    if matched_fee:
        if not record.processing_fees and matched_fee.get("processing_fees"):
            record.processing_fees = matched_fee["processing_fees"]
            record.charges.processing_fees = record.charges.processing_fees or matched_fee["processing_fees"]
        if matched_fee.get("gst_applicable") and not record.charges.gst_applicable:
            record.charges.gst_applicable = True
            record.charges.gst_note = record.charges.gst_note or matched_fee.get("gst_note")
        if matched_fee.get("source_url"):
            record.field_sources.setdefault("processing_fees", sbi_canonicalize_url(matched_fee["source_url"]))

    # Penal & prepayment charges enrichment (strictly isolate Auto Loans charges to vehicle loans)
    if registry.penal_charges:
        pc = registry.penal_charges
        if not record.charges.penal_charges and pc.get("penal_charges"):
            record.charges.penal_charges = pc["penal_charges"]
        if pc.get("gst_applicable") and not record.charges.gst_applicable:
            record.charges.gst_applicable = True
            record.charges.gst_note = record.charges.gst_note or pc.get("gst_note")
        is_auto_loan = (
            any("/auto-loans/" in u.lower() for u in record.source_urls)
            or (
                any(k in low_card_name for k in ("car loan", "auto loan", "two wheeler", "two-wheeler", "super bike"))
                and "sme" not in low_card_name
                and "tractor" not in low_card_name
                and "commercial vehicle" not in low_card_name
                and "fleet" not in low_card_name
            )
        )
        if is_auto_loan and pc.get("auto_prepayment_charges"):
            if not record.charges.other_charges:
                record.charges.other_charges = pc["auto_prepayment_charges"]
            elif "pre-payment" not in record.charges.other_charges.lower() and "foreclosure" not in record.charges.other_charges.lower():
                record.charges.other_charges = f"{record.charges.other_charges} | {pc['auto_prepayment_charges']}"[:380]
            if not record.repayment_tenure.foreclosure_charges and not re.search(r"nil|zero|no\s+pre", record.repayment_tenure.raw_text or "", re.I):
                record.repayment_tenure.foreclosure_charges = pc["auto_prepayment_charges"]
            if pc.get("auto_gst_applicable") and not record.charges.gst_applicable:
                record.charges.gst_applicable = True
                record.charges.gst_note = record.charges.gst_note or pc.get("auto_gst_note")

    # Ensure GST status stays consistent if any charge field notes GST
    if not record.charges.gst_applicable:
        gst_app, gst_note = _extract_sbi_gst_details(
            record.charges.processing_fees,
            record.charges.documentation_charges,
            record.charges.administrative_charges,
            record.charges.penal_charges,
            record.charges.other_charges,
        )
        if gst_app:
            record.charges.gst_applicable = gst_app
            record.charges.gst_note = record.charges.gst_note or gst_note

    # Women / Disability tagging based strictly on verified scheme text
    combined = " ".join(
        [
            record.loan_name,
            record.description or "",
            " ".join(record.eligibility_criteria or []),
            " ".join(record.special_benefits or []),
        ]
    ).lower()
    if (
        any(k in combined for k in ("women entrepreneur", "women borrower", "stand-up india", "stand up india", "sbi asmita", "mahila", "girl student"))
        or record.interest_rate.women_concession_pct is not None
    ):
        if "women" not in record.category_tags:
            record.category_tags.append("women")
    if any(k in combined for k in ("divyang", "differently abled", "persons with disabilities", "nhfdc")):
        if "disability" not in record.category_tags:
            record.category_tags.append("disability")

    record.compute_missing_fields()
