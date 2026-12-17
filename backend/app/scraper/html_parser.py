"""BeautifulSoup HTML extractor & Indian financial field parser for Canara Bank Liferay pages."""

from __future__ import annotations

import hashlib
import html as html_lib
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from app.scraper.config import CANARA_BASE_URL, GLOBAL_BOILERPLATE_PATTERNS
from app.scraper.http_client import validate_application_url
from app.scraper.models import (
    AgeLimits,
    ApplicationDetails,
    ChargesInfo,
    CollateralInfo,
    DocumentsBreakdown,
    IncomeLimits,
    InterestRateInfo,
    LoanAmountRange,
    LoanProductRecord,
    RepaymentTenure,
    SpecialFeaturesInfo,
)

# Section titles normalized into semantic buckets
TAB_SECTION_ALIASES: Dict[str, str] = {
    "benefits": "benefits",
    "purpose": "purpose",
    "about": "purpose",
    "features": "features",
    "applicability": "features",
    "quantum": "quantum",
    "eligibility": "eligibility",
    "interest rates": "interest_rates",
    "interest rate": "interest_rates",
    "interest rate and charges": "interest_rates",
    "interest rate & charges": "interest_rates",
    "interest rate & conditions": "interest_rates",
    "fees and charges": "fees",
    "service charges": "fees",
    "required documents": "documents",
    "documents required": "documents",
    "documents to be obtained": "documents",
    "apply online": "apply_online",
    "terms and conditions": "terms",
    "terms & conditions": "terms",
    "interest subvention": "benefits",
    "project cost": "quantum",
    "faq": "faqs",
    "faqs": "faqs",
}


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _is_boilerplate_url(url: str) -> bool:
    lower = url.lower()
    return any(pat in lower for pat in GLOBAL_BOILERPLATE_PATTERNS)


def _extract_scoped_container(soup: BeautifulSoup) -> Tag:
    """Isolate the product's main HTML container and strip global header/nav/footer/related-product chrome."""
    for sel in (
        "header",
        "nav.canara-navigation",
        ".top-header",
        ".mega-menu",
        "footer",
        ".cp-footer",
        ".related-product",
        ".product-carousel",
        ".owl-carousel",
        ".breadcrumb",
        ".accessibility",
        "script",
        "style",
        "noscript",
    ):
        for el in soup.select(sel):
            el.decompose()

    for h in soup.find_all(["h2", "h3", "h4", "div"]):
        txt = _clean_text(h.get_text(" ")).lower()
        if txt in {"related product", "quick access"}:
            parent_section = h.find_parent(["section", "div"])
            if parent_section and len(_clean_text(parent_section.get_text(" "))) < 4000:
                parent_section.decompose()

    for selector in (
        ".static-tabs-section",
        ".content-bg",
        "#main-content",
        "#content",
        "main",
    ):
        found = soup.select_one(selector)
        if found and len(_clean_text(found.get_text(" "))) > 80:
            for nav in found.select(".canara-navigation, .top-header, .mega-menu, .cp-footer"):
                nav.decompose()
            return found

    body_or_root = soup.body or soup
    for nav in body_or_root.select(".canara-navigation, .top-header, .mega-menu, .cp-footer, .owl-carousel"):
        nav.decompose()
    return body_or_root


def _extract_title(soup: BeautifulSoup, container: Tag, fallback_title: Optional[str]) -> str:
    for selector in ("h1.page-title", "h1.main-heading", "h1", "h2.field-title"):
        h = container.select_one(selector) or soup.select_one(selector)
        if h:
            title = _clean_text(h.get_text(" "))
            if title and "welcome to canara bank" not in title.lower():
                return title

    if soup.title and soup.title.string:
        raw_title = _clean_text(soup.title.string)
        raw_title = re.split(r"\s*[|–-]\s*Canara Bank", raw_title, maxsplit=1, flags=re.I)[0].strip()
        if raw_title:
            return raw_title

    return fallback_title or "Canara Bank Loan Scheme"


