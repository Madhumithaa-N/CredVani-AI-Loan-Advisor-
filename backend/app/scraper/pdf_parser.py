"""PDF extraction utilities using pdfplumber (preferred), pypdf fallback, and ToUnicode-aware zlib fallback."""

from __future__ import annotations

import io
import logging
import re
import zlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class ExtractedPdfContent:
    text: str = ""
    tables: List[List[List[str]]] = field(default_factory=list)
    page_count: int = 0
    parser_used: str = "none"
    error: Optional[str] = None


def _clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _extract_with_pdfplumber(pdf_bytes: bytes) -> Optional[ExtractedPdfContent]:
    try:
        import pdfplumber  # type: ignore
    except ImportError:
        return None

    pages_text: List[str] = []
    all_tables: List[List[List[str]]] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                pages_text.append(txt.strip())
            for tbl in page.extract_tables() or []:
                cleaned_rows = [[_clean_cell(c) for c in row] for row in tbl if row and any(_clean_cell(c) for c in row)]
                if cleaned_rows:
                    all_tables.append(cleaned_rows)
        return ExtractedPdfContent(
            text="\n\n".join(pages_text),
            tables=all_tables,
            page_count=len(pdf.pages),
            parser_used="pdfplumber",
        )


def _extract_with_pypdf(pdf_bytes: bytes) -> Optional[ExtractedPdfContent]:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        return None

    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages_text: List[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            pages_text.append(txt.strip())
    return ExtractedPdfContent(
        text="\n\n".join(pages_text),
        tables=[],
        page_count=len(reader.pages),
        parser_used="pypdf",
    )


def _decode_pdf_hex_string(hx: str, cmap: Dict[str, str]) -> str:
    hx_low = hx.lower()
    if cmap:
        out: List[str] = []
        step = 4 if len(hx_low) % 4 == 0 else 2
        for i in range(0, len(hx_low), step):
            chunk = hx_low[i:i + step]
            out.append(cmap.get(chunk, ""))
        decoded = "".join(out)
        if decoded:
            return decoded
    # Direct UTF-16BE / Latin-1 fallback if no CMap mapped it
    if len(hx_low) >= 4 and len(hx_low) % 4 == 0:
        try:
            txt = bytes.fromhex(hx_low).decode("utf-16-be", "ignore")
            if txt and all(32 <= ord(c) < 127 or c in "\n\r\t" for c in txt):
                return txt
        except Exception:
            pass
    return ""


def _extract_pdf_streams(pdf_bytes: bytes) -> List[bytes]:
    """Extract raw byte streams from PDF, honoring /Length first to avoid CR/LF boundary truncation."""
    streams: List[bytes] = []
    covered_ranges: List[tuple[int, int]] = []

    for m in re.finditer(rb"<<[^>]*?/Length\s+(\d+)[^>]*?>>\s*stream(?:\r\n|\r|\n)", pdf_bytes, re.S):
        length = int(m.group(1))
        start = m.end()
        end = start + length
        if end <= len(pdf_bytes) and pdf_bytes[end:end + 20].lstrip(b"\r\n").startswith(b"endstream"):
            streams.append(pdf_bytes[start:end])
            covered_ranges.append((start, end))

    for m in re.finditer(rb"stream(?:\r\n|\n)(.*?)(?:\r\n|\n)?endstream", pdf_bytes, re.S):
        start, end = m.start(1), m.end(1)
        if any(cs <= start <= ce for cs, ce in covered_ranges):
            continue
        streams.append(m.group(1))

    return streams


def _decompress_pdf_stream(stream: bytes) -> Optional[str]:
    for candidate in (stream, stream + b"\r", stream + b"\n"):
        try:
            return zlib.decompress(candidate).decode("latin1", "ignore")
        except Exception:
            pass
    try:
        dec = zlib.decompressobj()
        data = dec.decompress(stream)
        if data:
            return data.decode("latin1", "ignore")
    except Exception:
        pass
    return None


def _extract_with_zlib_fallback(pdf_bytes: bytes) -> ExtractedPdfContent:
    """Stdlib PDF text-operator + ToUnicode CMap decoder when pdfplumber/pypdf are not installed."""
    streams = _extract_pdf_streams(pdf_bytes)
    dec_streams: List[str] = []
    cmap: Dict[str, str] = {}

    for stream in streams:
        decoded = _decompress_pdf_stream(stream)
        if decoded is None:
            continue
        dec_streams.append(decoded)
        if "beginbfchar" in decoded or "beginbfrange" in decoded:
            for blk in re.findall(r"beginbfchar(.*?)endbfchar", decoded, re.S):
                for src, dst in re.findall(r"<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>", blk):
                    try:
                        val = (
                            bytes.fromhex(dst).decode("utf-16-be", "ignore")
                            if len(dst) >= 4
                            else chr(int(dst, 16))
                        )
                        cmap[src.lower()] = val
                    except Exception:
                        pass
            for blk in re.findall(r"beginbfrange(.*?)endbfrange", decoded, re.S):
                for lo, hi, dst in re.findall(r"<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>\s*<([0-9a-fA-F]+)>", blk):
                    a, b, base = int(lo, 16), int(hi, 16), int(dst, 16)
                    w = len(lo)
                    for idx, code in enumerate(range(a, min(b + 1, a + 1024))):
                        cmap[f"{code:0{w}x}"] = chr(base + idx)

    lines_out: List[str] = []
    op_pat = re.compile(
        r"\(((?:[^()\\]|\\.)*)\)\s*Tj"
        r"|<([0-9a-fA-F]+)>\s*Tj"
        r"|\[(.*?)\]\s*TJ"
        r"|(?:[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?\s+T[dD]|T\*|ET)",
        re.S,
    )
    pages_detected = 0
    for decoded in dec_streams:
        cur_tokens: List[str] = []
        had_text = False
        for m in op_pat.finditer(decoded):
            if m.group(1) is not None:
                txt = m.group(1).replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\")
                if txt:
                    cur_tokens.append(txt)
                    had_text = True
            elif m.group(2) is not None:
                txt = _decode_pdf_hex_string(m.group(2), cmap)
                if txt:
                    cur_tokens.append(txt)
                    had_text = True
            elif m.group(3) is not None:
                parts: List[str] = []
                for sm in re.finditer(r"\(((?:[^()\\]|\\.)*)\)|<([0-9a-fA-F]+)>", m.group(3)):
                    if sm.group(1) is not None:
                        parts.append(sm.group(1).replace("\\(", "(").replace("\\)", ")").replace("\\\\", "\\"))
                    elif sm.group(2) is not None:
                        parts.append(_decode_pdf_hex_string(sm.group(2), cmap))
                joined = "".join(parts)
                if joined:
                    cur_tokens.append(joined)
                    had_text = True
            else:
                line_str = re.sub(r"[ \t]+", " ", " ".join(cur_tokens)).strip()
                if line_str:
                    lines_out.append(line_str)
                cur_tokens = []
        if cur_tokens:
            line_str = re.sub(r"[ \t]+", " ", " ".join(cur_tokens)).strip()
            if line_str:
                lines_out.append(line_str)
        if had_text:
            pages_detected += 1

    text = "\n".join(lines_out).strip()
    return ExtractedPdfContent(
        text=text,
        tables=[],
        page_count=pages_detected,
        parser_used="stdlib_zlib_fallback",
    )


def extract_pdf_content(pdf_bytes: bytes) -> ExtractedPdfContent:
    """Extract text and tables from raw PDF bytes with graceful parser degradation."""
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF"):
        return ExtractedPdfContent(error="Invalid or empty PDF payload")

    for fn in (_extract_with_pdfplumber, _extract_with_pypdf):
        try:
            res = fn(pdf_bytes)
            if res is not None:
                return res
        except Exception as exc:
            logger.warning("PDF parser %s failed: %s", fn.__name__, exc)

    try:
        return _extract_with_zlib_fallback(pdf_bytes)
    except Exception as exc:
        return ExtractedPdfContent(error=f"All PDF parsers failed: {exc}")


def parse_pdf_effective_date(text: str) -> Optional[str]:
    if not text:
        return None
    # Collapse spurious spaces inside dates caused by PDF glyphs e.g. "12 . 1 1 . 202 6" -> "12.11.2026"
    normalized = re.sub(r"(\d)\s+([./-])\s+(\d)", r"\1\2\3", text)
    normalized = re.sub(r"(\d)\s+(\d)", r"\1\2", normalized)
    patterns = (
        r"(?:w\.?e\.?f\.?|updated\s+on|effective\s+from|as\s+on)\s*[:\-]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
        r"(\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{4})",
    )
    for pat in patterns:
        m = re.search(pat, normalized, re.I)
        if m:
            return re.sub(r"\s+", " ", m.group(1)).strip()
    return None


def parse_mclr_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    """Extract Canara Bank MCLR tenor rates (especially 1-Year MCLR) and effective date."""
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text)
    # Collapse spaced digits inside decimals (e.g. "8 . 9 0 %" -> "8.90%")
    text_norm = re.sub(r"(\d)\s*\.\s*(\d)\s*(\d?)", r"\1.\2\3", text)
    eff_date = parse_pdf_effective_date(text_norm)
    one_yr = None
    m_1yr = re.search(r"One\s*-?\s*year\s+MCLR\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*%", text_norm, re.I)
    if m_1yr:
        one_yr = float(m_1yr.group(1))
    return {
        "effective_date": eff_date,
        "one_yr_mclr_pct": one_yr,
        "parser_used": extracted.parser_used,
        "raw_text": text_norm[:600] if text_norm else None,
    }


