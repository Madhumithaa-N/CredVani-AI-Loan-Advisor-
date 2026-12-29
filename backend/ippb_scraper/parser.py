"""BeautifulSoup parser tailored for India Post Payments Bank (IPPB) Loan Referral Services."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from .config import ALLOWED_HOSTS, EXCLUDED_PATH_TOKENS, LOAN_URL_KEYWORDS
from .models import (
    AgeLimits,
    ApplicationInfo,
    ChargesInfo,
    CollateralRequirements,
    DocumentsBreakdown,
    IncomeLimits,
    InterestRateInfo,
    LoanAmountInfo,
    LoanProduct,
    RateSlab,
    RepaymentTenureInfo,
    SpecialFeatures,
)

_WS_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def clean_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", value.replace("\xa0", " ").replace("\u200b", "")).strip()


def canonicalize_url(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    keep_query = parsed.query if ("page=" in parsed.query.lower() or "cur=" in parsed.query.lower()) else ""
    return urlunparse(("https", (parsed.hostname or "ippbonline.bank.in").lower(), path, "", keep_query, ""))


def normalize_key(text: str) -> str:
    s = clean_text(text).lower().replace("*", "")
    return _NON_ALNUM_RE.sub(" ", s).strip()


def make_product_id(page_slug: str, loan_name: str) -> str:
    digest = hashlib.sha1(f"{page_slug}|{loan_name.lower()}".encode("utf-8")).hexdigest()[:10]
    base = _NON_ALNUM_RE.sub("-", page_slug.lower()).strip("-")[:28]
    return f"ippb-{base}-{digest}" if base else f"ippb-{digest}"


def dedup_list(items: List[str], max_items: int = 20) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for raw in items:
        s = clean_text(raw)
        if not s:
            continue
        k = s.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= max_items:
            break
    return out


def discover_internal_loan_links(html: str, page_url: str) -> Tuple[List[str], List[str]]:
    """Discover internal IPPB loan referral pages and any pagination links."""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find(id="main-content") or soup.find("main") or soup
    loan_links: Set[str] = set()
    pagination_links: Set[str] = set()

    for a in main.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith("#"):
            continue
        abs_url = urljoin(page_url, href)
        parsed = urlparse(abs_url)
        if (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
            continue
        low = abs_url.lower()
        if any(ex in low for ex in EXCLUDED_PATH_TOKENS):
            continue
        canon = canonicalize_url(abs_url)

        rel = " ".join(a.get("rel") or []).lower()
        lbl = clean_text(a.get_text(" ", strip=True)).lower()
        if "next" in rel or lbl in ("next", "»") or "page=" in canon.lower() or "cur=" in canon.lower():
            pagination_links.add(canon)
            continue

        if "/web/ippb/" in low and any(kw in low for kw in LOAN_URL_KEYWORDS):
            loan_links.add(canon)

    return sorted(loan_links), sorted(pagination_links)


def parse_gro_directory(html: str, source_url: str) -> Dict[str, Dict[str, Optional[str]]]:
    """Extract Grievance Redressal Officer details and official website URL per IPPB lending partner."""
    soup = BeautifulSoup(html, "html.parser")
    main = soup.find(id="main-content") or soup
    gro_map: Dict[str, Dict[str, Optional[str]]] = {}

    for table in main.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [clean_text(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
            if len(cells) < 3:
                continue
            partner_raw = cells[0]
            if "lending partner" in partner_raw.lower():
                continue
            gro_details = cells[1].replace("[dot]", ".").replace("[at]", "@")
            website_raw = cells[2]
            # Extract URL inside website cell
            m_url = re.search(r"https?://\S+", website_raw.replace(" ", ""))
            website_url = m_url.group(0).rstrip(".,)") if m_url else None
            if not website_url:
                a = tr.find_all("td")[2].find("a", href=True) if len(tr.find_all("td")) >= 3 else None
                if a and a["href"].startswith("http"):
                    website_url = a["href"].strip()

            key = _partner_match_key(partner_raw)
            gro_map[key] = {
                "partner_name": partner_raw,
                "gro_details": gro_details or None,
                "partner_website": website_url,
                "gro_source_url": source_url,
            }

    return gro_map


def _partner_match_key(name: str) -> str:
    n = clean_text(name).lower().replace("*", "")
    n = re.sub(r"\b(ltd|limited|company|corp|pvt|private|inc)\b\.?", "", n)
    return _NON_ALNUM_RE.sub("", n)


def _lookup_gro(partner_name: str, gro_map: Dict[str, Dict[str, Optional[str]]]) -> Dict[str, Optional[str]]:
    pk = _partner_match_key(partner_name)
    if pk in gro_map:
        return gro_map[pk]
    for k, val in gro_map.items():
        if pk and (pk in k or k in pk):
            return val
    return {}


def parse_rate_expression(raw: str) -> InterestRateInfo:
    """Normalize IPPB interest rate strings (annual %, monthly % pm, 'and above', 'up to', 'fixed')."""
    txt = clean_text(raw)
    low = txt.lower()
    is_monthly = bool(re.search(r"\b(?:pm|p\.m\.?|per\s+month|monthly)\b", low))
    rate_type = "Fixed" if "fixed" in low else ("Floating" if "floating" in low else None)

    min_rate: Optional[float] = None
    max_rate: Optional[float] = None
    basis = "per_annum"

    # Range: "10.50% - 14.00%" or "8.50% to 10.00%" or "1.5%-2.5% pm"
    m_range = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%?\s*(?:to|-|–)\s*(\d{1,2}(?:\.\d{1,2})?)\s*%", txt, re.IGNORECASE)
    if m_range:
        r1 = float(m_range.group(1))
        r2 = float(m_range.group(2))
        if is_monthly:
            r1 = round(r1 * 12, 2)
            r2 = round(r2 * 12, 2)
            basis = "annualized_from_monthly"
        min_rate, max_rate = min(r1, r2), max(r1, r2)
    else:
        # "12% and above" / "15.75% and above"
        m_min = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%\s*(?:and\s+above|\+|onwards)", txt, re.IGNORECASE)
        m_max = re.search(r"up\s*to\s*(\d{1,2}(?:\.\d{1,2})?)\s*%", txt, re.IGNORECASE)
        if m_min:
            r = float(m_min.group(1))
            if is_monthly:
                r = round(r * 12, 2)
                basis = "annualized_from_monthly"
            min_rate = r
        elif m_max:
            r = float(m_max.group(1))
            if is_monthly:
                r = round(r * 12, 2)
                basis = "annualized_from_monthly"
            max_rate = r
        else:
            m_single = re.search(r"(\d{1,2}(?:\.\d{1,2})?)\s*%", txt)
            if m_single:
                r = float(m_single.group(1))
                if is_monthly:
                    r = round(r * 12, 2)
                    basis = "annualized_from_monthly"
                min_rate = r
                max_rate = r

    return InterestRateInfo(
        min_rate_pct=min_rate,
        max_rate_pct=max_rate,
        rate_type=rate_type,
        benchmark=None,
        raw_text=txt[:300] if txt else None,
        rate_slabs=[
            RateSlab(
                description=txt[:180],
                min_rate_pct=min_rate,
                max_rate_pct=max_rate,
                rate_basis=basis,
            )
        ] if (min_rate is not None or max_rate is not None) else [],
    )


def _split_rate_variants(rate_cell: Tag, default_label: str, default_category: str) -> List[Tuple[str, str, str]]:
    """Split multi-product partner table cells into (variant_label, category_slug, raw_rate_text)."""
    # Preserve line boundaries from <br>, <p>, <div>, <li>
    chunks: List[str] = []
    for br in rate_cell.find_all("br"):
        br.replace_with("\n")
    raw_lines = [clean_text(x) for x in rate_cell.get_text("\n").splitlines() if clean_text(x)]
    if not raw_lines:
        return []

    # Join label lines with following rate lines (e.g. "Home Loan" + "10.50%- 14.00%")
    i = 0
    while i < len(raw_lines):
        line = raw_lines[i]
        if "%" in line:
            chunks.append(line)
            i += 1
        elif i + 1 < len(raw_lines) and "%" in raw_lines[i + 1]:
            chunks.append(f"{line} {raw_lines[i + 1]}")
            i += 2
        elif i + 2 < len(raw_lines) and "%" in raw_lines[i + 2]:
            chunks.append(f"{line} {raw_lines[i + 1]} {raw_lines[i + 2]}")
            i += 3
        else:
            chunks.append(line)
            i += 1

    variants: List[Tuple[str, str, str]] = []
    for ch in chunks:
        if "%" not in ch:
            continue
        low = ch.lower()
        # Normalize minor typo on IPPB vehicle page ("Commercial Vechicle")
        ch_norm = re.sub(r"\bVechicle\b", "Vehicle", ch, flags=re.IGNORECASE)
        if "loan against property" in low:
            variants.append(("Loan Against Property", "lap", ch_norm))
        elif "home loan" in low:
            variants.append(("Home Loan", "home", ch_norm))
        elif "2w loan" in low or "two wheeler" in low:
            variants.append(("Two-Wheeler (2W) Loan", "vehicle", ch_norm))
        elif "auto loan" in low:
            variants.append(("Auto Loan (New Vehicle – Personal Use)", "vehicle", ch_norm))
        elif "used car" in low:
            variants.append(("Used Car Loan", "vehicle", ch_norm))
        elif "commercial vehicle" in low or "commercial vechicle" in low:
            variants.append(("Commercial Vehicle Loan", "vehicle", ch_norm))
        else:
            variants.append((default_label, default_category, ch_norm))

    if not variants:
        joined = clean_text(" ".join(raw_lines))
        if joined:
            variants.append((default_label, default_category, joined))
    return variants


def _extract_last_updated(html: str, text: str) -> Optional[str]:
    for pat in (
        re.compile(r"(?:last\s+updated|updated\s+on)\s*[:|\-\s]{1,6}([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", re.IGNORECASE),
        re.compile(r"(?:last\s+updated|updated\s+on)\s*[:|\-\s]{1,6}(\d{1,2}[./-]\d{1,2}[./-]\d{4})", re.IGNORECASE),
    ):
        m = pat.search(text)
        if m:
            return clean_text(m.group(1))
    # Fallback meta tag if explicitly present
    soup = BeautifulSoup(html, "html.parser")
    for name in ("last-modified", "article:modified_time", "DC.date.modified"):
        tag = soup.find("meta", attrs={"name": name}) or soup.find("meta", attrs={"property": name})
        if tag and tag.get("content"):
            return clean_text(tag["content"])[:40]
    return None


def _extract_employment_types(text: str) -> List[str]:
    low = text.lower()
    found: List[str] = []
    for label, kws in (
        ("Salaried", ("salaried",)),
        ("Professionals", ("professional",)),
        ("Self-Employed", ("self-employed", "self employed")),
        ("Farmers / Agriculturists", ("farmer", "agricultural", "kisan", "harvest")),
        ("Business Owners / MSME", ("business", "venture", "operations", "inventory")),
    ):
        if any(k in low for k in kws):
            found.append(label)
    return found


def _build_purpose_and_desc(paragraphs: List[str], variant_label: str, category: str) -> Tuple[Optional[str], Optional[str], List[str]]:
    clean_paras = [
        p for p in paragraphs
        if len(p) >= 25
        and not any(
            skip in p.lower()
            for skip in (
                "please seleact",
                "please select",
                "this link is being provided as a convenience",
                "bears no responsibility for the accuracy",
                "does not constitute an endorsement",
                "acts as a loan lead referrer",
                "not available for online lead generation",
                "please visit the nearest post office",
            )
        )
    ]
    desc = clean_paras[0][:500] if clean_paras else None
    purpose = None
    if category == "lap":
        for p in clean_paras:
            if "loan against property" in p.lower():
                m = re.search(r"(Loan against property[^.]*\.)", p, re.IGNORECASE)
                purpose = m.group(1) if m else p[:450]
                break
    elif category == "gold":
        for p in clean_paras:
            if "various purposes" in p.lower() or "personal expenses" in p.lower():
                purpose = p[:450]
                break
    elif category == "business":
        for p in clean_paras:
            if any(k in p.lower() for k in ("launch a new venture", "expand your existing", "equipment", "consolidate debt")):
                purpose = p[:450]
                break
    if not purpose and len(clean_paras) >= 2:
        purpose = clean_paras[1][:450]
    elif not purpose:
        purpose = desc

    target: List[str] = []
    for p in clean_paras:
        if any(k in p.lower() for k in ("available to", "salaried", "farmers", "businesses", "self-employed", "professionals", "dream")):
            target.append(p[:320])
    return desc, purpose, dedup_list(target, max_items=4)


def parse_ippb_loan_page(
    html: str,
    final_url: str,
    default_category: str,
    gro_map: Dict[str, Dict[str, Optional[str]]],
    verified_at: str,
) -> List[LoanProduct]:
    """Parse an IPPB Loan Referral Services page into discrete partner-level LoanProduct records."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()

    main = soup.find(id="main-content") or soup.find("main") or soup
    page_slug = urlparse(final_url).path.rstrip("/").split("/")[-1]
    full_text = clean_text(main.get_text(" | ", strip=True))
    last_updated = _extract_last_updated(html, full_text)

    # Extract page heading / default label
    default_label_map = {
        "home": "Home Loan",
        "vehicle": "Vehicle Loan",
        "gold": "Gold Loan",
        "personal": "Personal Loan",
        "agriculture": "Kisan Credit Card (KCC) Loan",
        "business": "Business Loan",
    }
    default_label = default_label_map.get(default_category, page_slug.replace("-", " ").title())

    # Collect body paragraphs & list items (excluding sidebar/menu nav items inside #main-content)
    sidebar_tokens = (
        "life insurance general insurance",
        "social security schemes",
        "pradhan mantri jeevan jyoti",
        "antyodaya shramik suraksha",
        "gro: loan referral services",
        "other products mutual fund",
        "home loan vehicle loan gold loan personal loan kcc loan",
    )
    paragraphs: List[str] = []
    for el in main.find_all(["p", "li"]):
        if el.find_parent("table") or el.find_parent("nav") or el.find_parent("aside"):
            continue
        # Only inspect ancestors strictly inside `main` to skip Liferay left-menu wrappers
        is_sidebar = False
        cur = el.parent
        while isinstance(cur, Tag) and cur is not main:
            cls_str = " ".join(cur.get("class") or []).lower()
            if any(tok in cls_str for tok in ("sidebar", "portlet-navigation", "site-navigation", "left-menu", "list-menu", "breadcrumb", "nav-pills", "nav-stacked", "sub-nav", "side-nav")):
                is_sidebar = True
                break
            cur = cur.parent
        if is_sidebar:
            continue
        txt = clean_text(el.get_text(" ", strip=True))
        if not txt or len(txt) < 12:
            continue
        tl = txt.lower()
        if any(st in tl for st in sidebar_tokens):
            continue
        if tl in ("home loan", "vehicle loan", "gold loan", "personal loan", "kcc loan", "business loan", "loan referral services", "other products", "mutual fund", "insurance", "life insurance", "general insurance", "social security schemes", "gro: loan referral services", "pradhan mantri jeevan jyoti bima yojana", "antyodaya shramik suraksha yojana"):
            continue
        paragraphs.append(txt)

    # Disclaimer notice
    disclaimer = None
    for p in paragraphs:
        if "acts as a loan lead referrer" in p.lower():
            disclaimer = p[:360]
            break

    # Check for external online lead URLs (e.g., https://ippb.esthenos.com/web/lead) & PDFs
    external_apply_urls: List[str] = []
    source_pdfs: List[str] = []
    for a in main.find_all("a", href=True):
        abs_url = urljoin(final_url, a["href"].strip())
        low = abs_url.lower()
        if "/documents/" in low and ("pdf" in low or "locations" in low):
            source_pdfs.append(abs_url)
        elif abs_url.startswith("http") and "ippbonline.bank.in" not in low and "google" not in low:
            external_apply_urls.append(abs_url)

    external_apply_urls = dedup_list(external_apply_urls, max_items=6)
    source_pdfs = dedup_list(source_pdfs, max_items=8)

    # Detect dynamic/JS-only pages
    is_js = len(full_text) < 120

    # Parse Lending Partner table(s)
    products: List[LoanProduct] = []
    for table in main.find_all("table"):
        headers = [clean_text(th.get_text(" ", strip=True)).lower() for th in table.find_all("th")]
        if not headers:
            first_tr = table.find("tr")
            if first_tr:
                headers = [clean_text(c.get_text(" ", strip=True)).lower() for c in first_tr.find_all(["th", "td"])]
        if not any("partner" in h for h in headers):
            continue

        # Map column indices flexibly
        idx_partner = next((i for i, h in enumerate(headers) if "partner" in h), 0)
        idx_rate = next((i for i, h in enumerate(headers) if "interest" in h or "rate" in h), 1)
        idx_loc = next((i for i, h in enumerate(headers) if "location" in h), None)

        for tr in table.find_all("tr")[1:]:
            tds = tr.find_all("td")
            if len(tds) <= max(idx_partner, idx_rate):
                continue

            partner_raw = clean_text(tds[idx_partner].get_text(" ", strip=True))
            if not partner_raw or "lending partner" in partner_raw.lower():
                continue
            offline_only = "*" in partner_raw
            partner_name = partner_raw.replace("*", "").strip()

            location_text = (
                clean_text(tds[idx_loc].get_text(" ", strip=True))
                if (idx_loc is not None and idx_loc < len(tds))
                else None
            )

            variants = _split_rate_variants(tds[idx_rate], default_label, default_category)
            gro = _lookup_gro(partner_name, gro_map)
            partner_website = gro.get("partner_website")

            for variant_label, cat_slug, rate_raw in variants:
                loan_name = f"IPPB {variant_label} ({partner_name})"
                ir = parse_rate_expression(rate_raw)

                desc, purpose, target_customers = _build_purpose_and_desc(paragraphs, variant_label, cat_slug)
                emp_types = _extract_employment_types(" ".join(paragraphs))

                # Category tags
                tags = [cat_slug]
                if cat_slug == "gold" and any("education" in p.lower() for p in paragraphs):
                    pass  # Keep primary gold; mention education in purpose without polluting education category count

                # Special benefits / subsidies faithfully grounded in page text
                benefits: List[str] = []
                govt_subsidies: List[str] = []
                for p in paragraphs:
                    pl = p.lower()
                    if any(k in pl for k in ("subsidized", "subsidy", "doorstep banking", "dakiya", "no hidden charges", "without hidden charges", "instant", "competitive")):
                        benefits.append(p[:280])
                    if any(k in pl for k in ("subsidized", "subsidy", "kisan credit card", "kcc")):
                        govt_subsidies.append(p[:280])
                if location_text:
                    benefits.append(f"Service locations: {location_text}")

                # Application procedure & links
                procedure = [
                    "Visit nearest Post Office or request doorstep assistance from GDS/Postman enabled with ऋृण Setu (Rin Setu) app to generate a loan lead.",
                ]
                if offline_only:
                    procedure.append(f"{partner_name} is marked (*) as offline/assisted lead generation only (not available for online lead generation on IPPB portal).")
                elif external_apply_urls:
                    procedure.append(f"Online lead submission available via IPPB referral portal: {external_apply_urls[0]}")
                else:
                    procedure.append("Or use self-service through the IPPB Mobile Banking App.")

                app_urls = dedup_list(
                    external_apply_urls + ([partner_website] if partner_website else []),
                    max_items=6,
                )
                app_status = (
                    "offline_assisted_lead_only"
                    if offline_only
                    else ("online_lead_available" if external_apply_urls else "assisted_branch_or_doorstep_referral")
                )

                branch_contact: Dict[str, Any] = {}
                if gro.get("gro_details"):
                    branch_contact["gro_details"] = gro["gro_details"]
                if partner_website:
                    branch_contact["partner_website"] = partner_website
                if gro.get("gro_source_url"):
                    branch_contact["gro_source_url"] = gro["gro_source_url"]

                # Honest eligibility note (no fabricated age/income/CIBIL!)
                elig_notes = [
                    f"Subject to eligibility criteria and credit appraisal set by lending partner {partner_name}.",
                ]
                if any("eligible" in p.lower() or "eligibility" in p.lower() for p in paragraphs):
                    for p in paragraphs:
                        if "eligib" in p.lower():
                            elig_notes.insert(0, p[:320])
                            break

                product = LoanProduct(
                    product_id=make_product_id(page_slug, loan_name),
                    bank="india_post_payments_bank",
                    bank_name="India Post Payments Bank (IPPB)",
                    lending_partner=partner_name,
                    service_locations=location_text,
                    referral_only_notice=disclaimer
                    or "India Post Payments Bank acts as a Loan Lead Referrer to Lending Partner Banks/NBFCs on non-risk participation basis. Credit at sole discretion of Lending Banks/NBFCs.",
                    loan_name=loan_name,
                    primary_category=cat_slug,
                    category_tags=tags,
                    description=desc,
                    loan_purpose=purpose,
                    target_customers=target_customers,
                    eligibility_criteria=dedup_list(elig_notes, max_items=6),
                    employment_types=emp_types,
                    credit_score_requirement=None,
                    experience_requirement=None,
                    age_limits=AgeLimits(data_status="not_disclosed", source_url=final_url),
                    income_limits=IncomeLimits(),
                    loan_amount=LoanAmountInfo(),
                    interest_rate=ir,
                    repayment_tenure=RepaymentTenureInfo(),
                    processing_fees=None,
                    charges=ChargesInfo(),
                    special_benefits=dedup_list(benefits, max_items=8),
                    special_features=SpecialFeatures(
                        government_subsidies=dedup_list(govt_subsidies, max_items=4),
                        special_conditions=dedup_list(
                            [f"Referral partner: {partner_name}"]
                            + ([f"Service locations: {location_text}"] if location_text else []),
                            max_items=6,
                        ),
                    ),
                    collateral_requirements=CollateralRequirements(),
                    required_documents=[],
                    documents_breakdown=DocumentsBreakdown(),
                    application_links=app_urls,
                    application_info=ApplicationInfo(
                        application_status=app_status,
                        official_application_url=external_apply_urls[0] if external_apply_urls else (partner_website or final_url),
                        alternate_application_urls=app_urls[1:],
                        application_procedure=procedure,
                        branch_and_contact=branch_contact,
                    ),
                    source_urls=dedup_list([final_url] + ([gro["gro_source_url"]] if gro.get("gro_source_url") else []), max_items=5),
                    source_pdfs=[
                        pdf_url for pdf_url in source_pdfs
                        if "fibe" not in pdf_url.lower() or "fibe" in partner_name.lower()
                    ],
                    field_sources={
                        "basic_info": final_url,
                        "interest_rate": final_url,
                        "application_links": gro.get("gro_source_url") or final_url,
                    },
                    field_status={
                        "description": "verified" if desc else "not_disclosed",
                        "eligibility_criteria": "partner_discretion",
                        "age_limits": "not_disclosed",
                        "income_limits": "not_disclosed",
                        "loan_amount": "not_disclosed",
                        "interest_rate": "verified" if (ir.min_rate_pct is not None or ir.max_rate_pct is not None) else "not_disclosed",
                        "repayment_tenure": "not_disclosed",
                        "processing_fees": "not_disclosed",
                        "collateral_requirements": "not_disclosed",
                        "special_benefits": "verified" if benefits else "not_disclosed",
                        "required_documents": "not_disclosed",
                        "application_links": app_status,
                    },
                    extraction_method="html_bs4",
                    is_js_rendered=is_js,
                    published_effective_date=last_updated,
                    last_updated_date=last_updated,
                    verified_at=verified_at,
                )
                products.append(product)

    return products


def deduplicate_products(products: List[LoanProduct]) -> Tuple[List[LoanProduct], int]:
    """Deduplicate by normalized (loan_name, primary_category), keeping richer records."""
    buckets: Dict[Tuple[str, str], LoanProduct] = {}
    merged = 0
    for p in products:
        key = (normalize_key(p.loan_name), p.primary_category)
        if key not in buckets:
            buckets[key] = p
            continue
        merged += 1
        existing = buckets[key]
        existing.source_urls = dedup_list(existing.source_urls + p.source_urls, max_items=6)
        existing.source_pdfs = dedup_list(existing.source_pdfs + p.source_pdfs, max_items=8)
        existing.application_links = dedup_list(existing.application_links + p.application_links, max_items=6)
        if existing.interest_rate.min_rate_pct is None and p.interest_rate.min_rate_pct is not None:
            existing.interest_rate = p.interest_rate
    return list(buckets.values()), merged
