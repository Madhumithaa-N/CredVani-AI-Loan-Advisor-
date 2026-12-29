"""BeautifulSoup HTML parsers tailored for Indian Overseas Bank's Liferay portal."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from .config import (
    ALLOWED_HOSTS,
    DIRECTORY_ONLY_SLUGS,
    EXCLUDED_URL_SUBSTRINGS,
    LOAN_URL_KEYWORDS,
)
from .models import (
    ApplicationInfo,
    ChargesInfo,
    CollateralRequirements,
    DocumentsBreakdown,
    InterestRateInfo,
    LoanProduct,
    RateSlab,
    SpecialFeatures,
)
from .normalizer import (
    classify_categories,
    clean_text,
    dedup_list,
    extract_credit_score,
    extract_employment_types,
    extract_experience_requirement,
    extract_last_updated_date,
    make_product_id,
    parse_age_limits,
    parse_income_limits,
    parse_interest_rate_text,
    parse_loan_amount,
    parse_repayment_tenure,
)


def canonicalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    # Preserve only safe pagination query params if present
    keep_query = ""
    if parsed.query and any(k in parsed.query.lower() for k in ("page=", "cur=", "start=")):
        keep_query = parsed.query
    return urlunparse(("https", (parsed.hostname or "www.iob.bank.in").lower(), path, "", keep_query, ""))


def url_slug(url: str) -> str:
    path = urlparse(url).path.strip("/")
    parts = [p for p in path.split("/") if p]
    if parts and parts[0].lower() == "en":
        parts = parts[1:]
    return parts[-1].lower() if parts else ""


def is_candidate_loan_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        return False
    low = url.lower()
    if any(ex in low for ex in EXCLUDED_URL_SUBSTRINGS):
        return False
    slug = url_slug(url)
    if slug in DIRECTORY_ONLY_SLUGS:
        return False
    return any(kw in low for kw in LOAN_URL_KEYWORDS)


def detect_js_rendered(html: str, main_text: str) -> bool:
    low = html.lower()
    if len(main_text) < 120 and ("__next_data__" in low or "id=\"root\"" in low or "id=\"app\"" in low or "enable javascript" in low):
        return True
    return False


def _strip_noise(container: Tag) -> None:
    """Remove boilerplate, scripts, navigation chrome, and embedded EMI calculator widgets."""
    for el in container.find_all(["script", "style", "noscript", "svg", "iframe", "form"]):
        el.decompose()

    # Remove embedded EMI Calculator blocks so slider bounds (0.5%-15%, ₹1L-₹1Cr) never pollute real product terms
    for block in list(container.find_all(["section", "div"])):
        if block.decomposed:
            continue
        cls_id = " ".join(block.get("class") or []) + " " + str(block.get("id") or "")
        cls_low = cls_id.lower()
        if any(k in cls_low for k in ("emi-calc", "emicalc", "calculator-widget", "breadcrumb", "cookie", "consent", "chatbot", "bhashini")):
            block.decompose()
            continue
        # Text heuristic for IOB's inline EMI calculator card
        txt = block.get_text(" ", strip=True)
        if (
            len(txt) < 600
            and "Simplify Your Financial Planning" in txt
            and "Your Monthly EMI" in txt
        ):
            block.decompose()


def _get_main_container(soup: BeautifulSoup) -> Tag:
    main = (
        soup.find(id="main-content")
        or soup.find("main")
        or soup.find(class_="journal-content-article")
        or soup.body
        or soup
    )
    return main


def discover_internal_links(html: str, page_url: str) -> Tuple[List[str], List[str]]:
    """Return (loan_product_urls, pagination_urls) discovered on an IOB page."""
    soup = BeautifulSoup(html, "html.parser")
    main = _get_main_container(soup)

    product_urls: Set[str] = set()
    pagination_urls: Set[str] = set()

    for a in main.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_url = urljoin(page_url, href)
        canon = canonicalize_url(abs_url)

        rel = " ".join(a.get("rel") or []).lower()
        aria = (a.get("aria-label") or "").lower()
        lbl = clean_text(a.get_text(" ", strip=True)).lower()
        if (
            "next" in rel
            or "next page" in aria
            or lbl in ("next", "next >", "»")
            or any(k in canon.lower() for k in ("?page=", "&page=", "cur="))
        ):
            parsed = urlparse(canon)
            if (parsed.hostname or "").lower() in ALLOWED_HOSTS:
                pagination_urls.add(canon)
                continue

        if is_candidate_loan_url(canon):
            product_urls.add(canon)

    return sorted(product_urls), sorted(pagination_urls)


# --- Rate Benchmark & Official Lending Rate Schedule Parsers ---

def parse_benchmark_rates(html: str, source_url: str) -> Dict[str, Any]:
    """Extract RLLR, Repo Rate, Base Rate, MCLR tenors, and effective dates from lending-rates-mclr."""
    soup = BeautifulSoup(html, "html.parser")
    main = _get_main_container(soup)
    text = clean_text(main.get_text(" | ", strip=True))
    result: Dict[str, Any] = {
        "rllr_pct": None,
        "repo_rate_pct": None,
        "base_rate_pct": None,
        "mclr_overnight_pct": None,
        "mclr_1m_pct": None,
        "mclr_3m_pct": None,
        "mclr_6m_pct": None,
        "mclr_1yr_pct": None,
        "mclr_2yr_pct": None,
        "mclr_3yr_pct": None,
        "effective_date": extract_last_updated_date(text),
        "source_url": source_url,
    }

    m = re.search(r"effective\s+rllr\s+(?:will\s+be|is)\s+(\d{1,2}\.\d{1,2})\s*%", text, re.IGNORECASE)
    if m:
        result["rllr_pct"] = float(m.group(1))
    m = re.search(r"effective\s+base\s+rate\s+(?:will\s+be|is)\s+(\d{1,2}\.\d{1,2})\s*%", text, re.IGNORECASE)
    if m:
        result["base_rate_pct"] = float(m.group(1))

    for table in main.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            label = cells[0].lower()
            val_str = cells[-1].replace("%", "").strip()
            try:
                val = float(val_str)
            except ValueError:
                continue
            if not (1.0 <= val <= 25.0):
                continue
            if "repo linked" in label or "rllr" in label:
                result["rllr_pct"] = val
            elif "repo rate" in label:
                result["repo_rate_pct"] = val
            elif "overnight" in label:
                result["mclr_overnight_pct"] = val
            elif "one - month" in label or "one-month" in label or "1 month" in label:
                result["mclr_1m_pct"] = val
            elif "three - month" in label or "three-month" in label or "3 month" in label:
                result["mclr_3m_pct"] = val
            elif "six - month" in label or "six-month" in label or "6 month" in label:
                result["mclr_6m_pct"] = val
            elif "one year" in label or "1 year" in label:
                result["mclr_1yr_pct"] = val
            elif "two year" in label or "2 year" in label:
                result["mclr_2yr_pct"] = val
            elif "three year" in label or "3 year" in label:
                result["mclr_3yr_pct"] = val

    return result


def parse_lending_interest_rate_schedule(
    html: str,
    source_url: str,
    benchmarks: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Parse Lending-Interest-Rates / advance-jewel-loan-interest-rates into structured scheme rate blocks."""
    soup = BeautifulSoup(html, "html.parser")
    main = _get_main_container(soup)
    full_text = clean_text(main.get_text(" | ", strip=True))
    effective_date = extract_last_updated_date(full_text)

    # Extract markup / benchmark mentions if present on this schedule page
    m_repo = re.search(r"repo\s+rate[^0-9]{0,30}(\d{1,2}\.\d{1,2})\s*%", full_text, re.IGNORECASE)
    if m_repo and not benchmarks.get("repo_rate_pct"):
        benchmarks["repo_rate_pct"] = float(m_repo.group(1))
    m_rllr = re.search(r"rllr[^0-9]{0,30}(\d{1,2}\.\d{1,2})\s*%", full_text, re.IGNORECASE)
    if m_rllr and not benchmarks.get("rllr_pct"):
        benchmarks["rllr_pct"] = float(m_rllr.group(1))

    entries: List[Dict[str, Any]] = []
    for table in main.find_all("table"):
        # Look backwards for section title marker (e.g., "❱ IOB Pink Wheel Scheme" in <span> or heading)
        heading = ""
        for prev in table.find_all_previous(["h1", "h2", "h3", "h4", "p", "strong", "span"], limit=18):
            txt = clean_text(prev.get_text(" ", strip=True))
            if not txt or len(txt) < 4:
                continue
            if "❱" in txt or "▶" in txt:
                heading = txt.lstrip("❱▶ \u00a0")
                break
            if not heading and prev.name in ("h1", "h2", "h3", "h4", "strong") and len(txt) <= 120:
                if not any(skip in txt.lower() for skip in ("risk grade", "tenor", "existing", "revised", "interest rate", "salaried")):
                    heading = txt

        rows_data: List[Dict[str, Any]] = []
        numeric_rates: List[float] = []
        spread_texts: List[str] = []

        for tr in table.find_all("tr"):
            cells = [clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if not cells or len(cells) < 2:
                continue
            row_joined = " | ".join(cells)
            if any(h in cells[0].lower() for h in ("risk grade", "tenor", "jewel loan schemes", "external rating")):
                continue

            # Extract spreads like RLLR - 0.90, RLLR + 0.80%, One Year MCLR +0.05%
            for m in re.finditer(r"(?:rllr|one\s*year\s*mclr|mclr|base\s*rate)\s*[+-]\s*\d{1,2}(?:\.\d{1,2})?\s*%?", row_joined, re.IGNORECASE):
                spread_texts.append(clean_text(m.group(0)))

            # Extract explicit ROI numeric percentages or bare decimals in ROI columns
            row_rates: List[float] = []
            for c in cells[1:]:
                val_str = c.replace("%", "").strip()
                if re.fullmatch(r"\d{1,2}(?:\.\d{1,2})?", val_str):
                    val = float(val_str)
                    if 4.0 <= val <= 30.0:
                        row_rates.append(round(val, 2))
                        numeric_rates.append(round(val, 2))

            if row_rates:
                rows_data.append(
                    {
                        "tier": cells[0][:120],
                        "min_rate_pct": min(row_rates),
                        "max_rate_pct": max(row_rates),
                    }
                )
            elif spread_texts:
                rows_data.append(
                    {
                        "tier": cells[0][:140],
                        "spread": spread_texts[-1],
                    }
                )

        if rows_data:
            entries.append(
                {
                    "heading": heading[:240],
                    "slabs": rows_data,
                    "min_rate_pct": min(numeric_rates) if numeric_rates else None,
                    "max_rate_pct": max(numeric_rates) if numeric_rates else None,
                    "spreads": dedup_list(spread_texts, max_items=6),
                    "effective_date": effective_date,
                    "source_url": source_url,
                }
            )

    return entries, effective_date


def _categorize_document(line: str) -> str:
    low = line.lower()
    if any(k in low for k in ("pan ", "aadhaar", "aadhar", "passport", "voter", "driving licen", "kyc", "identity", "photo")):
        return "identity_proof"
    if any(k in low for k in ("address", "utility bill", "electricity bill", "ration card", "lease", "rent agreement")):
        return "address_proof"
    if any(k in low for k in ("salary slip", "form 16", "itr", "income tax", "balance sheet", "profit", "p&l", "income proof", "pension payment order", "ppo")):
        return "income_proof"
    if any(k in low for k in ("bank statement", "account statement", "passbook")):
        return "bank_statements"
    if any(k in low for k in ("title deed", "sale deed", "ec ", "encumbrance", "patta", "chitta", "adangal", "valuation", "approved plan", "agreement to sale", "rc book", "quotation", "invoice", "gold")):
        return "property_or_collateral_docs"
    return "other_documents"


def _clean_product_title(raw: str) -> str:
    t = clean_text(raw)
    t = re.split(r"\s*[|\-–]\s*(?:IOB|Indian Overseas Bank|Your Dream|Experience Convenience|Investment Opportunities|Business Merchant|Unlock Cash|Secure Your|Tailored)\b", t, flags=re.IGNORECASE)[0].strip()
    if "|" in t:
        parts = [p.strip() for p in t.split("|") if p.strip()]
        t = parts[0]
    return t.strip(" |-–:")


def _extract_product_title(soup: BeautifulSoup, main: Tag, url: str) -> str:
    # Look for clean human H1/H2 inside main content (skip internal Liferay keys like iob_bank_subha_gruha)
    for tag in main.find_all(["h1", "h2", "h3"]):
        raw = clean_text(tag.get_text(" ", strip=True))
        if not raw or len(raw) < 3 or len(raw) > 130:
            continue
        # Reject Liferay template keys like iob_bank_subha_gruha or iob_MSME-Credit-Schemes
        if "_" in raw and (raw.lower().startswith("iob_") or " " not in raw):
            continue
        txt = _clean_product_title(raw)
        if not txt or len(txt) < 3:
            continue
        low = txt.lower()
        if low in ("breadcrumb", "features", "eligibility", "quantum of loan", "know more", "simplify your financial planning"):
            continue
        return txt

    # Fallback to <title>
    if soup.title:
        t = _clean_product_title(soup.title.get_text(" ", strip=True))
        if t and len(t) >= 3 and "_" not in t:
            return t

    # Fallback to slug
    slug = url_slug(url)
    return slug.replace("-", " ").title() or "IOB Loan Scheme"


def _collect_text_lines(main: Tag) -> List[str]:
    """Collect deduplicated meaningful sentences/rows from paragraphs, list items, and tables."""
    lines: List[str] = []

    for tr in main.find_all("tr"):
        cells = [clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if len(cells) >= 2:
            lines.append(": ".join(cells))
        elif len(cells) == 1:
            lines.append(cells[0])

    for el in main.find_all(["p", "li"]):
        # Avoid repeating content already captured from tables
        if el.find_parent("table"):
            continue
        txt = clean_text(el.get_text(" ", strip=True))
        if len(txt) >= 12:
            lines.append(txt)

    # Filter common UI noise
    filtered: List[str] = []
    for line in lines:
        low = line.lower()
        if low in ("click here", "(click here)", "back to previous page", "apply now", "know more", "view", "download"):
            continue
        if low.startswith("page last updated"):
            continue
        if low.startswith("our other ") and low.endswith(":"):
            continue
        if "skip to main content" in low:
            continue
        if "iob_bank_" in low and " " not in line:
            continue
        filtered.append(line)

    return dedup_list(filtered, max_items=120, min_len=8)


def _extract_application_info(main: Tag, page_url: str, lines: List[str]) -> Tuple[ApplicationInfo, List[str]]:
    valid_urls: List[str] = []
    invalid_links: List[Dict[str, str]] = []
    source_pdfs: List[str] = []

    for a in main.find_all("a", href=True):
        href = a["href"].strip()
        label = clean_text(a.get_text(" ", strip=True)).lower()
        if not href:
            continue
        if href.startswith("#"):
            if "apply" in label:
                invalid_links.append({"url": href, "reason": "non_http_action"})
            continue
        if href.lower().startswith(("javascript:", "mailto:", "tel:")):
            if "apply" in label:
                invalid_links.append({"url": href, "reason": "non_http_scheme"})
            continue
        abs_url = urljoin(page_url, href)
        if abs_url.lower().endswith(".pdf") or "/documents/" in abs_url.lower():
            source_pdfs.append(abs_url)
            continue

        if (
            "apply" in label
            or "lendperfect" in abs_url.lower()
            or "digital.iob.bank.in" in abs_url.lower()
            or "digitalloans.iob.bank.in" in abs_url.lower()
            or "olpapp" in abs_url.lower()
            or "pmvidyalaxmi" in abs_url.lower()
            or "jansamarth" in abs_url.lower()
            or "udyamimitra" in abs_url.lower()
        ):
            valid_urls.append(abs_url)

    valid_urls = dedup_list(valid_urls, max_items=10)
    source_pdfs = dedup_list(source_pdfs, max_items=10)

    procedure_lines = [
        l for l in lines
        if any(k in l.lower() for k in ("how to apply", "application procedure", "apply online", "download the", "submit the", "visit nearest", "nearest branch", "application form", "disbursal", "sanction"))
    ][:8]

    status = "online_application_available" if valid_urls else ("branch_application" if any("branch" in l.lower() for l in procedure_lines) else "branch_or_not_disclosed")

    app_info = ApplicationInfo(
        application_status=status,
        official_application_url=valid_urls[0] if valid_urls else None,
        alternate_application_urls=valid_urls[1:],
        invalid_application_links=invalid_links[:6],
        application_procedure=dedup_list(procedure_lines, max_items=8),
    )
    return app_info, source_pdfs


def _filter_snippets(lines: List[str], keywords: Tuple[str, ...], max_items: int = 12) -> List[str]:
    out = [l for l in lines if any(k in l.lower() for k in keywords)]
    return dedup_list(out, max_items=max_items, min_len=8)


def parse_loan_product_page(
    html: str,
    final_url: str,
    seed_category: Optional[str],
    benchmarks: Dict[str, Any],
    verified_at: str,
) -> Optional[LoanProduct]:
    """Parse an individual IOB loan page into a Pydantic-validated LoanProduct."""
    soup = BeautifulSoup(html, "html.parser")
    main = _get_main_container(soup)

    raw_full_text = clean_text(main.get_text(" | ", strip=True))
    last_updated_date = extract_last_updated_date(raw_full_text)

    # Guard against 404 soft pages
    if "404" in (soup.title.get_text() if soup.title else "") and "page not found" in raw_full_text.lower():
        return None

    _strip_noise(main)
    cleaned_text = clean_text(main.get_text(" ", strip=True))
    is_js = detect_js_rendered(html, cleaned_text)

    if len(cleaned_text) < 80 and not is_js:
        return None

    loan_name = _extract_product_title(soup, main, final_url)
    lines = _collect_text_lines(main)
    if not lines:
        return None

    primary_category, category_tags = classify_categories(final_url, loan_name, cleaned_text, seed_category)

    # Description & Purpose
    purpose_lines = _filter_snippets(lines, ("purpose", "objective", "designed for", "intended for", "to finance", "to meet", "acquisition", "construction", "purchase of"), max_items=4)
    description = lines[0][:500] if lines else None
    loan_purpose = purpose_lines[0][:500] if purpose_lines else description

    # Target Customers & Eligibility
    elig_lines = _filter_snippets(lines, ("eligib", "salaried", "self-employed", "self employed", "individual", "student", "farmer", "msme", "age", "income", "service", "cibil", "credit score", "woman", "women", "pensioner", "nri", "co-applicant", "obligant"), max_items=14)
    target_lines = _filter_snippets(lines, ("target", "who can apply", "individual", "group of individuals", "women", "girl student", "farmer", "salaried", "self-employed", "msme", "entrepreneur", "artisan", "vendor", "pensioner", "senior citizen"), max_items=8)

    employment_types = extract_employment_types(elig_lines + target_lines)
    credit_score_req = extract_credit_score(elig_lines + lines)
    experience_req = extract_experience_requirement(elig_lines)
    age_limits = parse_age_limits(elig_lines + lines, final_url)
    income_limits = parse_income_limits(elig_lines + lines)

    # Financial details
    amount_lines = _filter_snippets(lines, ("quantum", "loan amount", "maximum loan", "minimum loan", "limit", "ceiling", "margin", "ltv", "upto rs", "up to rs", "₹", "lakh", "crore"), max_items=12)
    tenure_lines = _filter_snippets(lines, ("repayment", "tenure", "holiday period", "moratorium", "prepay", "pre-pay", "foreclos", "pre-clos", "equated monthly", "emi", "liquidated"), max_items=12)
    rate_lines = _filter_snippets(lines, ("interest rate", "rate of interest", "roi", "rllr", "mclr", "eblr", "base rate", "floating", "fixed rate", "concession", "rebate"), max_items=10)
    fee_lines = _filter_snippets(lines, ("processing fee", "processing charge", "zero processing", "nil processing", "upfront fee", "service charge", "documentation charge", "penal", "other charge", "administrative charge", "gst"), max_items=10)

    loan_amount = parse_loan_amount(amount_lines)
    repayment_tenure = parse_repayment_tenure(tenure_lines)
    interest_rate = parse_interest_rate_text(rate_lines, benchmarks)

    # Charges
    proc_fee = None
    doc_charge = None
    admin_charge = None
    penal_charge = None
    other_charge = None
    gst_app = None
    gst_note = None
    for f in fee_lines:
        fl = f.lower()
        if proc_fee is None and any(k in fl for k in ("processing", "upfront")):
            proc_fee = f[:260]
        if doc_charge is None and "documentation" in fl and "charge" in fl:
            doc_charge = f[:220]
        if admin_charge is None and "admin" in fl:
            admin_charge = f[:220]
        if penal_charge is None and "penal" in fl:
            penal_charge = f[:220]
        if other_charge is None and any(k in fl for k in ("other charge", "inspection", "valuation charge", "commitment charge")):
            other_charge = f[:220]
        if "gst" in fl:
            gst_app = True
            gst_note = f[:180]

    charges = ChargesInfo(
        processing_fees=proc_fee,
        documentation_charges=doc_charge,
        administrative_charges=admin_charge,
        penal_charges=penal_charge,
        other_charges=other_charge,
        gst_applicable=gst_app,
        gst_note=gst_note,
        raw_text=" | ".join(fee_lines[:6])[:500] if fee_lines else None,
    )

    # Collateral / Security
    coll_lines = _filter_snippets(lines, ("collateral", "security", "hypothecat", "pledge", "mortgage", "guarantor", "third party", "cgtmse", "unsecured", "no security", "lien", "guarantee"), max_items=8)
    coll_joined = " | ".join(coll_lines)
    is_coll_req: Optional[bool] = None
    if coll_lines:
        cl = coll_joined.lower()
        if any(k in cl for k in ("no collateral", "collateral-free", "collateral free", "no security", "unsecured", "without collateral")):
            is_coll_req = False
        elif any(k in cl for k in ("equitable mortgage", "hypothecation", "pledge of", "mortgage of", "primary security", "collateral security")):
            is_coll_req = True

    collateral_info = CollateralRequirements(
        is_collateral_required=is_coll_req,
        primary_security=next((l[:260] for l in coll_lines if "primary" in l.lower() or "hypothecat" in l.lower() or "mortgage" in l.lower()), None),
        collateral_security=next((l[:260] for l in coll_lines if "collateral" in l.lower()), None),
        guarantor_requirement=next((l[:260] for l in coll_lines if "guarantor" in l.lower() or "co-applicant" in l.lower() or "third party" in l.lower()), None),
        raw_text=coll_joined[:450] if coll_joined else None,
    )

    # Benefits, Subsidies & Govt-linked Schemes
    benefit_lines = _filter_snippets(lines, ("benefit", "feature", "subsidy", "subvention", "concession", "rebate", "pmay", "mudra", "pmmy", "cgtmse", "vishwakarma", "svanidhi", "stand-up", "zero processing", "tax benefit", "solar", "surya", "bundle offer", "attractive interest", "minimal documentation", "instant approval"), max_items=12)
    women_conc = [b for b in benefit_lines if any(k in b.lower() for k in ("woman", "women", "girl", "mahila", "sthree", "pink"))]
    student_conc = [b for b in benefit_lines if "student" in b.lower() or "scholarship" in b.lower()]
    disability_ben = [b for b in benefit_lines if any(k in b.lower() for k in ("divyang", "disabilit", "differently abled"))]
    govt_sub = [b for b in benefit_lines if any(k in b.lower() for k in ("subsidy", "subvention", "pmay", "mudra", "pmmy", "cgtmse", "vishwakarma", "svanidhi", "government", "govt", "ministry", "nabard", "sidbi", "stand-up"))]
    tax_ben = [b for b in benefit_lines if "tax" in b.lower() or "80e" in b.lower() or "80c" in b.lower() or "24(b)" in b.lower()]
    ins_reqs = _filter_snippets(lines, ("insurance", "insure", "comprehensive cover"), max_items=4)

    special_features = SpecialFeatures(
        women_concessions=women_conc[:5],
        student_concessions=student_conc[:5],
        disability_benefits=disability_ben[:5],
        government_subsidies=govt_sub[:6],
        special_conditions=benefit_lines[:6],
        tax_benefits=tax_ben[:4],
        insurance_requirements=ins_reqs,
    )

    # Required documents & breakdown
    doc_lines = _filter_snippets(lines, ("document", "kyc", "pan card", "aadhaar", "aadhar", "passport", "salary slip", "form 16", "itr", "bank statement", "title deed", "sale deed", "valuation report", "patta", "quotation", "invoice", "admission letter", "marksheet", "udyam", "gst certificate"), max_items=16)
    breakdown = DocumentsBreakdown()
    for d in doc_lines:
        cat = _categorize_document(d)
        target_list = getattr(breakdown, cat)
        if len(target_list) < 8:
            target_list.append(d)

    # Application info & links
    app_info, source_pdfs = _extract_application_info(main, final_url, lines)

    # Field provenance & status
    field_sources: Dict[str, str] = {"basic_info": final_url}
    if loan_amount.raw_text:
        field_sources["loan_amount"] = final_url
    if interest_rate.raw_text:
        field_sources["interest_rate"] = final_url
    if proc_fee:
        field_sources["processing_fees"] = final_url
    if doc_lines:
        field_sources["required_documents"] = final_url
    if benefit_lines:
        field_sources["special_benefits"] = final_url

    field_status = {
        "description": "verified" if description else "not_disclosed",
        "eligibility_criteria": "verified" if elig_lines else "not_disclosed",
        "age_limits": age_limits.data_status,
        "income_limits": "verified" if (income_limits.min_monthly_income_inr or income_limits.min_annual_income_inr or income_limits.max_annual_income_inr) else "not_disclosed",
        "loan_amount": "verified" if (loan_amount.min_amount_inr is not None or loan_amount.max_amount_inr is not None or loan_amount.no_upper_limit) else "not_disclosed",
        "interest_rate": "verified" if interest_rate.min_rate_pct is not None else "not_disclosed",
        "repayment_tenure": "verified" if (repayment_tenure.min_months is not None or repayment_tenure.max_months is not None) else "not_disclosed",
        "processing_fees": "verified" if proc_fee else "not_disclosed",
        "collateral_requirements": "verified" if collateral_info.raw_text else "not_disclosed",
        "special_benefits": "verified" if benefit_lines else "not_disclosed",
        "required_documents": "verified" if doc_lines else "not_disclosed",
        "application_links": app_info.application_status,
    }

    product = LoanProduct(
        product_id=make_product_id(url_slug(final_url), loan_name),
        bank="indian_overseas_bank",
        bank_name="Indian Overseas Bank",
        loan_name=loan_name,
        primary_category=primary_category,
        category_tags=category_tags,
        description=description,
        loan_purpose=loan_purpose,
        target_customers=target_lines[:8],
        eligibility_criteria=elig_lines[:14],
        employment_types=employment_types,
        credit_score_requirement=credit_score_req,
        experience_requirement=experience_req,
        age_limits=age_limits,
        income_limits=income_limits,
        loan_amount=loan_amount,
        interest_rate=interest_rate,
        repayment_tenure=repayment_tenure,
        processing_fees=proc_fee,
        charges=charges,
        special_benefits=benefit_lines[:10],
        special_features=special_features,
        collateral_requirements=collateral_info,
        required_documents=doc_lines[:16],
        documents_breakdown=breakdown,
        application_links=dedup_list([u for u in ([app_info.official_application_url] + app_info.alternate_application_urls) if u], max_items=10),
        application_info=app_info,
        source_urls=[final_url],
        source_pdfs=source_pdfs,
        field_sources=field_sources,
        field_status=field_status,
        extraction_method="html_bs4",
        is_js_rendered=is_js,
        published_effective_date=last_updated_date,
        last_updated_date=last_updated_date,
        verified_at=verified_at,
    )
    return product


def enrich_product_with_rate_schedule(
    product: LoanProduct,
    schedule_entries: List[Dict[str, Any]],
    benchmarks: Dict[str, Any],
) -> None:
    """Match an IOB loan product against official lending-interest-rate tables and attach verified ROIs."""
    name_low = product.loan_name.lower()
    slug_tokens = set(re.findall(r"[a-z0-9]+", name_low))
    best_match: Optional[Dict[str, Any]] = None
    best_score = 0

    for entry in schedule_entries:
        heading_low = entry.get("heading", "").lower()
        slabs_text = " ".join((s.get("tier") or "") for s in entry.get("slabs", [])).lower()
        hay = f"{heading_low} {slabs_text}"

        score = 0
        # Specific scheme matches
        for key, bonus in (
            ("subhagruha", 10), ("subha gruha", 10),
            ("home advantage", 10), ("easy plot", 10), ("surya", 10),
            ("pink wheel", 10), ("liquirent", 10), ("mortgage", 6),
            ("vidya shrest", 10), ("career dream", 10), ("skill loan", 10), ("vidyajyoti", 10),
            ("swarna lakshmi", 10), ("msme gold", 10), ("suvidha", 8), ("jewel", 5),
            ("pensioner", 6), ("sixty plus", 6), ("consumer durable", 6),
        ):
            if key in name_low and key in hay:
                score += bonus

        # Broad category fallback matches
        if score == 0:
            if product.primary_category == "home" and "housing loan" in heading_low:
                score = 4
            elif product.primary_category == "vehicle" and "vehicle loan" in heading_low and "pink wheel" not in name_low:
                score = 4
            elif product.primary_category == "personal" and "personal loan" in heading_low and "other" not in heading_low:
                score = 4
            elif product.primary_category == "education" and "education loan" in heading_low:
                score = 4
            elif product.primary_category == "gold" and "jewel" in heading_low:
                score = 3
            elif product.primary_category == "lap" and ("mortgage" in heading_low or "liquirent" in heading_low):
                score = 3
            else:
                # Token overlap
                h_tokens = set(re.findall(r"[a-z0-9]+", heading_low)) - {"iob", "loan", "loans", "scheme", "schemes", "for", "and", "the", "of"}
                p_tokens = slug_tokens - {"iob", "loan", "loans", "scheme", "schemes", "for", "and", "the", "of"}
                overlap = len(h_tokens & p_tokens)
                if overlap >= 2:
                    score = overlap

        if score > best_score:
            best_score = score
            best_match = entry

    if not best_match or best_score < 3:
        return

    sched_min = best_match.get("min_rate_pct")
    sched_max = best_match.get("max_rate_pct")
    sched_url = best_match.get("source_url")
    eff_date = best_match.get("effective_date")
    spreads = best_match.get("spreads") or []

    # Record conflict if product page disclosed a different rate than the official rate schedule
    if product.interest_rate.min_rate_pct is not None and sched_min is not None:
        if abs(product.interest_rate.min_rate_pct - sched_min) >= 0.05:
            product.interest_rate.conflicts.append(
                {
                    "product_id": product.product_id,
                    "loan_name": product.loan_name,
                    "product_page_rate": {
                        "min": product.interest_rate.min_rate_pct,
                        "max": product.interest_rate.max_rate_pct,
                        "source": product.source_urls[0] if product.source_urls else None,
                    },
                    "rate_schedule_rate": {
                        "min": sched_min,
                        "max": sched_max,
                        "effective_date": eff_date,
                        "source": sched_url,
                    },
                    "resolution": f"adopted_official_rate_schedule ({eff_date or 'latest'})",
                }
            )

    if sched_min is not None:
        product.interest_rate.min_rate_pct = sched_min
        product.interest_rate.max_rate_pct = sched_max
        product.interest_rate.benchmark = product.interest_rate.benchmark or ("RLLR" if benchmarks.get("rllr_pct") else None)
        product.interest_rate.benchmark_rate_pct = product.interest_rate.benchmark_rate_pct or benchmarks.get("rllr_pct")
        product.interest_rate.rate_type = product.interest_rate.rate_type or "Floating"
        if spreads and not product.interest_rate.spread_pct:
            product.interest_rate.spread_pct = " | ".join(spreads[:4])
        product.interest_rate.effective_date = eff_date or benchmarks.get("effective_date")
        product.interest_rate.rate_slabs = [
            RateSlab(
                tier=s.get("tier"),
                min_rate_pct=s.get("min_rate_pct"),
                max_rate_pct=s.get("max_rate_pct"),
                spread=s.get("spread"),
            )
            for s in best_match.get("slabs", [])[:12]
        ]
        if sched_url:
            product.source_urls = dedup_list(product.source_urls + [sched_url], max_items=10)
            product.field_sources["interest_rate"] = sched_url
        product.field_status["interest_rate"] = "verified"
        if not product.published_effective_date and eff_date:
            product.published_effective_date = eff_date
    elif spreads and not product.interest_rate.spread_pct:
        # Compute numeric rate from benchmark + spread when officially stated
        product.interest_rate.spread_pct = " | ".join(spreads[:4])
        product.interest_rate.effective_date = eff_date or benchmarks.get("effective_date")
        computed: List[float] = []
        for sp in spreads:
            m = re.search(r"(rllr|one\s*year\s*mclr|mclr|base\s*rate)\s*([+-])\s*(\d{1,2}(?:\.\d{1,2})?)", sp, re.IGNORECASE)
            if not m:
                continue
            token = m.group(1).lower()
            sign = 1.0 if m.group(2) == "+" else -1.0
            delta = float(m.group(3))
            base = benchmarks.get("rllr_pct") if "rllr" in token else (benchmarks.get("mclr_1yr_pct") if "mclr" in token else benchmarks.get("base_rate_pct"))
            if base is not None:
                computed.append(round(base + sign * delta, 2))
        if computed:
            product.interest_rate.min_rate_pct = min(computed)
            product.interest_rate.max_rate_pct = max(computed)
            product.interest_rate.benchmark = "RLLR" if any("rllr" in sp.lower() for sp in spreads) else "MCLR"
            product.interest_rate.benchmark_rate_pct = benchmarks.get("rllr_pct") if product.interest_rate.benchmark == "RLLR" else benchmarks.get("mclr_1yr_pct")
            product.interest_rate.rate_type = "Floating"
            product.field_status["interest_rate"] = "verified"
            if sched_url:
                product.source_urls = dedup_list(product.source_urls + [sched_url], max_items=10)
                product.field_sources["interest_rate"] = sched_url
