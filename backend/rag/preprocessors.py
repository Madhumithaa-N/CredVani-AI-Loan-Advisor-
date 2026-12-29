"""Cleaners and preprocessors for JSON, HTML, PDF, and Markdown loan documents."""

from __future__ import annotations

import html
import ipaddress
import logging
import re
import socket
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .banks import ALL_OFFICIAL_HOSTS, LOAN_CATEGORIES, BankSpec
from .models import RagDocument

logger = logging.getLogger("credvani.rag.preprocessors")

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MULTI_SPACE_RE = re.compile(r"[ \t\f\v]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_HTML_TAG_HINT_RE = re.compile(r"<(?:p|div|span|br|ul|ol|li|table|tr|td|th|h[1-6]|a|strong|em|b|i)\b", re.IGNORECASE)
_NOISE_LINE_RE = re.compile(
    r"^(?:click here.*|skip to (?:main )?content|home\s*>\s*.*|read more|apply now|know more|back to top|copyright\s*©.*)$",
    re.IGNORECASE,
)


def sanitize_url(raw_url: Any) -> Optional[str]:
    """Allow only well-formed http/https URLs; reject javascript:, data:, or malformed strings."""
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return cleaned


def is_safe_remote_url(
    url: str,
    allowed_hosts: Sequence[str] = ALL_OFFICIAL_HOSTS,
) -> Tuple[bool, str]:
    """Validate remote URL against scheme, official bank host allowlist, and non-private IPs."""
    sanitized = sanitize_url(url)
    if not sanitized:
        return False, "Only http/https URLs with a valid hostname are permitted."
    parsed = urllib.parse.urlparse(sanitized)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False, "Missing hostname."
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"}:
        return False, "Loopback hosts are blocked."

    normalized_allowlist = {h.lower().rstrip(".") for h in allowed_hosts}
    if host not in normalized_allowlist and not any(host.endswith(f".{h}") for h in normalized_allowlist):
        return False, f"Host '{host}' is not in the official bank host allowlist."

    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        return False, f"DNS resolution failed for '{host}': {exc}"

    if not addr_infos:
        return False, f"No IP addresses resolved for '{host}'."

    for info in addr_infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            return False, f"Invalid resolved IP address: {ip_str}"
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            return False, f"Resolved IP '{ip_str}' is in a restricted range."

    return True, "ok"


def ensure_path_within(candidate: Path, base_dir: Path) -> Path:
    """Resolve candidate path and enforce strict containment inside base_dir."""
    resolved_base = base_dir.resolve()
    resolved_candidate = candidate.resolve()
    try:
        resolved_candidate.relative_to(resolved_base)
    except ValueError as exc:
        raise ValueError(f"Path '{candidate}' escapes allowed directory '{base_dir}'.") from exc
    return resolved_candidate


class _CleanHtmlParser(HTMLParser):
    """Stdlib HTML-to-text fallback when BeautifulSoup is unavailable."""

    _SKIP_TAGS = {"script", "style", "noscript", "nav", "footer", "header", "aside", "svg"}
    _BLOCK_TAGS = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._parts.append("\n")
        elif self._skip_depth == 0 and t in {"td", "th"}:
            self._parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._parts.append(data)

    def get_text(self) -> str:
        return "".join(self._parts)


def clean_html_to_text(raw_html: str) -> str:
    """Strip scripts, styles, navigation boilerplate, and tags from HTML content."""
    if not raw_html or not raw_html.strip():
        return ""

    # Use BeautifulSoup when available (already in backend/requirements.txt)
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(raw_html, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "svg"]):
            tag.decompose()
        for td in soup.find_all(["td", "th"]):
            td.append(" | ")
        text = soup.get_text(separator="\n")
    except ImportError:
        parser = _CleanHtmlParser()
        parser.feed(raw_html)
        parser.close()
        text = parser.get_text()

    return clean_text(text)