def _extract_sections(container: Tag) -> Tuple[Dict[str, List[str]], List[str], List[Dict[str, str]], List[str]]:
    """Extract semantic sections from Liferay tabs, 2-col tables, and headings."""
    sections: Dict[str, List[str]] = {}
    valid_apply_links: List[str] = []
    invalid_apply_links: List[Dict[str, str]] = []
    pdf_links: List[str] = []

    def collect_links(node: Tag, bucket_is_apply: bool = False) -> None:
        for a in node.find_all("a", href=True):
            raw_href = html_lib.unescape(a["href"].strip())
            if not raw_href:
                continue
            label = _clean_text(a.get_text(" ")).lower()
            if raw_href.startswith("#") or raw_href.lower().startswith("javascript"):
                if bucket_is_apply or "apply" in label:
                    invalid_apply_links.append({"url": raw_href, "reason": "non_http_action"})
                continue
            full = urljoin(CANARA_BASE_URL, raw_href).replace(" ", "%20")
            if _is_boilerplate_url(full):
                continue
            is_pdf = full.lower().split("?")[0].endswith(".pdf") or "/documents/d/" in full.lower()
            if is_pdf:
                if "application" in label or bucket_is_apply:
                    ok, reason = validate_application_url(full)
                    if ok and full not in valid_apply_links:
                        valid_apply_links.append(full)
                    elif not ok and reason:
                        invalid_apply_links.append({"url": full, "reason": reason})
                if full not in pdf_links:
                    pdf_links.append(full)
            elif bucket_is_apply or any(
                k in label or k in full.lower()
                for k in ("apply", "digiloans", "gila_crm", "pmvidyalaxmi", "jansamarth", "creditcard", "alosportal", "loanportal", "canarites")
            ):
                ok, reason = validate_application_url(full)
                if ok:
                    if full not in valid_apply_links:
                        valid_apply_links.append(full)
                elif reason and reason != "irrelevant_utility_link":
                    invalid_apply_links.append({"url": full, "reason": reason})

    tabs = container.find_all(attrs={"role": "tab"})
    if tabs:
        for tab in tabs:
            tab_label = _clean_text(tab.get_text(" ")).lower()
            norm_bucket = TAB_SECTION_ALIASES.get(tab_label, tab_label)
            collect_links(tab, bucket_is_apply=(norm_bucket == "apply_online"))

            panel_id = (
                tab.get("aria-controls")
                or tab.get("data-bs-target")
                or tab.get("data-target")
                or (tab.get("href") if str(tab.get("href") or "").startswith("#") else None)
            )
            if not panel_id:
                anchor = tab.find("a", href=True)
                if anchor and str(anchor.get("href") or "").startswith("#"):
                    panel_id = anchor.get("href")
            if isinstance(panel_id, str):
                panel_id = panel_id.lstrip("#").strip()
            panel = container.find(id=panel_id) if panel_id else None
            if panel:
                collect_links(panel, bucket_is_apply=(norm_bucket == "apply_online"))
                lines = _extract_lines_from_node(panel)
                if lines:
                    sections.setdefault(norm_bucket, []).extend(lines)

    if not sections:
        for panel in container.find_all(attrs={"role": "tabpanel"}):
            lines = _extract_lines_from_node(panel)
            if lines:
                sections.setdefault("features", []).extend(lines)
                collect_links(panel)

    for table in container.find_all("table"):
        if table.find_parent(attrs={"role": "tabpanel"}):
            continue
        collect_links(table)
        for tr in table.find_all("tr"):
            cells = [_clean_text(c.get_text(" ")) for c in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if len(cells) >= 2:
                k = cells[0].lower().rstrip(":")
                v = " ".join(cells[1:])
                if k in {"particulars", "sl. no", "sl no"}:
                    continue
                if "purpose" in k:
                    sections.setdefault("purpose", []).append(v)
                elif "eligib" in k:
                    sections.setdefault("eligibility", []).append(v)
                elif "quantum" in k or "limit" in k or "amount" in k:
                    sections.setdefault("quantum", []).append(v)
                elif "rate of interest" in k or "interest" in k:
                    sections.setdefault("interest_rates", []).append(v)
                elif "repayment" in k or "tenure" in k or "period" in k:
                    sections.setdefault("repayment", []).append(v)
                elif "fee" in k or "charge" in k:
                    sections.setdefault("fees", []).append(v)
                elif "document" in k:
                    sections.setdefault("documents", []).append(v)
                elif "relaxation" in k or "benefit" in k or "subvention" in k:
                    sections.setdefault("benefits", []).append(v)
                else:
                    sections.setdefault("features", []).append(f"{cells[0]}: {v}")

    if not sections:
        collect_links(container)
        current_bucket = "features"
        chrome_ui_prefixes = (
            "text size:",
            "skip to main content",
            "screen reader access",
            "divyangjan accessible centres",
            "aadhaar enabled payment system",
            "canara hsbc life insurance",
            "related product",
            "quick access",
        )
        for node in container.find_all(["h2", "h3", "h4", "strong", "p", "li"]):
            if node.find_parent("table"):
                continue
            txt = _clean_text(node.get_text(" "))
            if not txt:
                continue
            lower = txt.lower().rstrip(":")
            if any(lower.startswith(cp) for cp in chrome_ui_prefixes):
                continue
            if node.name in {"h2", "h3", "h4", "strong"} and len(txt) < 70:
                if any(w in lower for w in ("purpose", "about", "objective")):
                    current_bucket = "purpose"
                    continue
                if "eligib" in lower:
                    current_bucket = "eligibility"
                    continue
                if any(w in lower for w in ("quantum", "cover", "limit", "amount")):
                    current_bucket = "quantum"
                    continue
                if any(w in lower for w in ("interest", "roi", "rate")):
                    current_bucket = "interest_rates"
                    continue
                if any(w in lower for w in ("fee", "charge", "guarantee fee")):
                    current_bucket = "fees"
                    continue
                if "repayment" in lower or "tenure" in lower:
                    current_bucket = "repayment"
                    continue
                if "document" in lower:
                    current_bucket = "documents"
                    continue
                if "benefit" in lower or "waiver" in lower or "concession" in lower:
                    current_bucket = "benefits"
                    continue
                if "faq" in lower:
                    current_bucket = "faqs"
                    continue
            sections.setdefault(current_bucket, []).append(txt)
    else:
        collect_links(container)

    for key, vals in list(sections.items()):
        seen = set()
        deduped = []
        for v in vals:
            if v and v not in seen:
                seen.add(v)
                deduped.append(v)
        sections[key] = deduped

    return sections, valid_apply_links, invalid_apply_links, pdf_links


def _extract_lines_from_node(node: Tag) -> List[str]:
    lines: List[str] = []
    for el in node.find_all(["li", "p", "tr", "h3", "h4"], recursive=True):
        if el.name == "p" and el.find_parent(["li", "td", "th"]):
            continue
        if el.name == "li" and el.find_parent(["td", "th"]):
            continue
        if el.name == "tr":
            cells = [_clean_text(td.get_text(" ")) for td in el.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if cells:
                lines.append(" | ".join(cells))
            continue
        txt = _clean_text(el.get_text(" "))
        if txt:
            lines.append(txt)

    if not lines:
        raw = _clean_text(node.get_text(" "))
        if raw:
            lines.append(raw)
    return lines


def _parse_indian_currency_to_inr(num_str: str, unit_str: str) -> Optional[float]:
    cleaned = num_str.replace(",", "").strip()
    if not cleaned or not re.match(r"^\d+(?:\.\d+)?$", cleaned):
        return None
    val = float(cleaned)
    u = unit_str.lower().strip()
    if u.startswith(("cr", "crore")):
        return round(val * 10_000_000, 2)
    if u.startswith(("lac", "lakh")):
        return round(val * 100_000, 2)
    if u.startswith(("k", "thousand")):
        return round(val * 1_000, 2)
    return round(val, 2)


def _is_non_borrower_age_clause(clause: str) -> bool:
    low = clause.lower()
    if re.search(
        r"\bage\s+of\s+(?:the\s+)?(?:flat|house|building|property|vehicle|car|machine|unit|enterprise|asset)\b",
        low,
    ):
        # Allow through only if sentence also explicitly mentions borrower/applicant/spouse age
        if not re.search(r"\b(?:borrower|applicant|spouse|co-obligant|beneficiar|pensioner|entry\s+age)\b", low):
            return True
    if "age proof" in low and not re.search(r"\d{2}\s*years|\b(?:above|below|under|over|min|max)\b", low):
        return True
    if "% age" in low:
        return True
    if re.search(
        r"\b(?:years?\s+(?:old|of\s+(?:service|confirmed\s+service|experience|business|standing|existence|vintage|nri\s+status))|(?:last|past|previous)\s+\d+\s+years|title\s+deeds[^.|]{0,40}\d+\s+years|encumbrance[^.|]{0,40}\d+\s+years)\b",
        low,
    ) and not re.search(
        r"\b(?:entry\s+age|exit\s+age|minimum(?:\s+entry)?\s+age|maximum(?:\s+entry)?\s+age|years?\s+of\s+age|aged\s+\d{2}|age\s*[:\-]?\s*\d{2}|age\s+(?:limit|criteria|of\s+(?:the\s+)?(?:applicant|borrower|beneficiar))|attaining\s+\d{2}|attains?\s+(?:the\s+)?age|reaches\s+\d{2}\s+years|over\s+the\s+age\s+of|below\s+\d{2}\s+years|aged\s+below)\b",
        low,
    ):
        return True
    return False


def _detect_applicant_category_label(clause: str) -> Optional[str]:
    low = clause.lower()
    if any(k in low for k in ("co-obligant", "co-obligation", "legal heir", "jointly", "joint borrower", "spouse")):
        if "spouse" in low:
            return "Joint Borrower / Spouse"
        if "legal heir" in low:
            return "Co-obligant / Earning Legal Heir"
        return "Joint / Co-obligant Borrower"
    if "self-employed" in low or "self employed" in low or "non-salaried" in low:
        return "Self-Employed / Non-Salaried"
    if "salaried" in low:
        return "Salaried"
    if "family pensioner" in low:
        return "Family Pensioner"
    if "pensioner" in low:
        return "Pensioner"
    if "nri" in low:
        return "NRI"
    if "case-to-case" in low or "case to case" in low:
        return "Case-to-Case Relaxation"
    if "student" in low:
        return "Student"
    return None


def parse_age_limits(text: str, source_url: Optional[str] = None) -> AgeLimits:
    """Extract verified min/max/maturity ages and category conditions without inventing defaults."""
    if not text:
        return AgeLimits(data_status="not_found", source_url=source_url)

    min_age: Optional[int] = None
    max_age: Optional[int] = None
    maturity_age: Optional[int] = None
    category_conditions: List[Dict[str, Any]] = []
    matched_clauses: List[str] = []
    seen_cond_texts: set = set()

    def _add_condition(cat_label: str, c_min: Optional[int], c_max: Optional[int], c_mat: Optional[int], raw_c: str) -> None:
        cleaned_c = _clean_text(raw_c)[:280]
        key = (cat_label, cleaned_c)
        if key in seen_cond_texts:
            return
        seen_cond_texts.add(key)
        category_conditions.append(
            {
                "applicant_category": cat_label,
                "min_age_years": c_min,
                "max_age_years": c_max,
                "age_at_loan_maturity": c_mat,
                "condition_text": cleaned_c,
            }
        )

    # 1. Pensioner / structured repayment age-slab tables (e.g., Canara Pension)
    slab_pat = re.compile(
        r"(Below\s+\d{2}\s+years|\d{2}\s*[-–to]+\s*\d{2}\s+years)\s*\|\s*[^|]{1,45}\|\s*[^|]{1,45}\|\s*Up\s*to\s*(\d{2})\s+years",
        re.I,
    )
    slab_matches = list(slab_pat.finditer(text))
    if slab_matches:
        s_mins: List[int] = []
        s_maxs: List[int] = []
        s_mats: List[int] = []
        has_unbounded_low = False
        for sm in slab_matches:
            sanction_lbl = _clean_text(sm.group(1))
            rep_age = int(sm.group(2))
            row_txt = _clean_text(sm.group(0))
            matched_clauses.append(row_txt)
            c_min: Optional[int] = None
            c_max: Optional[int] = None
            m_below = re.match(r"below\s+(\d{2})", sanction_lbl, re.I)
            m_rng = re.match(r"(\d{2})\s*[-–to]+\s*(\d{2})", sanction_lbl, re.I)
            if m_below:
                has_unbounded_low = True
                c_max = int(m_below.group(1))
                s_maxs.append(c_max)
            elif m_rng:
                c_min, c_max = int(m_rng.group(1)), int(m_rng.group(2))
                s_mins.append(c_min)
                s_maxs.append(c_max)
            if 35 <= rep_age <= 95:
                s_mats.append(rep_age)
            _add_condition(f"Pensioner (Sanction Age: {sanction_lbl})", c_min, c_max, rep_age, row_txt)

        if s_mins and not has_unbounded_low:
            min_age = min(s_mins)
        if s_maxs:
            max_age = max(s_maxs)
        if s_mats:
            maturity_age = max(s_mats)

    # 2. Split remaining prose into clean sentences / pipe-separated segments
    segments = re.split(
        r"(?<!\bRs)(?<!\bNo)(?<!\bMin)(?<!\bMax)(?<!\bp\.a)(?<!\bp\.m)(?<!\d)\.(?!\d)(?=\s|$)|[\n!?;|]+",
        text,
        flags=re.I,
    )

    for raw_seg in segments:
        clause = _clean_text(raw_seg)
        if not clause or len(clause) < 8:
            continue
        if not re.search(r"\b(?:age|aged|years?|yrs?|attaining|attains?|reaches)\b", clause, re.I):
            continue
        if not re.search(r"\d{2}", clause):
            continue
        if _is_non_borrower_age_clause(clause):
            continue

        low = clause.lower()
        clause_matched = False

        # Detect whether this clause primarily describes a secondary/co-obligant/conditional rule
        is_joint_or_heir_only = bool(
            re.search(r"if\s+the\s+entry\s+age\s+of\s+the\s+main\s+borrower\s+is\s+\d{2}\s+years\s*(?:&|and)\s*above", low)
            or re.search(r"co-oblig(?:ant|ation)\s+of\s+(?:earning\s+)?legal\s+heir", low)
            or ("couples will be eligible" in low and "spouse/joint borrower" in low)
        )
        is_case_to_case = "case-to-case" in low or "case to case" in low

        # A. Maturity / Exit age at loan closure / repayment
        maturity_vals: List[int] = []
        maturity_patterns = (
            r"(?:before\s+attaining|till\s+(?:the\s+)?(?:borrower|applicant)?\s*attains?(?:\s+the)?\s+age\s+of|until\s+(?:the\s+)?(?:applicant(?:/co-obligant)?|borrower)\s+(?:reaches|attains))\s*(\d{2})\s*(?:years?)?",
            r"(?:up\s*to|upto)\s*(\d{2})\s*years\s*(?:of\s+age\s+of\s+(?:the\s+)?(?:borrower|applicant)|of\s+the\s+borrower(?:\s+at\s+the\s+time\s+of\s+closure)?)",
            r"(?:borrower|applicant)\s+age\s+shall\s+(?:not\s+exceed|be\s+capped\s+at)[^0-9]{0,20}(\d{2})",
            r"age\s+at\s+(?:the\s+time\s+of\s+)?(?:full\s+)?repayment[^0-9]{0,20}(?:up\s*to\s+)?(\d{2})\s*years?",
            r"(\d{2})\s*years?\s+at\s+(?:the\s+time\s+of\s+)?(?:loan\s+)?maturity",
        )
        for mpat in maturity_patterns:
            for mm in re.finditer(mpat, clause, re.I):
                val = int(mm.group(1))
                if 35 <= val <= 95:
                    maturity_vals.append(val)
                    clause_matched = True

        # Also catch "up to the age of 60 years" inside explicit Repayment lines
        if re.search(r"\brepayment\b|\bclosure\b|\bliability\b|\bmaturity\b", low):
            for mm in re.finditer(r"(?:up\s*to|upto|before)\s+(?:the\s+)?age\s+of\s+(\d{2})\s*years?", clause, re.I):
                val = int(mm.group(1))
                if 35 <= val <= 95:
                    maturity_vals.append(val)
                    clause_matched = True

        if maturity_vals:
            best_mat = max(maturity_vals)
            if maturity_age is None or best_mat > maturity_age:
                maturity_age = best_mat
            if is_case_to_case:
                _add_condition("Case-to-Case Extended Maturity", None, None, best_mat, clause)

        # B. Entry / Borrower age bounds (do not mix standalone maturity-only repayment lines or joint-heir overrides)
        is_pure_repayment_line = bool(
            re.search(r"^\s*(?:repayment|tenure|the\s+maximum\s+repayment|the\s+loan\s+can\s+be\s+repaid)", low)
            and "entry age" not in low
        )

        if not is_pure_repayment_line:
            c_min_val: Optional[int] = None
            c_max_val: Optional[int] = None

            # B1. Paired explicit Minimum + Maximum entry age (e.g. "Minimum entry age 21 years & Maximum entry Age 55 years", "Minimum age 21 years and maximum age 60")
            m_pair_min = re.search(
                r"(?:min(?:imum)?(?:\s+entry)?\s+age(?:\s+limit)?(?:\s+of\s+(?:the\s+)?applicant)?)\s*[:\-]?\s*(?:is|of|shall\s+be)?\s*(\d{2})(?:\s*(?:years?|yrs?))?",
                clause,
                re.I,
            )
            m_pair_max = re.search(
                r"(?:max(?:imum)?(?:\s+entry)?\s+age(?:\s+limit)?(?:\s+of\s+(?:the\s+)?applicant)?)\s*[:\-]?\s*(?:is|of|shall\s+be|up\s*to)?\s*(\d{2})(?:\s*(?:years?|yrs?))?",
                clause,
                re.I,
            )
            if m_pair_min:
                v = int(m_pair_min.group(1))
                if 15 <= v <= 80:
                    c_min_val = v
                    clause_matched = True
            if m_pair_max:
                v = int(m_pair_max.group(1))
                if 20 <= v <= 90:
                    c_max_val = v
                    clause_matched = True

            # B2. Range patterns (e.g., "21 years to 75 years", "18 to 40 years", "between 18 and 60 years", "21 and 60 years of age")
            if c_min_val is None and c_max_val is None:
                m_range = re.search(
                    r"(?:(?:entry\s+)?age[^.|;]{0,45}?)?\b(\d{2})\s*(?:years?|yrs?)?\s*(?:to|-|–|and)\s*(\d{2})\s*(?:years?|yrs?)(?:\s+of\s+age)?",
                    clause,
                    re.I,
                )
                if m_range and (
                    "age" in clause.lower() or "borrower" in clause.lower() or "applicant" in clause.lower()
                ):
                    lo, hi = int(m_range.group(1)), int(m_range.group(2))
                    if 15 <= lo < hi <= 90:
                        c_min_val, c_max_val = lo, hi
                        clause_matched = True

            # B3. Single lower-bound ("over the age of 18 years", "above 60 years of age", "entry age ... shall be 21 years", "aged 18 years and above", "completed 18 years")
            if c_min_val is None:
                for min_pat in (
                    r"(?:over\s+the\s+age\s+of|above(?:\s+the\s+age\s+of)?|more\s+than)\s*(\d{2})\s*(?:years?|yrs?)",
                    r"(?:entry\s+age\s+(?:of\s+the\s+borrower\s+)?shall\s+be|attained(?:\s+the\s+age\s+of)?|completed(?:\s+the\s+age\s+of)?|not\s+less\s+than)\s*(\d{2})\s*(?:years?|yrs?)",
                    r"(\d{2})\s*(?:years?|yrs?)\s*(?:of\s+age\s+)?(?:&|and)\s+above",
                    r"aged\s+(\d{2})\s*(?:years?|yrs?)\s+or\s+above",
                ):
                    # Avoid capturing "above 65 years ... legal heir" as main min_age
                    if is_joint_or_heir_only or "beyond 65" in low:
                        break
                    m_lo = re.search(min_pat, clause, re.I)
                    if m_lo:
                        # Skip if immediately preceded by "entry age of main borrower is 60 years & above" conditional
                        before = low[: m_lo.start()]
                        if "if " in before and "joint" in low:
                            continue
                        v = int(m_lo.group(1))
                        if 15 <= v <= 80:
                            c_min_val = v
                            clause_matched = True
                            break

            # B4. Single upper-bound ("entry age ... less than 60 years", "Age of applicant should be less than 60 years", "aged below 60 years")
            if c_max_val is None:
                for max_pat in (
                    r"(?:entry\s+age(?:\s+of\s+(?:the\s+)?(?:borrower|applicant))?\s+(?:shall|should)\s+be\s+(?:less\s+than|below|under|not\s+exceeding|not\s+more\s+than)|age\s+(?:of\s+(?:the\s+)?(?:applicant|borrower)\s+)?should\s+be\s+(?:less\s+than|below|under))\s*(\d{2})\s*(?:years?|yrs?)",
                    r"(?:aged\s+below|below\s+the\s+age\s+of)\s*(\d{2})\s*(?:years?|yrs?)",
                ):
                    m_hi = re.search(max_pat, clause, re.I)
                    if m_hi:
                        v = int(m_hi.group(1))
                        if 20 <= v <= 90:
                            c_max_val = v
                            clause_matched = True
                            break

            if is_joint_or_heir_only:
                # Preserve exact secondary/joint/legal-heir rule in category_age_conditions without clobbering primary bounds
                cat_lbl = _detect_applicant_category_label(clause) or "Joint / Co-obligant Condition"
                j_min = None
                j_max = None
                m_spouse = re.search(r"spouse/joint\s+borrower\s+should\s+be\s+more\s+than\s+(\d{2})", low)
                m_heir = re.search(r"legal\s+heir\s+aged\s+below\s+(\d{2})", low)
                if m_spouse:
                    j_min = int(m_spouse.group(1))
                if m_heir:
                    j_max = int(m_heir.group(1))
                _add_condition(cat_lbl, j_min, j_max, None, clause)
                clause_matched = True
            elif c_min_val is not None or c_max_val is not None:
                cat_lbl = _detect_applicant_category_label(clause)
                if cat_lbl:
                    _add_condition(cat_lbl, c_min_val, c_max_val, maturity_vals[0] if maturity_vals else None, clause)
                if c_min_val is not None:
                    min_age = min(min_age, c_min_val) if min_age is not None else c_min_val
                if c_max_val is not None:
                    max_age = max(max_age, c_max_val) if max_age is not None else c_max_val

            # Also check for co-obligation clause embedded in the SAME sentence as entry age
            if "legal heir" in low and not is_joint_or_heir_only:
                m_heir = re.search(r"legal\s+heir\s+aged\s+(?:below|under)\s+(\d{2})", low)
                if m_heir:
                    _add_condition("Co-obligant Legal Heir (Applicant > 65)", None, int(m_heir.group(1)), None, clause)
                    clause_matched = True

        if clause_matched and clause not in matched_clauses:
            matched_clauses.append(clause)

    raw_text = " | ".join(matched_clauses)[:700].strip() if matched_clauses else None
    has_data = any(
        [
            min_age is not None,
            max_age is not None,
            maturity_age is not None,
            bool(raw_text),
        ]
    )
    if not has_data:
        return AgeLimits(data_status="not_found", source_url=source_url)

    return AgeLimits(
        min_age_years=min_age,
        max_age_years=max_age,
        age_at_loan_maturity=maturity_age,
        category_age_conditions=category_conditions,
        raw_text=raw_text,
        data_status="verified",
        source_url=source_url,
    )


def parse_income_limits(text: str) -> IncomeLimits:
    if not text:
        return IncomeLimits()
    min_monthly: Optional[float] = None
    min_annual: Optional[float] = None
    max_annual: Optional[float] = None
    raw_matches: List[str] = []

    sentences = re.split(
        r"(?<!\bRs)(?<!\bNo)(?<!\bMin)(?<!\bMax)(?<!\bp\.a)(?<!\bp\.m)(?<!\d)\.(?!\d)(?=\s|$)|[\n!?|]+",
        text,
        flags=re.I,
    )
    for raw_sent in sentences:
        sent = _clean_text(raw_sent)
        if not sent:
            continue
        if not re.search(r"income|salary|net\s+take\s+home|nthp?|gross\s+annual|gross\s+per\s+annum", sent, re.I):
            continue
        if re.search(r"withdrawal\s+fee|minimum\s+repayment|card\s+replacement|duplicate\s+statement|cheque\s+dishonor|late\s+payment\s+fee", sent, re.I):
            continue
        if re.search(r"Rs\.?|₹|\d+\s*(?:%|times)", sent, re.I):
            raw_matches.append(sent)
            val_m = re.search(
                r"(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr)?",
                sent,
                re.I,
            )
            if val_m:
                inr = _parse_indian_currency_to_inr(val_m.group(1), val_m.group(2) or "")
                if inr is None or inr < 1000:
                    continue
                lower_s = sent.lower()
                is_annual = bool(re.search(r"\bp\.?\s*a\.?\b|annual|per\s+annum", lower_s))
                is_monthly = bool(re.search(r"\bper\s+month\b|\bmonthly\b|\bp\.?\s*m\.?\b|take\s+home|\bnth\b", lower_s))
                if any(w in lower_s for w in ("not exceed", "maximum", "upto", "up to", "ceiling")):
                    if is_annual:
                        max_annual = max_annual or inr
                elif is_monthly:
                    min_monthly = min_monthly or inr
                elif is_annual or "gross" in lower_s:
                    min_annual = min_annual or inr

    if not raw_matches:
        return IncomeLimits()
    return IncomeLimits(
        min_monthly_income_inr=min_monthly,
        min_annual_income_inr=min_annual,
        max_annual_income_inr=max_annual,
        raw_text=" | ".join(raw_matches[:3]),
    )


def _extract_special_purpose_limits(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Separate special sub-purpose limits (e.g., repairs/renovations, two-wheelers) from main scheme limits."""
    sub_limit_patterns = (
        ("Repairs / Renovations", re.compile(r"repairs?\s*/?\s*renovations?[^.]{0,160}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
        ("Furnishing Cost", re.compile(r"furnishing[^.]{0,120}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
        ("Two-Wheeler Vehicle", re.compile(r"(?:2|two)[- ]?wheelers?[^.]{0,120}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
        ("Pre-Owned / Used Car", re.compile(r"(?:pre[- ]owned\s+(?:car|cars|vehicle|vehicles|4[- ]?wheeler|two[- ]?wheeler)|used\s+(?:car|cars|vehicle|vehicles|4[- ]?wheeler|two[- ]?wheeler)|second[- ]hand\s+(?:car|cars|vehicle|vehicles))[^.]{0,120}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
        ("Solar Installation", re.compile(r"solar[^.]{0,120}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
        ("Debt Swap (per member)", re.compile(r"debt\s+swap[^.]{0,120}?(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?", re.I)),
    )
    special_limits: List[Dict[str, Any]] = []
    seen_special: set = set()
    general_lines: List[str] = []

    for ln in lines:
        # Split sentences inside line so a repairs clause doesn't mask a general clause in the same line
        sub_clauses = re.split(
            r"(?<!\bRs)(?<!\bNo)(?<!\bMin)(?<!\bMax)(?<!\bp\.a)(?<!\bp\.m)(?<!\d)\.(?!\d)(?=\s|$)|[!?]\s+|\s*\|\s*",
            ln,
            flags=re.I,
        )
        kept_clauses: List[str] = []
        for clause in sub_clauses:
            matched_sub = False
            for purpose_name, pat in sub_limit_patterns:
                m = pat.search(clause)
                if m:
                    inr = _parse_indian_currency_to_inr(m.group(1), m.group(2) or "")
                    if inr is not None:
                        dedup_key = (purpose_name, inr)
                        if dedup_key not in seen_special:
                            seen_special.add(dedup_key)
                            special_limits.append(
                                {"purpose": purpose_name, "max_amount_inr": inr, "raw_text": clause.strip()[:260]}
                            )
                        matched_sub = True
                        break
            if not matched_sub and clause.strip():
                kept_clauses.append(clause.strip())
        if kept_clauses:
            general_lines.append(" | ".join(kept_clauses))

    return special_limits, general_lines


def parse_loan_amount(
    quantum_lines: List[str],
    fallback_text: str = "",
    all_lines: Optional[List[str]] = None,
) -> LoanAmountRange:
    def _is_non_quantum_clause(line: str) -> bool:
        low = line.lower().strip()
        if low.startswith((
            "security |",
            "security:",
            "margin |",
            "margin:",
            "collateral |",
            "collateral:",
            "processing fee",
            "processing charge",
            "documentation charge",
            "documentation fee",
            "inspection charge",
            "inspection fee",
            "valuation charge",
            "legal charge",
            "service charge",
            "penal charge",
        )):
            return True
        if (
            "security to be stipulated" in low
            or "hypothecation" in low
            or "mortgage of" in low
            or "charge creation" in low
            or "in states where" in low
            or "inactivity fee" in low
            or "threshold limit" in low
            or "minimum due amount" in low
            or "minimum amount due" in low
            or "% of the loan amount" in low
            or "% on the loan amount" in low
            or "per inspection" in low
            or "per lakh" in low
            or "per lac" in low
            or re.search(r"for\s+loans?\s+up\s*to\b", low)
            or re.search(r"for\s+loans?\s+above\b", low)
            or re.search(r"up\s*to\s+rs\.?.*?\b(?:nil|margin)\b", low)
            or re.search(r"above\s+rs\.?.*?\d+\s*%", low)
        ):
            return True
        return any(
            kw in low
            for kw in (
                "margin",
                "collateral",
                "security",
                "processing fee",
                "processing charge",
                "documentation charge",
                "documentation fee",
                "inspection charge",
                "inspection fee",
                "valuation charge",
                "legal charge",
                "guarantee fee",
                "stamp duty",
                "take home",
                "annual income",
            )
        ) and not any(
            qkw in low
            for qkw in ("maximum loan", "minimum loan", "limit of loan", "need based", "no upper limit", "quantum of loan", "maximum quantum")
        )

    special_limits, general_lines = _extract_special_purpose_limits(quantum_lines)
    split_general: List[str] = []
    for gl in general_lines:
        for seg in re.split(
            r"\s*\|\s*|(?=\b(?:Documentation|Inspection|Processing|Valuation|Legal|Service|Repayment)\s+(?:Charges?|Fees?|tenure)\b)|(?=(?:Maximum\s+Credit\s+Limit|Minimum\s+credit(?:\s+card)?\s+limit|Cash-Withdrawal\s+Limit|Expected\s+minimum|Inactivity\s+Fee|Eligible\s+credit\s+limit)\b)",
            gl,
            flags=re.I,
        ):
            s = seg.strip()
            if s:
                split_general.append(s)
    clean_lines = [ln for ln in split_general if not _is_non_quantum_clause(ln)]
    joined = " ".join(clean_lines) if clean_lines else fallback_text

    # Extract margin requirement across all lines if present
    margin_parts: List[str] = []
    for ln in (all_lines or quantum_lines):
        if re.search(r"\bmargin\b", ln, re.I):
            margin_parts.append(ln.strip())
    margin_req = " | ".join(dict.fromkeys(margin_parts))[:350] if margin_parts else None

    # Extract income-based loan multipliers (e.g., "6 times of annual gross income", "24 months salary")
    mult_matches: List[str] = []
    for ln in (all_lines or quantum_lines):
        m_mult = re.search(
            r"(?:up\s*to|max(?:imum)?[^.]{0,30}?)?\d+\s*(?:times|years['’]?|months['’]?)\s*(?:of\s+)?(?:annual\s+gross|gross\s+(?:annual|monthly)|net\s+monthly|monthly)?\s*(?:salary|income)[^.|]*",
            ln,
            re.I,
        )
        if m_mult:
            mult_matches.append(m_mult.group(0).strip())
    income_multiplier = " | ".join(dict.fromkeys(mult_matches))[:300] if mult_matches else None

    if not joined and not special_limits and not margin_req and not income_multiplier:
        return LoanAmountRange()

    no_upper = bool(re.search(r"no\s+upper\s+limit|need[\s-]+based", joined, re.I))
    min_amt: Optional[float] = None
    max_amt: Optional[float] = None

    m_min = re.search(
        r"(?:min(?:imum)?(?:\s+(?:loan|quantum|credit(?:\s+card)?\s+limit|limit)(?:\s+(?:amount|limit))?(?:\s+(?:of|is))?)?)\s*[:\-|\s]*\s*(?:above\s+)?(?:Rs\.?|₹)\s*\.?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
        joined,
        re.I,
    )
    if m_min:
        min_amt = _parse_indian_currency_to_inr(m_min.group(1), m_min.group(2) or "")

    m_max = re.search(
        r"(?:max(?:imum)?(?:\s+(?:loan|quantum|credit(?:\s+card)?\s+limit(?:\s+per\s+month)?|limit)(?:\s+(?:amount|limit))?(?:\s+(?:of|is))?)?|subject\s+to\s+a\s+maximum\s+of|with\s+a\s+maximum\s+of|up\s*to(?:\s+a\s+maximum\s+of)?|upto|overall\s+limit(?:\s+of)?)\s*[:\-|\s]*\s*(?:Rs\.?|₹)\s*\.?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
        joined,
        re.I,
    )
    if m_max and not no_upper:
        max_amt = _parse_indian_currency_to_inr(m_max.group(1), m_max.group(2) or "")

    m_range = re.search(
        r"(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?\s*(?:to|-|–)\s*(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr|K)?",
        joined,
        re.I,
    )
    if m_range:
        if min_amt is None:
            min_amt = _parse_indian_currency_to_inr(m_range.group(1), m_range.group(2) or "")
        if max_amt is None and not no_upper:
            max_amt = _parse_indian_currency_to_inr(m_range.group(3), m_range.group(4) or "")

    raw_text = " ".join(clean_lines)[:600].strip() if clean_lines else None
    if not raw_text and min_amt is None and max_amt is None and not no_upper and not special_limits and not margin_req and not income_multiplier:
        return LoanAmountRange()

    return LoanAmountRange(
        min_amount_inr=min_amt,
        max_amount_inr=max_amt,
        no_upper_limit=no_upper if no_upper else None,
        income_based_multiplier=income_multiplier,
        margin_requirement=margin_req,
        special_purpose_limits=special_limits,
        raw_text=raw_text,
    )


def parse_repayment_tenure(lines: List[str], faq_and_feature_lines: Optional[List[str]] = None) -> RepaymentTenure:
    joined = " ".join(lines)
    extra_joined = " ".join(faq_and_feature_lines or lines)
    if not joined and not extra_joined:
        return RepaymentTenure()

    months_found: List[int] = []
    for rm in re.finditer(r"(\d+(?:\.\d+)?)\s*(?:to|-|–)\s*(\d+(?:\.\d+)?)\s*(years?|yrs?|months?)", joined, re.I):
        lo, hi = float(rm.group(1)), float(rm.group(2))
        unit = rm.group(3).lower()
        after = joined[rm.end():rm.end() + 8].lower().strip()
        if after.startswith(("of age", "old")):
            continue
        mult = 12 if unit.startswith("y") else 1
        months_found.extend([int(round(lo * mult)), int(round(hi * mult))])

    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(years?|yrs?|months?)", joined, re.I):
        num = float(m.group(1))
        unit = m.group(2).lower()
        after = joined[m.end():m.end() + 8].lower().strip()
        if after.startswith(("of age", "old")):
            continue
        months_found.append(int(round(num * 12)) if unit.startswith("y") else int(round(num)))

    months_found = [m for m in months_found if 3 <= m <= 420]
    min_m = min(months_found) if len(set(months_found)) > 1 else None
    max_m = max(months_found) if months_found else None
    raw = " | ".join(lines)[:400].strip() or None

    moratorium = None
    m_mor = re.search(
        r"(?:moratorium(?:\s+period)?|repayment\s+holiday|gestation\s+period)\s*[:\|–-]?\s*(?:up\s*to\s+|of\s+)?((?:\d+|course\s+period)[^.|]{1,90})",
        extra_joined,
        re.I,
    )
    if m_mor:
        moratorium = m_mor.group(0).strip()
    else:
        m_mor2 = re.search(r"(?:moratorium\s+period|repayment\s+holiday|gestation\s+period)[^.|\)]{2,120}", extra_joined, re.I)
        if m_mor2:
            cand = m_mor2.group(0).strip()
            if not re.match(r"^moratorium\s+period\s*\)\s*moratorium\s+period$", cand, re.I):
                moratorium = cand

    freq = None
    for fpat, flab in (
        (r"equated\s+monthly|\bEMI\b|monthly\s+install?ments?", "Monthly (EMI)"),
        (r"quarterly", "Quarterly"),
        (r"half[- ]yearly", "Half-Yearly"),
        (r"yearly\s+install?ments?", "Yearly"),
        (r"revolving\s+(?:cash\s+credit|limit)|overdraft", "Revolving / On-Demand"),
    ):
        if re.search(fpat, extra_joined, re.I):
            freq = flab
            break

    prepayment = None
    m_pre = re.search(r"[^.|]*pre[- ]?payment[^.|]*(?:\.|(?=\|)|$)", extra_joined, re.I)
    if m_pre:
        prepayment = m_pre.group(0).strip()[:240]

    foreclosure = None
    m_fc = re.search(r"[^.|]*foreclosure[^.|]*(?:\.|(?=\|)|$)", extra_joined, re.I)
    if m_fc:
        foreclosure = m_fc.group(0).strip()[:240]

    if min_m is None and max_m is None and not raw and not moratorium and not prepayment:
        return RepaymentTenure()
    return RepaymentTenure(
        min_months=min_m,
        max_months=max_m,
        moratorium_period=moratorium,
        repayment_frequency=freq,
        prepayment_rules=prepayment,
        foreclosure_charges=foreclosure,
        raw_text=raw,
    )


def parse_interest_from_lines(lines: List[str]) -> InterestRateInfo:
    if not lines:
        return InterestRateInfo()
    rate_only_lines = [
        ln
        for ln in lines
        if not (
            re.search(r"processing\s+(?:fee|charge)", ln, re.I)
            and not re.search(r"\binterest\b|\broi\b|\brllr\b|\bmclr\b|\bp\.a\.?\b", ln, re.I)
        )
    ]
    if not rate_only_lines:
        return InterestRateInfo()
    joined = " ".join(rate_only_lines)
    pcts = [
        float(p)
        for p in re.findall(r"(\d{1,2}\.\d{1,2})\s*%", joined)
        if 3.0 <= float(p) <= 36.0
    ]
    benchmark = None
    for b in ("RLLR", "MCLR", "STRLLR", "Fixed Rate"):
        if b.lower() in joined.lower():
            benchmark = b
            break
    is_fixed_roi = bool(re.search(r"\bfixed\s+(?:rate|interest|roi)\b", joined, re.I)) and "floating" not in joined.lower()
    rate_type = "Fixed" if is_fixed_roi else ("Floating" if benchmark in {"RLLR", "MCLR", "STRLLR"} else None)
    raw = " | ".join(rate_only_lines)[:500].strip()
    if not raw and not pcts:
        return InterestRateInfo()
    return InterestRateInfo(
        min_rate_pct=min(pcts) if pcts else None,
        max_rate_pct=max(pcts) if pcts else None,
        rate_type=rate_type,
        benchmark=benchmark,
        raw_text=raw or None,
    )


def _extract_concise_fee_lines(lines: List[str]) -> List[str]:
    fee_pat = re.compile(
        r"processing\s+(?:fee|charge)|service\s+charge|guarantee\s+fee|annual\s+fee|joining\s+fee|enrol?ment\s+fee|documentation\s+charge|administrative\s+charge|nil\s+processing|waiver\s+of\s+processing|valuation\s+charge|legal\s+fee",
        re.I,
    )
    out: List[str] = []
    for ln in lines:
        if len(ln) <= 220 and fee_pat.search(ln):
            out.append(ln)
            continue
        parts = re.split(r"\s*\|\s*|(?<=[.!?])\s+", ln)
        for p in parts:
            p = p.strip()
            if p and fee_pat.search(p) and p not in out:
                out.append(p)
    return out


def extract_gst_details(*texts: Optional[str]) -> Tuple[Optional[bool], Optional[str]]:
    """Extract whether GST applicability is explicitly published across charge/fee texts."""
    combined = " | ".join(t for t in texts if t)
    if not combined:
        return None, None
    m_gst = re.search(
        r"([^|.;]*(?:\+\s*GST|\bapplicable\s+GST\b|\bexcluding\s+GST\b|\bplus\s+GST\b|\bGST\s+as\s+applicable\b|\bGST\b)[^|.;]*)",
        combined,
        re.I,
    )
    if not m_gst:
        return None, None
    return True, " ".join(m_gst.group(1).split())[:180]


def _parse_charges_info(fee_lines: List[str], all_lines: List[str]) -> ChargesInfo:
    proc = _extract_concise_fee_lines(fee_lines or all_lines)

    def _find_charge(pat: str) -> Optional[str]:
        for ln in fee_lines + all_lines:
            if re.search(pat, ln, re.I):
                return ln.strip()[:260]
        return None

    proc_str = " | ".join(proc)[:450].strip() if proc else None
    doc_ch = _find_charge(r"documentation\s+charge|stamp\s+duty")
    admin_ch = _find_charge(r"administrative\s+charge|inspection\s+charge|valuation\s+charge|legal\s+charge")
    penal_ch = _find_charge(r"penal\s+(?:charge|interest)|overdue\s+interest|late\s+payment")
    other_ch = _find_charge(r"safe[- ]keeping|appraiser\s+charge|guarantee\s+fee")
    raw_all = " | ".join(fee_lines)[:450].strip() if fee_lines else proc_str
    gst_app, gst_note = extract_gst_details(proc_str, doc_ch, admin_ch, penal_ch, other_ch, raw_all)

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


def _categorize_documents(doc_lines: List[str]) -> DocumentsBreakdown:
    bd = DocumentsBreakdown()
    for ln in doc_lines:
        low = ln.lower()
        placed = False
        if any(k in low for k in ("aadhaar", "pan ", "pan/", "passport", "voter", "driving licen", "kyc", "identity")):
            bd.identity_proof.append(ln)
            placed = True
        if any(k in low for k in ("address", "utility bill", "ration card", "aadhaar", "residence")):
            bd.address_proof.append(ln)
            placed = True
        if any(k in low for k in ("salary slip", "form 16", "itr", "income tax", "balance sheet", "profit & loss", "income proof")):
            bd.income_proof.append(ln)
            placed = True
        if any(k in low for k in ("bank statement", "passbook", "account statement")):
            bd.bank_statements.append(ln)
            placed = True
        if any(k in low for k in ("title deed", "sale deed", "property", "valuation", "encumbrance", "land record", "rtc", "patta", "khata", "gold", "proforma invoice", "rc book", "collateral")):
            bd.property_or_collateral_docs.append(ln)
            placed = True
        if not placed:
            bd.other_documents.append(ln)
    return bd


def _extract_collateral_info(all_lines: List[str]) -> CollateralInfo:
    joined = " | ".join(all_lines)
    sec_lines = [ln for ln in all_lines if re.search(r"\bsecurity\b|\bcollateral\b|\bhypothecation\b|\bmortgage\b|\bpledge\b|\bguarantor\b", ln, re.I)]
    if not sec_lines:
        return CollateralInfo()

    no_col = bool(
        re.search(
            r"\bno\s+collateral\b|\bcollateral[- ]free\b|\bcollateral\s*(?:\||:)\s*nil\b|\bsecurity\s*(?:\||:)\s*nil\b|\bthird\s+party\s+guarantee\s+waived",
            joined,
            re.I,
        )
    )
    req_col = bool(re.search(r"equitable\s+mortgage|mortgage\s+of\s+(?:land|property)|pledge\s+of\s+gold|hypothecation", joined, re.I))
    is_req: Optional[bool]
    if no_col and not req_col:
        is_req = False
    elif req_col:
        is_req = True
    else:
        is_req = None

    col_free_limit: Optional[float] = None
    m_cf = re.search(
        r"(?:no\s+collateral|collateral[- ]free)[^.]{0,60}?(?:up\s*to|upto)\s*(?:Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(?:/-\s*)?(Lakhs?|Lacs?|Crores?|Cr)?",
        joined,
        re.I,
    )
    if m_cf:
        col_free_limit = _parse_indian_currency_to_inr(m_cf.group(1), m_cf.group(2) or "")

    stmt_lines = [ln for ln in sec_lines if not ln.strip().endswith("?")]
    prim = next((ln[:260] for ln in stmt_lines if "primary" in ln.lower() or "hypothecation" in ln.lower() or "pledge" in ln.lower()), None)
    coll = next((ln[:260] for ln in stmt_lines if ("collateral" in ln.lower() or "mortgage" in ln.lower()) and not (is_req is False and "no collateral" in ln.lower())), None)
    guar = next((ln[:220] for ln in stmt_lines if "guarantor" in ln.lower() or "co-obligant" in ln.lower() or "third party" in ln.lower()), None)

    return CollateralInfo(
        is_collateral_required=is_req,
        collateral_free_limit_inr=col_free_limit,
        primary_security=prim,
        collateral_security=coll,
        guarantor_requirement=guar,
        raw_text=" | ".join(sec_lines[:3])[:450],
    )


def _extract_employment_and_customer_details(elig_lines: List[str], purpose_lines: List[str], feature_lines: List[str], categories: List[str]) -> Tuple[Optional[List[str]], Optional[List[str]], Optional[str], Optional[str]]:
    text = " ".join(elig_lines + purpose_lines + feature_lines)
    low = text.lower()

    emp_map = [
        ("Salaried", ("salaried", "employees", "government", "psu")),
        ("Self-Employed", ("self-employed", "self employed", "professionals", "doctors", "architect")),
        ("Business Owner / MSME", ("msme", "enterprise", "proprietorship", "partnership", "business", "trader", "manufacturer")),
        ("Farmer / Agriculturist", ("farmer", "agriculturist", "tenant farmer", "share cropper", "cultivator")),
        ("Student", ("student", "pursuing", "admission")),
        ("Pensioner", ("pensioner", "retired")),
        ("SHG / JLG Member", ("shg", "self help group", "jlg", "joint liability group")),
        ("NRI", ("nri", "non-resident indian")),
    ]
    emp_types = [label for label, kws in emp_map if any(k in low for k in kws)]
    if not emp_types:
        if "agriculture" in categories:
            emp_types = ["Farmer / Agriculturist"]
        elif "education" in categories:
            emp_types = ["Student"]
        elif "business" in categories:
            emp_types = ["Business Owner / MSME", "Self-Employed"]

    target_customers = elig_lines[:4] if elig_lines else None

    cibil = None
    m_cib = re.search(r"[^.|]*(?:cibil|credit\s+score|\bcic\b)[^.|]*", text, re.I)
    if m_cib:
        cibil = m_cib.group(0).strip()[:220]

    exp = None
    m_exp = re.search(r"[^.|]*(?:\d+\s+years?\s+(?:of\s+)?(?:confirmed\s+)?(?:service|experience|business|standing|existence|vintage)|minimum\s+service)[^.|]*", text, re.I)
    if m_exp:
        exp = m_exp.group(0).strip()[:220]

    return (emp_types or None), target_customers, cibil, exp


def _extract_special_features(
    benefit_lines: List[str],
    feature_lines: List[str],
    elig_lines: List[str],
    rate_lines: List[str],
    term_lines: List[str],
    faq_lines: List[str],
) -> SpecialFeaturesInfo:
    sf = SpecialFeaturesInfo()
    pool = benefit_lines + feature_lines + elig_lines + rate_lines + term_lines + faq_lines
    for ln in pool:
        low = ln.lower()
        if any(k in low for k in ("women", "mahila", "stree shakti", "girl student", "female")) and ln not in sf.women_concessions:
            sf.women_concessions.append(ln[:260])
        if any(k in low for k in ("student", "girl student", "meritorious")) and ln not in sf.student_concessions:
            sf.student_concessions.append(ln[:260])
        if any(k in low for k in ("divyang", "disab", "differently abled", "handicapped", "weaker section")) and ln not in sf.disability_benefits:
            sf.disability_benefits.append(ln[:260])
        if any(k in low for k in ("subsidy", "subvention", "pmay", "csis", "vidyalaxmi", "pmegp", "cgtmse", "cgfmu", "nrlm")) and ln not in sf.government_subsidies:
            sf.government_subsidies.append(ln[:260])
        if re.search(r"\btax\s+benefit|section\s+80[ce]|section\s+24\b", low) and ln not in sf.tax_benefits:
            sf.tax_benefits.append(ln[:260])
        if any(k in low for k in ("insurance", "life cover", "credit shield")):
            if "charge" in low or "premium" in low:
                if not sf.insurance_charges:
                    sf.insurance_charges = ln[:260]
            elif not sf.insurance_requirements:
                sf.insurance_requirements = ln[:260]

    sf.terms_and_conditions = term_lines[:6]
    sf.special_conditions = benefit_lines[:6]
    return sf


def _apply_category_specific_extraction(
    categories: List[str],
    loan_name: str,
    sections: Dict[str, List[str]],
    elig_lines: List[str],
    quantum_lines: List[str],
    repay_lines: List[str],
    fee_lines: List[str],
    benefit_lines: List[str],
) -> None:
    cat_set = set(categories)

    if "credit_line" in cat_set or "credit card" in loan_name.lower():
        if not fee_lines:
            fee_lines.extend(_extract_concise_fee_lines(benefit_lines + sections.get("features", [])))
        for ln in sections.get("features", []):
            if re.search(r"interest[- ]free|lounge|reward|insurance|cashback", ln, re.I) and ln not in benefit_lines:
                benefit_lines.append(ln)

    if "agriculture" in cat_set:
        non_margin = [q for q in quantum_lines if "margin" not in q.lower() or "quantum" in q.lower()]
        if non_margin and len(non_margin) < len(quantum_lines):
            quantum_lines[:] = non_margin
        for ln in sections.get("features", []):
            if re.search(r"subvention|collateral[- ]free|no\s+collateral|subsidy", ln, re.I) and ln not in benefit_lines:
                benefit_lines.append(ln)

    if "business" in cat_set:
        for ln in sections.get("features", []):
            if re.search(r"cgtmse|udyam|mudra|subsidy|collateral[- ]free|guarantee", ln, re.I) and ln not in benefit_lines:
                benefit_lines.append(ln)

    if "education" in cat_set:
        for ln in sections.get("features", []) + sections.get("interest_rates", []):
            if re.search(r"moratorium|concession|subsidy|girl\s+student|80e", ln, re.I) and ln not in benefit_lines:
                benefit_lines.append(ln)

    if "women" in cat_set or "disability" in cat_set:
        for ln in elig_lines + sections.get("features", []):
            if re.search(r"women|mahila|shg|divyang|disab|sc/st|weaker\s+section|concession", ln, re.I) and ln not in benefit_lines:
                benefit_lines.append(ln)


def _canonical_product_id(canonical_url: str, loan_name: str) -> str:
    slug = urlparse(canonical_url).path.strip("/").replace("/", "-") or "scheme"
    digest = hashlib.sha1(f"{canonical_url}::{loan_name.lower()}".encode("utf-8")).hexdigest()[:8]
    return f"canara-{slug}-{digest}"


def parse_canara_product_html(
    html: str,
    url: str,
    categories: List[str],
    verified_at: str,
    is_js_rendered: bool = False,
    fallback_title: Optional[str] = None,
) -> LoanProductRecord:
    """Extract a complete structured LoanProductRecord from a Canara Bank HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    container = _extract_scoped_container(soup)
    loan_name = _extract_title(soup, container, fallback_title)
    sections, valid_apply_links, invalid_apply_links, pdf_links = _extract_sections(container)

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

    all_product_lines = purpose_lines + feature_lines + benefit_lines + elig_lines + quantum_lines + repay_lines + rate_lines + fee_lines + faq_lines + term_lines

    if not repay_lines:
        repay_lines = [
            ln
            for ln in (feature_lines + purpose_lines + faq_lines)
            if re.search(r"\brepayment\b|\btenure\b|\bperiod\b|\binstalments?\b|\bmoratorium\b|\bpre[- ]?payment\b", ln, re.I)
        ]

    if not fee_lines:
        fee_lines = _extract_concise_fee_lines(feature_lines + rate_lines + benefit_lines + faq_lines)

    if not quantum_lines:
        quantum_lines = [
            ln
            for ln in (feature_lines + purpose_lines + faq_lines)
            if re.search(r"\bquantum\b|\bmaximum\b|\bminimum\b|\blimit\b|\bno\s+upper\s+limit\b|\bRs\.|\b₹", ln, re.I)
            and not re.match(r"^\s*(?:documentation|inspection|processing|service|valuation|legal)\s+(?:charges?|fees?)\b", ln, re.I)
        ]

    _apply_category_specific_extraction(
        categories=categories,
        loan_name=loan_name,
        sections=sections,
        elig_lines=elig_lines,
        quantum_lines=quantum_lines,
        repay_lines=repay_lines,
        fee_lines=fee_lines,
        benefit_lines=benefit_lines,
    )

    description: Optional[str] = None
    if purpose_lines:
        description = " ".join(purpose_lines[:3])[:700].strip()
    elif feature_lines:
        description = " ".join(feature_lines[:3])[:700].strip()

    loan_purpose = " ".join(purpose_lines[:2])[:450].strip() if purpose_lines else description

    all_elig_text = " ".join(elig_lines + feature_lines + quantum_lines + faq_lines)
    all_age_text = "\n".join(elig_lines + repay_lines + feature_lines + purpose_lines + term_lines + faq_lines)
    age_limits = parse_age_limits(all_age_text, source_url=url)
    income_limits = parse_income_limits(all_elig_text)
    loan_amount = parse_loan_amount(quantum_lines, all_lines=all_product_lines)
    repayment_tenure = parse_repayment_tenure(repay_lines, faq_and_feature_lines=repay_lines + feature_lines + faq_lines + benefit_lines)
    interest_rate = parse_interest_from_lines(rate_lines + [ln for ln in faq_lines if "%" in ln or "interest" in ln.lower()])
    charges_info = _parse_charges_info(fee_lines, all_product_lines)
    collateral_info = _extract_collateral_info(all_product_lines)
    docs_breakdown = _categorize_documents(doc_lines)
    emp_types, target_cust, cibil_req, exp_req = _extract_employment_and_customer_details(
        elig_lines, purpose_lines, feature_lines, categories
    )
    special_features = _extract_special_features(
        benefit_lines, feature_lines, elig_lines, rate_lines, term_lines, faq_lines
    )

    clean_apply_links: List[str] = []
    for lnk in valid_apply_links:
        ok, reason = validate_application_url(lnk)
        if ok:
            if lnk not in clean_apply_links:
                clean_apply_links.append(lnk)
        elif reason:
            invalid_apply_links.append({"url": lnk, "reason": reason})

    dedup_invalid_links: List[Dict[str, str]] = []
    seen_inv_urls: set = set()
    for inv in invalid_apply_links:
        u = inv.get("url", "")
        if u and u not in seen_inv_urls:
            seen_inv_urls.add(u)
            dedup_invalid_links.append(inv)

    app_info = ApplicationDetails(
        official_application_url=clean_apply_links[0] if clean_apply_links else None,
        alternate_application_urls=clean_apply_links[1:] if len(clean_apply_links) > 1 else [],
        invalid_application_links=dedup_invalid_links,
        application_procedure=apply_lines[:5],
    )

    field_sources: Dict[str, str] = {"basic_info": url}
    if description:
        field_sources["description"] = url
    if elig_lines:
        field_sources["eligibility_criteria"] = url
    if age_limits.raw_text:
        field_sources["age_limits"] = url
    if income_limits.raw_text:
        field_sources["income_limits"] = url
    if loan_amount.raw_text or loan_amount.max_amount_inr or loan_amount.no_upper_limit:
        field_sources["loan_amount"] = url
    if interest_rate.min_rate_pct is not None or interest_rate.raw_text:
        field_sources["interest_rate"] = url
    if repayment_tenure.max_months is not None or repayment_tenure.raw_text:
        field_sources["repayment_tenure"] = url
    if charges_info.processing_fees:
        field_sources["processing_fees"] = url
    if doc_lines:
        field_sources["required_documents"] = url
    if clean_apply_links:
        field_sources["application_links"] = url

    record = LoanProductRecord(
        product_id=_canonical_product_id(url, loan_name),
        loan_name=loan_name,
        primary_category=categories[0],
        category_tags=list(dict.fromkeys(categories)),
        description=description or None,
        loan_purpose=loan_purpose or None,
        target_customers=target_cust,
        eligibility_criteria=elig_lines if elig_lines else None,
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
        special_benefits=benefit_lines if benefit_lines else None,
        special_features=special_features,
        collateral_requirements=collateral_info,
        required_documents=doc_lines if doc_lines else None,
        documents_breakdown=docs_breakdown,
        application_links=clean_apply_links,
        application_info=app_info,
        source_urls=[url],
        source_pdfs=pdf_links,
        field_sources=field_sources,
        extraction_method="playwright_bs4" if is_js_rendered else "requests_bs4",
        is_js_rendered=is_js_rendered,
        verified_at=verified_at,
    )
    record.compute_missing_fields()
    return record