def parse_agri_roi_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    """Parse Canara Bank's Agriculture & Allied ROI PDF (`roi-18-08-2026`)."""
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text)
    effective_date = parse_pdf_effective_date(text)

    rates: Dict[str, Any] = {
        "effective_date": effective_date,
        "parser_used": extracted.parser_used,
        "slabs": [],
    }

    if not text:
        return rates

    kcc_match = re.search(
        r"KCCs?\s+Loans\s+upto\s+Rs\.?\s*3\.00\s*Lakh.*?Kisan\s+Credit\s+Card\s+Scheme\s+(\d+(?:\.\d+)?)",
        text,
        re.I,
    )
    if kcc_match:
        rates["kcc_upto_3lakh_pct"] = float(kcc_match.group(1))
        rates["slabs"].append(
            {
                "scheme": "Kisan Credit Card Scheme (up to Rs. 3.00 Lakh)",
                "rate_pct": float(kcc_match.group(1)),
                "note": "Published KCC rate up to Rs. 3.00 Lakh (subject to GoI interest subvention)",
            }
        )

    for label, pat in (
        ("Kisan Credit Card Scheme Non Subvention (up to Rs. 3.00 Lakh)", r"Kisan\s+Credit\s+Card\s+Scheme\s+Non\s+Subvention\s+(MCLR[^K]+?)(?:iii|KCCs)"),
        ("KCC Loans above Rs. 3.00 Lakh", r"KCCs?\s+Loans\s+above\s+Rs\.?\s*3\.00\s*Lakh.*?Kisan\s+Credit\s+Card\s+Scheme\s+(\d+\.\d+)"),
        ("Agriculture Loans up to Rs. 3.00 Lakh (Spread over MCLR)", r"Agriculture\s+Loans\s+up\s*to\s*Rs\.?\s*3\.00\s*lakh.*?Various\s+Short\s+Term\s+and\s+Term\s+Loans\*?\s+(\d+\.\d+)"),
        ("Agriculture Loans Rs. 3.00 Lakh to Rs. 1.00 Crore (Spread over MCLR)", r"Agriculture\s+Loans\s+above\s+Rs\.?\s*3\.00\s*Lakh\s+up\s*to\s*Rs\.?\s*1\.00\s*Crore.*?(\d+\.\d+)"),
    ):
        m = re.search(pat, text, re.I)
        if m:
            rates["slabs"].append({"scheme": label, "published_value": m.group(1).strip()})

    return rates