def clean_text(text: Any) -> str:
    """Normalize whitespace, strip control/zero-width chars, and remove boilerplate noise."""
    if text is None:
        return ""
    s = str(text)
    if _HTML_TAG_HINT_RE.search(s):
        s = clean_html_to_text_no_recurse(s)
    s = html.unescape(s)
    s = _ZERO_WIDTH_RE.sub("", s)
    s = _CONTROL_RE.sub(" ", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\u00a0", " ").replace("\u2013", "-").replace("\u2014", "-")
    s = s.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')

    cleaned_lines: List[str] = []
    seen_lines = set()
    for line in s.split("\n"):
        line = _MULTI_SPACE_RE.sub(" ", line).strip(" \t|")
        if not line:
            continue
        if _NOISE_LINE_RE.match(line):
            continue
        # Deduplicate repeated pipe-delimited segments (e.g. repeated fee fragments)
        if " | " in line:
            segments: List[str] = []
            seen_seg = set()
            for seg in line.split("|"):
                norm_seg = seg.strip()
                key = norm_seg.lower()
                if norm_seg and key not in seen_seg:
                    seen_seg.add(key)
                    segments.append(norm_seg)
            line = " | ".join(segments)
        norm_line = re.sub(r"\s+", " ", line).lower()
        if len(norm_line) > 25 and norm_line in seen_lines:
            continue
        seen_lines.add(norm_line)
        cleaned_lines.append(line)

    out = "\n".join(cleaned_lines)
    out = _MULTI_NEWLINE_RE.sub("\n\n", out)
    return out.strip()


def clean_html_to_text_no_recurse(raw_html: str) -> str:
    parser = _CleanHtmlParser()
    parser.feed(raw_html)
    parser.close()
    return parser.get_text()


def dedupe_string_list(values: Any, max_items: int = 30) -> List[str]:
    """Clean and deduplicate list of strings while preserving order."""
    if not isinstance(values, list):
        return []
    out: List[str] = []
    seen = set()
    for val in values:
        cleaned = clean_text(val)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(cleaned)
        if len(out) >= max_items:
            break
    return out


def format_inr(value: Any) -> Optional[str]:
    if not isinstance(value, (int, float)) or value < 0:
        return None
    if value >= 10_000_000:
        return f"₹{value:,.0f} (₹{value / 10_000_000:.2f} crore)"
    if value >= 100_000:
        return f"₹{value:,.0f} (₹{value / 100_000:.2f} lakh)"
    return f"₹{value:,.0f}"


def extract_pdf_text_from_bytes(pdf_bytes: bytes) -> str:
    """Extract cleaned text from PDF bytes using pypdf (or pdfplumber fallback)."""
    if not pdf_bytes:
        return ""
    try:
        from pypdf import PdfReader

        reader = PdfReader(BytesIO(pdf_bytes))
        pages: List[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            cleaned = clean_text(page_text)
            if cleaned:
                pages.append(f"[Page {idx}]\n{cleaned}")
        return "\n\n".join(pages)
    except ImportError:
        logger.warning("pypdf is not installed; skipping PDF text extraction. Install backend/requirements.txt.")
        return ""
    except Exception as exc:
        logger.warning("Failed to extract text from PDF (%s bytes): %s", len(pdf_bytes), exc)
        return ""


def load_local_pdf_document(
    pdf_path: Path,
    base_dir: Path,
    bank_spec: BankSpec,
    primary_category: Optional[str] = None,
) -> Optional[RagDocument]:
    """Read, validate containment, extract, and clean a local PDF file."""
    safe_path = ensure_path_within(pdf_path, base_dir)
    if not safe_path.is_file() or safe_path.suffix.lower() != ".pdf":
        return None
    raw_bytes = safe_path.read_bytes()
    text = extract_pdf_text_from_bytes(raw_bytes)
    if not text:
        return None
    doc_id = f"{bank_spec.bank_code}:pdf:{safe_path.stem}"
    header = f"Bank: {bank_spec.bank_name}\nSource Document (PDF): {safe_path.name}"
    return RagDocument(
        doc_id=doc_id,
        content=f"{header}\n\n{text}",
        bank_code=bank_spec.bank_code,
        bank_name=bank_spec.bank_name,
        loan_name=safe_path.stem.replace("_", " ").replace("-", " ").title(),
        primary_category=primary_category,
        category_tags=[primary_category] if primary_category else [],
        source_type="pdf",
        section="pdf_document",
        source_url=None,
        metadata_extra={"filename": safe_path.name},
    )


def fetch_and_extract_remote_pdf(
    pdf_url: str,
    bank_spec: BankSpec,
    timeout_seconds: float = 15.0,
    max_bytes: int = 8 * 1024 * 1024,
    primary_category: Optional[str] = None,
    loan_name: Optional[str] = None,
    product_id: Optional[str] = None,
) -> Optional[RagDocument]:
    """Safely fetch an allowlisted official bank PDF and extract cleaned text."""
    safe, reason = is_safe_remote_url(pdf_url, allowed_hosts=bank_spec.official_hosts)
    if not safe:
        logger.warning("Blocked remote PDF URL '%s': %s", pdf_url, reason)
        return None

    req = urllib.request.Request(
        pdf_url,
        headers={"User-Agent": "CredVaniAI-RAG-Indexer/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "pdf" not in content_type and not pdf_url.lower().split("?")[0].endswith(".pdf"):
                logger.warning("Skipping non-PDF response (%s) for %s", content_type, pdf_url)
                return None
            data = resp.read(max_bytes + 1)
            if len(data) > max_bytes:
                logger.warning("Skipping oversized PDF (>%s bytes) for %s", max_bytes, pdf_url)
                return None
    except Exception as exc:
        logger.warning("Remote PDF fetch failed for %s: %s", pdf_url, exc)
        return None

    text = extract_pdf_text_from_bytes(data)
    if not text:
        return None
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", urllib.parse.urlparse(pdf_url).path).strip("-")[:64] or "doc"
    header_parts = [f"Bank: {bank_spec.bank_name}", f"Source PDF URL: {pdf_url}"]
    if loan_name:
        header_parts.append(f"Loan Product: {loan_name}")
    return RagDocument(
        doc_id=f"{bank_spec.bank_code}:pdf:{slug}",
        content="\n".join(header_parts) + "\n\n" + text,
        bank_code=bank_spec.bank_code,
        bank_name=bank_spec.bank_name,
        product_id=product_id,
        loan_name=loan_name,
        primary_category=primary_category,
        category_tags=[primary_category] if primary_category else [],
        source_type="pdf",
        section="official_pdf",
        source_url=pdf_url,
        source_pdfs=[pdf_url],
    )


def load_local_html_document(
    html_path: Path,
    base_dir: Path,
    bank_spec: BankSpec,
    primary_category: Optional[str] = None,
    source_url: Optional[str] = None,
) -> Optional[RagDocument]:
    """Read, validate containment, strip boilerplate, and clean a local HTML document."""
    safe_path = ensure_path_within(html_path, base_dir)
    if not safe_path.is_file() or safe_path.suffix.lower() not in {".html", ".htm"}:
        return None
    raw_html = safe_path.read_text(encoding="utf-8", errors="ignore")
    cleaned = clean_html_to_text(raw_html)
    if not cleaned:
        return None
    header = f"Bank: {bank_spec.bank_name}\nSource Document (HTML): {safe_path.name}"
    return RagDocument(
        doc_id=f"{bank_spec.bank_code}:html:{safe_path.stem}",
        content=f"{header}\n\n{cleaned}",
        bank_code=bank_spec.bank_code,
        bank_name=bank_spec.bank_name,
        loan_name=safe_path.stem.replace("_", " ").replace("-", " ").title(),
        primary_category=primary_category,
        category_tags=[primary_category] if primary_category else [],
        source_type="html",
        section="html_document",
        source_url=sanitize_url(source_url),
        metadata_extra={"filename": safe_path.name},
    )


def clean_markdown_report(raw_md: str, bank_spec: BankSpec, filename: str) -> Optional[RagDocument]:
    """Clean bank scrape markdown summary reports into retrievable coverage documents."""
    cleaned = clean_text(raw_md)
    if not cleaned:
        return None
    header = f"Bank: {bank_spec.bank_name}\nDocument Type: Verified Coverage & Data Audit Report ({filename})"
    return RagDocument(
        doc_id=f"{bank_spec.bank_code}:markdown:{Path(filename).stem}",
        content=f"{header}\n\n{cleaned}",
        bank_code=bank_spec.bank_code,
        bank_name=bank_spec.bank_name,
        loan_name=f"{bank_spec.bank_name} Coverage Report",
        source_type="markdown",
        section="coverage_report",
        metadata_extra={"filename": filename},
    )


def product_json_to_rag_document(product: Dict[str, Any], bank_spec: BankSpec, dataset_meta: Dict[str, Any]) -> Optional[RagDocument]:
    """Convert one scraped bank JSON product object into a clean, richly-annotated RagDocument.

    Never fabricates missing fields; explicitly records undisclosed/missing fields so the LLM
    cannot hallucinate unsupported rates, limits, or eligibility rules.
    """
    if not isinstance(product, dict):
        return None

    loan_name = clean_text(product.get("loan_name"))
    if not loan_name:
        return None

    product_id = clean_text(product.get("product_id")) or f"{bank_spec.bank_code}-{re.sub(r'[^a-z0-9]+', '-', loan_name.lower()).strip('-')[:48]}"
    bank_name = clean_text(product.get("bank_name") or dataset_meta.get("bank") or bank_spec.bank_name)

    primary_category_raw = clean_text(product.get("primary_category")).lower()
    primary_category = primary_category_raw if primary_category_raw in LOAN_CATEGORIES else None
    category_tags = [
        str(tag).strip().lower()
        for tag in (product.get("category_tags") or [])
        if str(tag).strip().lower() in LOAN_CATEGORIES
    ]
    if primary_category and primary_category not in category_tags:
        category_tags.insert(0, primary_category)

    source_urls = [u for u in (sanitize_url(x) for x in (product.get("source_urls") or [])) if u]
    source_pdfs = [u for u in (sanitize_url(x) for x in (product.get("source_pdfs") or [])) if u]
    primary_url = source_urls[0] if source_urls else (source_pdfs[0] if source_pdfs else None)

    ir = product.get("interest_rate") if isinstance(product.get("interest_rate"), dict) else {}
    min_rate = float(ir["min_rate_pct"]) if isinstance(ir.get("min_rate_pct"), (int, float)) and 0 < ir["min_rate_pct"] <= 60 else None
    max_rate = float(ir["max_rate_pct"]) if isinstance(ir.get("max_rate_pct"), (int, float)) and 0 < ir["max_rate_pct"] <= 60 else None
    rate_type = clean_text(ir.get("rate_type"))
    benchmark = clean_text(ir.get("benchmark"))
    spread = clean_text(ir.get("spread_pct"))
    eff_date = clean_text(product.get("published_effective_date") or ir.get("effective_date"))
    women_conc = ir.get("women_concession_pct")

    amt = product.get("loan_amount") if isinstance(product.get("loan_amount"), dict) else {}
    min_amt = float(amt["min_amount_inr"]) if isinstance(amt.get("min_amount_inr"), (int, float)) and amt["min_amount_inr"] >= 0 else None
    max_amt = float(amt["max_amount_inr"]) if isinstance(amt.get("max_amount_inr"), (int, float)) and amt["max_amount_inr"] > 0 else None
    no_upper = amt.get("no_upper_limit") is True
    margin_req = clean_text(amt.get("margin_requirement"))

    tenure = product.get("repayment_tenure") if isinstance(product.get("repayment_tenure"), dict) else {}
    min_months = int(tenure["min_months"]) if isinstance(tenure.get("min_months"), (int, float)) and tenure["min_months"] > 0 else None
    max_months = int(tenure["max_months"]) if isinstance(tenure.get("max_months"), (int, float)) and tenure["max_months"] > 0 else None
    moratorium = clean_text(tenure.get("moratorium_period"))
    prepayment = clean_text(tenure.get("prepayment_rules"))
    foreclosure = clean_text(tenure.get("foreclosure_charges"))

    charges = product.get("charges") if isinstance(product.get("charges"), dict) else {}
    processing_fee = clean_text(product.get("processing_fees") or charges.get("processing_fees"))
    other_charges = clean_text(charges.get("other_charges"))
    penal_charges = clean_text(charges.get("penal_charges"))

    collateral = product.get("collateral_requirements") if isinstance(product.get("collateral_requirements"), dict) else {}
    is_collateral_req = collateral.get("is_collateral_required")
    collateral_free_limit = collateral.get("collateral_free_limit_inr")
    collateral_text = clean_text(collateral.get("collateral_security") or collateral.get("primary_security") or collateral.get("raw_text"))
    guarantor = clean_text(collateral.get("guarantor_requirement"))

    age = product.get("age_limits") if isinstance(product.get("age_limits"), dict) else {}
    income = product.get("income_limits") if isinstance(product.get("income_limits"), dict) else {}

    description = clean_text(product.get("description"))
    loan_purpose = clean_text(product.get("loan_purpose"))
    credit_score = clean_text(product.get("credit_score_requirement"))
    experience = clean_text(product.get("experience_requirement"))
    target_customers = dedupe_string_list(product.get("target_customers"), 12)
    eligibility = dedupe_string_list(product.get("eligibility_criteria"), 18)
    documents = dedupe_string_list(product.get("required_documents"), 24)
    special_benefits = dedupe_string_list(product.get("special_benefits"), 12)
    missing_fields = [str(f).strip() for f in (product.get("missing_fields") or []) if str(f).strip()]
    lending_partner = clean_text(product.get("lending_partner")) or None
    referral_notice = clean_text(product.get("referral_only_notice")) or None
    service_locations = clean_text(product.get("service_locations")) or None
    data_status = clean_text(product.get("data_completeness_status")) or ("complete" if product.get("strict_db_sync_eligible") else "partial")
    strict_eligible = bool(product.get("strict_db_sync_eligible"))
    verified_at = clean_text(product.get("verified_at") or dataset_meta.get("generated_at")) or None

    lines: List[str] = [
        f"Bank: {bank_name} ({bank_spec.bank_code})",
        f"Loan Product: {loan_name}",
        f"Product ID: {product_id}",
        f"Primary Category: {LOAN_CATEGORIES.get(primary_category, primary_category or 'unspecified')} ({primary_category or 'unspecified'})",
    ]
    if category_tags:
        lines.append(f"Category Tags: {', '.join(category_tags)}")
    if lending_partner:
        lines.append(f"Lending Partner: {lending_partner}")
    if referral_notice:
        lines.append(f"Distribution / Referral Notice: {referral_notice}")
    if service_locations:
        lines.append(f"Service Locations: {service_locations}")

    # Summary
    if description:
        lines.append(f"\nOverview: {description}")
    if loan_purpose:
        lines.append(f"Loan Purpose: {loan_purpose}")
    if target_customers:
        lines.append(f"Target Customers: {'; '.join(target_customers)}")

    # Interest rates (never invent missing rate)
    lines.append("\nInterest Rate & Benchmarks:")
    if min_rate is not None or max_rate is not None:
        if min_rate is not None and max_rate is not None and min_rate != max_rate:
            lines.append(f"- Rate Range: {min_rate:.2f}% to {max_rate:.2f}% p.a.")
        else:
            r = min_rate if min_rate is not None else max_rate
            lines.append(f"- Interest Rate: {r:.2f}% p.a.")
    else:
        lines.append("- Interest Rate: Not disclosed in scraped official data.")
    if rate_type:
        lines.append(f"- Rate Type: {rate_type}")
    if benchmark:
        lines.append(f"- Benchmark: {benchmark}")
    if spread:
        lines.append(f"- Spread: {spread}")
    if isinstance(women_conc, (int, float)) and women_conc > 0:
        lines.append(f"- Women Borrower Concession: {women_conc:.2f}%")
    if eff_date:
        lines.append(f"- Effective Date: {eff_date}")

    slabs = ir.get("rate_slabs")
    if isinstance(slabs, list) and slabs:
        slab_lines = []
        for s in slabs[:8]:
            if isinstance(s, dict):
                desc = clean_text(s.get("tier") or s.get("description") or s.get("raw"))
                smin = s.get("min_rate_pct")
                smax = s.get("max_rate_pct")
                if desc and (smin is not None or smax is not None):
                    slab_lines.append(f"  * {desc}: {smin}% - {smax}%" if smax is not None and smin != smax else f"  * {desc}: {smin or smax}%")
                elif desc:
                    slab_lines.append(f"  * {desc}")
        if slab_lines:
            lines.append("- Published Rate Slabs:\n" + "\n".join(slab_lines))

    # Loan Amount
    lines.append("\nLoan Amount:")
    if min_amt is not None:
        lines.append(f"- Minimum Amount: {format_inr(min_amt)}")
    if max_amt is not None:
        lines.append(f"- Maximum Amount: {format_inr(max_amt)}")
    elif no_upper:
        lines.append("- Maximum Amount: No explicit upper cap published (subject to eligibility).")
    if min_amt is None and max_amt is None and not no_upper:
        lines.append("- Loan Amount Limits: Not disclosed in scraped official data.")
    if margin_req:
        lines.append(f"- Margin Requirement: {margin_req}")

    # Tenure
    lines.append("\nRepayment Tenure & Terms:")
    if min_months is not None or max_months is not None:
        parts = []
        if min_months is not None:
            parts.append(f"min {min_months} months")
        if max_months is not None:
            parts.append(f"max {max_months} months ({max_months / 12:.1f} years)")
        lines.append(f"- Tenure: {', '.join(parts)}")
    else:
        lines.append("- Tenure: Not disclosed in scraped official data.")
    if moratorium:
        lines.append(f"- Moratorium: {moratorium}")
    if prepayment:
        lines.append(f"- Prepayment Rules: {prepayment}")
    if foreclosure:
        lines.append(f"- Foreclosure Charges: {foreclosure}")

    # Fees
    lines.append("\nFees & Charges:")
    lines.append(f"- Processing Fees: {processing_fee or 'Not disclosed in scraped official data.'}")
    if penal_charges:
        lines.append(f"- Penal Charges: {penal_charges}")
    if other_charges:
        lines.append(f"- Other Charges: {other_charges}")

    # Eligibility
    lines.append("\nEligibility Criteria:")
    if credit_score:
        lines.append(f"- Credit Score Requirement: {credit_score}")
    if experience:
        lines.append(f"- Work/Business Experience: {experience}")
    if age.get("min_age_years") is not None or age.get("max_age_years") is not None or age.get("age_at_loan_maturity") is not None:
        age_bits = []
        if age.get("min_age_years") is not None:
            age_bits.append(f"min {age['min_age_years']} yrs")
        if age.get("max_age_years") is not None:
            age_bits.append(f"max {age['max_age_years']} yrs")
        if age.get("age_at_loan_maturity") is not None:
            age_bits.append(f"maturity up to {age['age_at_loan_maturity']} yrs")
        lines.append(f"- Age Limits: {', '.join(age_bits)}")
    if income.get("min_monthly_income_inr") is not None:
        lines.append(f"- Minimum Monthly Income: {format_inr(income['min_monthly_income_inr'])}")
    if income.get("min_annual_income_inr") is not None:
        lines.append(f"- Minimum Annual Income: {format_inr(income['min_annual_income_inr'])}")
    if eligibility:
        for item in eligibility:
            lines.append(f"- {item}")
    elif not credit_score and not experience:
        lines.append("- Detailed eligibility criteria not disclosed in scraped official data.")

    # Collateral
    if is_collateral_req is not None or collateral_free_limit is not None or collateral_text or guarantor:
        lines.append("\nCollateral & Security:")
        if isinstance(is_collateral_req, bool):
            lines.append(f"- Collateral Required: {'Yes' if is_collateral_req else 'No'}")
        if isinstance(collateral_free_limit, (int, float)) and collateral_free_limit > 0:
            lines.append(f"- Collateral-Free Limit: {format_inr(collateral_free_limit)}")
        if collateral_text:
            lines.append(f"- Security Details: {collateral_text}")
        if guarantor:
            lines.append(f"- Guarantor: {guarantor}")

    # Required Documents
    lines.append("\nRequired Documents:")
    if documents:
        for doc in documents:
            lines.append(f"- {doc}")
    else:
        lines.append("- Required documents list not disclosed in scraped official data.")

    if special_benefits:
        lines.append("\nSpecial Benefits & Concessions:")
        for b in special_benefits:
            lines.append(f"- {b}")

    # Data completeness & provenance (essential for Requirement #8)
    lines.append(f"\nData Completeness: {data_status} (strict_db_sync_eligible={strict_eligible})")
    if missing_fields:
        lines.append(f"Missing / Undisclosed Fields: {', '.join(missing_fields)}")
    if primary_url:
        lines.append(f"Official Source URL: {primary_url}")
    if len(source_urls) > 1:
        lines.append(f"Additional Source URLs: {', '.join(source_urls[1:4])}")
    if source_pdfs:
        lines.append(f"Official PDF References: {', '.join(source_pdfs[:4])}")
    if verified_at:
        lines.append(f"Snapshot Verified At: {verified_at}")

    return RagDocument(
        doc_id=f"{bank_spec.bank_code}:json:{product_id}",
        content="\n".join(lines),
        bank_code=bank_spec.bank_code,
        bank_name=bank_name,
        product_id=product_id,
        loan_name=loan_name,
        primary_category=primary_category,
        category_tags=category_tags,
        source_type="json",
        section="product_profile",
        source_url=primary_url,
        source_pdfs=source_pdfs[:6],
        min_rate_pct=min_rate,
        max_rate_pct=max_rate,
        min_amount_inr=min_amt,
        max_amount_inr=max_amt,
        max_months=max_months,
        data_completeness_status=data_status,
        strict_db_sync_eligible=strict_eligible,
        missing_fields=missing_fields,
        lending_partner=lending_partner,
        effective_date=eff_date or None,
        verified_at=verified_at,
    )


def build_coverage_report_document(dataset: Dict[str, Any], bank_spec: BankSpec) -> RagDocument:
    """Create a RagDocument capturing bank-level coverage, missing categories, and scrape status."""
    total_products = int(dataset.get("total_products") or len(dataset.get("products") or []))
    inaccessible = [str(c) for c in (dataset.get("inaccessible_categories") or [])]
    not_listed = [str(c) for c in (dataset.get("not_listed_categories") or [])]
    missing_cats = [str(c) for c in (dataset.get("missing_categories") or [])]
    notes = dataset.get("category_notes") if isinstance(dataset.get("category_notes"), dict) else {}
    val_rep = dataset.get("validation_report") if isinstance(dataset.get("validation_report"), dict) else {}
    base_url = sanitize_url(dataset.get("base_url"))
    generated_at = clean_text(dataset.get("generated_at")) or None

    lines = [
        f"Bank: {bank_spec.bank_name} ({bank_spec.bank_code})",
        f"Document Type: Dataset Coverage & Availability Status",
        f"Total Scraped Loan Products Available: {total_products}",
    ]
    if base_url:
        lines.append(f"Official Bank Portal: {base_url}")
    if bank_spec.notes:
        lines.append(f"Important Note: {bank_spec.notes}")
    if total_products == 0:
        lines.append(
            f"DATA GAP: Zero loan products were extracted for {bank_spec.bank_name} in the latest snapshot. "
            "Do NOT claim specific interest rates, loan limits, fees, or eligibility rules for this bank "
            "unless retrieved from another verified source."
        )
    if inaccessible:
        lines.append(f"Inaccessible Categories (portal blocked/timeout during scrape): {', '.join(inaccessible)}")
    if not_listed:
        lines.append(f"Categories With No Standalone Listed Product Page: {', '.join(not_listed)}")
    if missing_cats:
        lines.append(f"Missing Categories: {', '.join(missing_cats)}")
    for cat, note in notes.items():
        cleaned_note = clean_text(note)
        if cleaned_note:
            lines.append(f"Note ({cat}): {cleaned_note}")
    if val_rep.get("unique_inaccessible_urls_count"):
        lines.append(f"Unique Inaccessible Official URLs: {val_rep['unique_inaccessible_urls_count']}")
    if generated_at:
        lines.append(f"Snapshot Generated At: {generated_at}")

    return RagDocument(
        doc_id=f"{bank_spec.bank_code}:coverage_report:summary",
        content="\n".join(lines),
        bank_code=bank_spec.bank_code,
        bank_name=bank_spec.bank_name,
        loan_name=f"{bank_spec.bank_name} Data Coverage Summary",
        source_type="coverage_report",
        section="coverage_summary",
        source_url=base_url,
        data_completeness_status="empty" if total_products == 0 else "summary",
        strict_db_sync_eligible=False,
        missing_fields=missing_cats,
        verified_at=generated_at,
    )