def parse_credit_card_mitc_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    """Parse Canara Bank Credit Card MITC PDF for finance charges, interest-free period, fees, and T&C."""
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text)
    info: Dict[str, Any] = {
        "effective_date": parse_pdf_effective_date(text),
        "parser_used": extracted.parser_used,
        "finance_charge_raw": None,
        "interest_free_period_raw": None,
        "min_rate_pct": None,
        "max_rate_pct": None,
        "fees_raw": None,
        "terms_raw": [],
    }
    if not text:
        return info

    fc = re.search(
        r"(?:Finance\s+Charges|Interest\s+Charges|Rate\s+of\s+Interest).*?(\d+(?:\.\d+)?%\s*p\.?m\.?|\d+(?:\.\d+)?%\s*p\.?a\.?)[^.]{0,220}",
        text,
        re.I,
    )
    if fc:
        info["finance_charge_raw"] = fc.group(0)[:300].strip()
        pa_pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*p\.?a\.?", fc.group(0), re.I)]
        if pa_pcts:
            info["min_rate_pct"] = min(pa_pcts)
            info["max_rate_pct"] = max(pa_pcts)
        else:
            pm_pcts = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*%\s*(?:p\.?m\.?|per\s+month)", fc.group(0), re.I)]
            if pm_pcts:
                info["min_rate_pct"] = round(min(pm_pcts) * 12, 2)
                info["max_rate_pct"] = round(max(pm_pcts) * 12, 2)

    ifp = re.search(r"interest[- ]free\s+(?:credit\s+)?period[^.]{0,160}\.", text, re.I)
    if ifp:
        info["interest_free_period_raw"] = ifp.group(0).strip()

    fee_matches = re.findall(r"(?:ENROLMENT\s+FEE|ANNUAL\s+FEE|LATE\s+PAYMENT\s+FEE|CASH\s+ADVANCE\s+FEE)[^.]{0,200}\.", text, re.I)
    if fee_matches:
        info["fees_raw"] = " | ".join(fee_matches[:3])[:450]

    for kw in ("billing cycle", "minimum amount due", "grievance redressal"):
        m_t = re.search(rf"[^.]*{kw}[^.]*\.", text, re.I)
        if m_t:
            info["terms_raw"].append(m_t.group(0).strip()[:240])

    return info


def parse_penal_charges_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    """Parse Canara Bank Policy on Penal Charges PDF (`policy-on-penal-charges-101125`)."""
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text)
    if not text:
        return {}
    eff = parse_pdf_effective_date(text)
    snippet = None
    m = re.search(
        r"(?:penal\s+charges?.*?(?:(?<!w)(?<!e)(?<!f)(?<!Rs)(?<!No)\.(?=\s+[A-Z]|\s*$)|$))",
        text,
        re.I,
    )
    if m:
        snippet = m.group(0).strip()[:320]
    return {
        "effective_date": eff,
        "summary": snippet or text[:320],
        "parser_used": extracted.parser_used,
    }


def parse_service_charges_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    """Parse Canara Bank Credit Related Service Charges PDF (`service-charges-to-be-updated-in-website-1-1`)."""
    extracted = extract_pdf_content(pdf_bytes)
    text = re.sub(r"\s+", " ", extracted.text)
    if not text:
        return {}
    summary_parts: List[str] = []
    for pat in (
        r"Processing\s+Charges?[^;]{20,240}",
        r"Documentation\s+Charges?[^;]{15,200}",
        r"Inspection\s+Charges?[^;]{15,200}",
    ):
        m = re.search(pat, text, re.I)
        if m:
            summary_parts.append(m.group(0).strip().rstrip(".,;:-"))
    return {
        "effective_date": parse_pdf_effective_date(text),
        "summary": " | ".join(summary_parts) if summary_parts else text[:350],
        "raw_text": text[:3000],
        "parser_used": extracted.parser_used,
    }
