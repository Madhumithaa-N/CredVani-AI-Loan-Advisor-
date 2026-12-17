"""Centralized Canara Bank interest rate, charge schedule, and contact info extractor."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from bs4 import BeautifulSoup

from app.scraper.config import CHARGE_PAGE_URLS, RATE_PAGE_URLS
from app.scraper.http_client import CanaraHttpClient
from app.scraper.pdf_parser import (
    parse_agri_roi_pdf,
    parse_credit_card_mitc_pdf,
    parse_mclr_pdf,
    parse_penal_charges_pdf,
    parse_service_charges_pdf,
)

logger = logging.getLogger(__name__)


@dataclass
class MatchedRateData:
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None
    spread_pct: Optional[str] = None
    women_concession_pct: Optional[float] = None
    category_concessions: List[str] = field(default_factory=list)
    benchmark: Optional[str] = None
    effective_date: Optional[str] = None
    raw_text: Optional[str] = None
    slabs: List[Dict[str, Any]] = field(default_factory=list)
    source_urls: List[str] = field(default_factory=list)


@dataclass
class CanaraRateRegistry:
    rllr_pct: Optional[float] = None
    rllr_effective_date: Optional[str] = None
    one_yr_mclr_pct: Optional[float] = None
    mclr_effective_date: Optional[str] = None
    retail_rllr_products: Dict[str, MatchedRateData] = field(default_factory=dict)
    retail_fixed_products: Dict[str, MatchedRateData] = field(default_factory=dict)
    msme_summary: Optional[MatchedRateData] = None
    gold_rates: Dict[str, MatchedRateData] = field(default_factory=dict)
    agri_rates: Dict[str, Any] = field(default_factory=dict)
    credit_card_mitc: Dict[str, Any] = field(default_factory=dict)
    gold_charges: Dict[str, str] = field(default_factory=dict)
    card_charges: Dict[str, str] = field(default_factory=dict)
    penal_charges_summary: Optional[str] = None
    credit_charges_summary: Optional[str] = None
    bank_contact_info: Dict[str, Any] = field(default_factory=dict)
    rate_sources: List[str] = field(default_factory=list)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xa0", " ")).strip()


def _normalize_key(name: str) -> str:
    key = _clean(name).lower()
    key = re.sub(r"^\d+[\.\)]\s*", "", key)
    key = re.sub(r"[^a-z0-9]+", " ", key).strip()
    return key


def _extract_floats(cells: List[str]) -> List[float]:
    vals: List[float] = []
    for c in cells:
        c_clean = c.replace("%", "").strip()
        if re.fullmatch(r"-?\d+(?:\.\d+)?", c_clean):
            vals.append(float(c_clean))
    return vals


def parse_retail_rllr_html(html: str, source_url: str) -> tuple[Optional[float], Optional[str], Dict[str, MatchedRateData]]:
    """Parse `/pages/rates-of-interest-for-retail-lending-schemes-linked-to-rllr` table accurately."""
    soup = BeautifulSoup(html, "html.parser")
    text = _clean(soup.get_text(" "))

    rllr_pct: Optional[float] = None
    eff_date: Optional[str] = None
    m_rllr = re.search(
        r"RLLR\s+OF\s+THE\s+BANK\s*[–—-]?\s*(\d+(?:\.\d+)?)\s*%?\*?\s*(?:w\.?e\.?f\.?\s*([\d./-]+))?",
        text,
        re.I,
    )
    if m_rllr:
        rllr_pct = float(m_rllr.group(1))
        eff_date = m_rllr.group(2)

    table = soup.find("table")
    if not table:
        return rllr_pct, eff_date, {}

    products: Dict[str, MatchedRateData] = {}
    current_product: Optional[str] = None
    current_slab_label: Optional[str] = None

    for tr in table.find_all("tr"):
        cells = [_clean(td.get_text(" ")) for td in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if not cells:
            continue

        joined = " ".join(cells)
        lower_joined = joined.lower()
        if any(skip in lower_joined for skip in ("rates of interest for retail", "sl. no", "credit risk premium", "rllr of the bank")):
            continue
        if all(re.fullmatch(r"\d+", c) for c in cells):
            continue
        if lower_joined.startswith("note") or lower_joined.startswith("applicable administrative"):
            continue

        if len(cells) >= 2 and re.fullmatch(r"\d+", cells[0]) and not re.search(r"^\d+\.\d+$", cells[1]):
            prod_title = cells[1].lstrip("*").rstrip(":").strip()
            current_product = _normalize_key(prod_title)
            current_slab_label = None
            entry = products.setdefault(
                current_product,
                MatchedRateData(
                    rate_type="Floating",
                    benchmark=f"RLLR ({rllr_pct}%)" if rllr_pct is not None else "RLLR",
                    effective_date=eff_date,
                    source_urls=[source_url],
                ),
            )
            rest_nums = _extract_floats(cells[2:])
            if rest_nums:
                _ingest_rllr_row_numbers(entry, cells[2:], rest_nums, current_slab_label)
            continue

        if len(cells) <= 2 and not _extract_floats(cells):
            if any(k in lower_joined for k in ("applicable roi", "canara green vehicle", "other retail")):
                if "canara green vehicle" in lower_joined:
                    current_product = _normalize_key("Canara Green Vehicle EV")
                    products.setdefault(
                        current_product,
                        MatchedRateData(
                            rate_type="Floating",
                            benchmark=f"RLLR ({rllr_pct}%)" if rllr_pct is not None else "RLLR",
                            effective_date=eff_date,
                            source_urls=[source_url],
                        ),
                    )
                else:
                    current_slab_label = joined
            continue

        if current_product:
            entry = products.setdefault(
                current_product,
                MatchedRateData(
                    rate_type="Floating",
                    benchmark=f"RLLR ({rllr_pct}%)" if rllr_pct is not None else "RLLR",
                    effective_date=eff_date,
                    source_urls=[source_url],
                ),
            )
            nums = _extract_floats(cells)
            if nums:
                _ingest_rllr_row_numbers(entry, cells, nums, current_slab_label)

    girl_concession_match = re.search(
        r"Concession\s+of\s+(\d+(?:\.\d+)?)\s*%\s*ROI\s+extended\s+to\s+girl\s+students",
        text,
        re.I,
    )
    if girl_concession_match and "education loans" in products:
        val = float(girl_concession_match.group(1))
        products["education loans"].women_concession_pct = val
        products["education loans"].category_concessions.append(f"{val:.2f}% ROI concession for girl students")

    for key, item in products.items():
        effective_rates = [s["effective_rate_pct"] for s in item.slabs if s.get("effective_rate_pct") is not None]
        if effective_rates:
            item.min_rate_pct = min(effective_rates)
            item.max_rate_pct = max(effective_rates)
            if rllr_pct:
                sp_lo = round(item.min_rate_pct - rllr_pct, 2)
                sp_hi = round(item.max_rate_pct - rllr_pct, 2)
                item.spread_pct = (
                    f"{sp_lo:+.2f}%" if sp_lo == sp_hi else f"{sp_lo:+.2f}% to {sp_hi:+.2f}%"
                )
            if item.women_concession_pct and not item.category_concessions:
                item.category_concessions.append(f"{item.women_concession_pct:.2f}% concession for women borrowers")
            item.raw_text = (
                f"{item.min_rate_pct:.2f}% – {item.max_rate_pct:.2f}% p.a. ({item.benchmark})"
                if item.min_rate_pct != item.max_rate_pct
                else f"{item.min_rate_pct:.2f}% p.a. ({item.benchmark})"
            )

    return rllr_pct, eff_date, products


def _ingest_rllr_row_numbers(
    entry: MatchedRateData,
    cells: List[str],
    nums: List[float],
    slab_label: Optional[str],
) -> None:
    row_label = " | ".join(c for c in cells if not re.fullmatch(r"-?\d+(?:\.\d+)?%?", c.strip()))
    if len(nums) >= 7:
        women_eff = nums[3]
        other_eff = nums[6]
        if 5.5 <= women_eff <= 25.0 and 5.5 <= other_eff <= 25.0:
            diff = round(other_eff - women_eff, 2)
            if 0 < diff <= 1.5 and (entry.women_concession_pct is None or diff > entry.women_concession_pct):
                entry.women_concession_pct = diff
            entry.slabs.append(
                {
                    "tier": row_label or slab_label or "Standard",
                    "slab": slab_label,
                    "women_rate_pct": women_eff,
                    "other_rate_pct": other_eff,
                    "effective_rate_pct": women_eff,
                }
            )
            entry.slabs.append(
                {
                    "tier": f"{row_label or 'Standard'} (Other Borrowers)",
                    "slab": slab_label,
                    "effective_rate_pct": other_eff,
                }
            )
            return

    if len(nums) >= 3:
        eff = nums[-1]
        if 5.5 <= eff <= 25.0:
            entry.slabs.append(
                {
                    "tier": row_label or slab_label or "Standard",
                    "slab": slab_label,
                    "effective_rate_pct": eff,
                }
            )


def _ingest_fixed_row_numbers(
    entry: MatchedRateData,
    cells: List[str],
    nums: List[float],
    slab_label: Optional[str],
) -> None:
    row_label = " | ".join(c for c in cells if not re.fullmatch(r"-?\d+(?:\.\d+)?%?", c.strip()))
    if len(nums) >= 9:
        women_eff = nums[4]
        other_eff = nums[8]
        if 5.5 <= women_eff <= 25.0 and 5.5 <= other_eff <= 25.0:
            diff = round(other_eff - women_eff, 2)
            if diff > 0 and (entry.women_concession_pct is None or diff > entry.women_concession_pct):
                entry.women_concession_pct = diff
            entry.slabs.append(
                {
                    "tier": f"{row_label or slab_label or 'Fixed Rate'} (Fixed)",
                    "slab": slab_label,
                    "women_rate_pct": women_eff,
                    "other_rate_pct": other_eff,
                    "effective_rate_pct": women_eff,
                }
            )
            entry.slabs.append(
                {
                    "tier": f"{row_label or slab_label or 'Fixed Rate'} (Other Borrowers, Fixed)",
                    "slab": slab_label,
                    "effective_rate_pct": other_eff,
                }
            )
            return

    if len(nums) >= 4:
        eff = nums[-1]
        if 5.5 <= eff <= 25.0:
            entry.slabs.append(
                {
                    "tier": f"{row_label or slab_label or 'Fixed Rate'} (Fixed)",
                    "slab": slab_label,
                    "effective_rate_pct": eff,
                }
            )


def parse_retail_fixed_html(html: str, source_url: str) -> Dict[str, MatchedRateData]:
    """Parse `/pages/interest-for-retail-lending-schemes-linked-to-fixed-rate-of%20interest`."""
    soup = BeautifulSoup(html, "html.parser")
    text = _clean(soup.get_text(" "))
    eff_date: Optional[str] = None
    m_rllr = re.search(
        r"RLLR\s+OF\s+THE\s+BANK\s*[–—-]?\s*(\d+(?:\.\d+)?)\s*%?\*?\s*(?:w\.?e\.?f\.?\s*([\d./-]+))?",
        text,
        re.I,
    )
    if m_rllr:
        eff_date = m_rllr.group(2)

    products: Dict[str, MatchedRateData] = {}
    current_product: Optional[str] = None
    current_slab: Optional[str] = None

    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            cells = [_clean(td.get_text(" ")) for td in tr.find_all(["th", "td"])]
            cells = [c for c in cells if c]
            if not cells:
                continue
            joined = " ".join(cells)
            lower_joined = joined.lower()
            if any(skip in lower_joined for skip in ("sl.no", "sl. no", "fixed rate premium", "credit risk premium", "rllr of the bank")):
                continue
            if all(re.fullmatch(r"\d+", c) for c in cells):
                continue

            if len(cells) >= 2 and re.fullmatch(r"\d+", cells[0]) and not re.search(r"^\d+\.\d+$", cells[1]):
                prod_title = cells[1].lstrip("*^").rstrip(":").strip()
                current_product = _normalize_key(prod_title)
                current_slab = None
                entry = products.setdefault(
                    current_product,
                    MatchedRateData(
                        rate_type="Fixed",
                        benchmark="Fixed Rate (RLLR + FRP)",
                        effective_date=eff_date,
                        source_urls=[source_url],
                    ),
                )
                rest_nums = _extract_floats(cells[2:])
                if rest_nums:
                    _ingest_fixed_row_numbers(entry, cells[2:], rest_nums, current_slab)
                continue

            if len(cells) >= 2 and not cells[0].upper().startswith("CRG") and not cells[0].lower().startswith(("a.", "b.", "c.", "coll", "where")):
                first_clean = re.sub(r"^(?:i+\.|[a-z]\))\s*", "", cells[0], flags=re.I).strip()
                if any(k in first_clean.lower() for k in ("canara", "vidya", "iba skill", "pm vidyalaxmi", "crts", "housing")):
                    current_product = _normalize_key(first_clean)
                    entry = products.setdefault(
                        current_product,
                        MatchedRateData(
                            rate_type="Fixed",
                            benchmark="Fixed Rate (RLLR + FRP)",
                            effective_date=eff_date,
                            source_urls=[source_url],
                        ),
                    )
                    rest_nums = _extract_floats(cells[1:])
                    if rest_nums:
                        _ingest_fixed_row_numbers(entry, cells[1:], rest_nums, current_slab)
                    continue

            if current_product:
                entry = products[current_product]
                nums = _extract_floats(cells)
                if nums:
                    _ingest_fixed_row_numbers(entry, cells, nums, current_slab)

    for item in products.values():
        effs = [s["effective_rate_pct"] for s in item.slabs if s.get("effective_rate_pct") is not None]
        if effs:
            item.min_rate_pct = min(effs)
            item.max_rate_pct = max(effs)
            item.raw_text = (
                f"{item.min_rate_pct:.2f}% – {item.max_rate_pct:.2f}% p.a. (Fixed Rate)"
                if item.min_rate_pct != item.max_rate_pct
                else f"{item.min_rate_pct:.2f}% p.a. (Fixed Rate)"
            )
    return products


def parse_loans_master_gold_rates(
    html: str,
    source_url: str,
    rllr_pct: Optional[float] = None,
    one_yr_mclr_pct: Optional[float] = None,
) -> Dict[str, MatchedRateData]:
    """Parse `/pages/loans-interest-rates` table for Swarna / Gold Loan rates (handling rowspan cells)."""
    soup = BeautifulSoup(html, "html.parser")
    gold_map: Dict[str, MatchedRateData] = {}
    last_agri_rate: Optional[str] = None
    last_swarna_rate: Optional[str] = None

    for tr in soup.find_all("tr"):
        cells = [_clean(td.get_text(" ")) for td in tr.find_all(["th", "td"])]
        cells = [c for c in cells if c]
        if not cells:
            continue
        joined = " ".join(cells)
        lower_j = joined.lower()

        if "agriculture gold loans" in lower_j or "overdraft facility to agriculturists" in lower_j:
            rate_str = " ".join(c for c in cells if "%" in c or "mclr" in c.lower() or "rllr" in c.lower()) or last_agri_rate
            if rate_str:
                last_agri_rate = rate_str
                eff_val = None
                spread_str = None
                m_mclr = re.search(r"MCLR\s*\+\s*(\d+(?:\.\d+)?)\s*%", rate_str, re.I)
                if m_mclr:
                    spread_str = f"+{m_mclr.group(1)}% over 1-Yr MCLR"
                    if one_yr_mclr_pct:
                        eff_val = round(one_yr_mclr_pct + float(m_mclr.group(1)), 2)
                gold_map["agriculture gold loans"] = MatchedRateData(
                    min_rate_pct=eff_val,
                    max_rate_pct=eff_val,
                    rate_type="Floating",
                    spread_pct=spread_str,
                    benchmark=f"1-Year MCLR ({one_yr_mclr_pct}%)" if one_yr_mclr_pct else "1 Year MCLR",
                    raw_text=f"{eff_val:.2f}% p.a. ({rate_str})" if eff_val else rate_str,
                    source_urls=[source_url],
                )
                gold_map["overdraft facility to agriculturists"] = gold_map["agriculture gold loans"]
            continue

        if "swarna" in lower_j:
            rate_str = " ".join(c for c in cells if "%" in c or "rllr" in c.lower() or "mclr" in c.lower()) or last_swarna_rate
            if rate_str:
                last_swarna_rate = rate_str
                spread_m = re.search(r"RLLR\s*\+\s*(\d+(?:\.\d+)?)\s*%", rate_str, re.I)
                eff_val = round(rllr_pct + float(spread_m.group(1)), 2) if (rllr_pct and spread_m) else None
                spread_str = f"+{spread_m.group(1)}% over RLLR" if spread_m else None
                for key_name in ("swarna loans", "swarna overdraft", "swarna express", "swarna monthly interest"):
                    if key_name.split()[1] in lower_j or key_name == "swarna loans":
                        gold_map[key_name] = MatchedRateData(
                            min_rate_pct=eff_val,
                            max_rate_pct=eff_val,
                            rate_type="Floating",
                            spread_pct=spread_str,
                            benchmark=f"RLLR ({rllr_pct}%)" if rllr_pct else "RLLR",
                            raw_text=f"{eff_val:.2f}% p.a. ({rate_str})" if eff_val else rate_str,
                            source_urls=[source_url],
                        )
    return gold_map


def parse_msme_rllr_html(html: str, source_url: str, rllr_pct: Optional[float]) -> MatchedRateData:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["header", "nav", "footer", "script", "style"]):
        tag.decompose()
    text = _clean(soup.get_text(" "))
    crp_vals = [float(x) for x in re.findall(r"(?:RLLR\s*\+\s*)?(\d\.\d{2})\s*%?", text, re.I)]
    spreads = [v for v in crp_vals if 0.2 <= v <= 6.0 and (rllr_pct is None or abs(v - rllr_pct) > 0.5)]
    min_rate = round(rllr_pct + min(spreads), 2) if (rllr_pct and spreads) else None
    max_rate = round(rllr_pct + max(spreads), 2) if (rllr_pct and spreads) else None

    women_conc = None
    concessions: List[str] = []
    if re.search(r"0\.50%\s*(?:in the applicable rate|concession)[^.]{0,80}women\s+entrepreneur", text, re.I):
        women_conc = 0.50
        concessions.append("0.50% ROI concession for Women Entrepreneurs under MSME schemes")

    spread_str = f"+{min(spreads):.2f}% to +{max(spreads):.2f}% CRP" if spreads else None
    raw = (
        f"{min_rate:.2f}% – {max_rate:.2f}% p.a. (RLLR {rllr_pct}% + CRP {min(spreads):.2f}%–{max(spreads):.2f}%)"
        if (min_rate and max_rate and spreads)
        else "RLLR + Credit Risk Premium (CRP) as per external/internal rating"
    )
    return MatchedRateData(
        min_rate_pct=min_rate,
        max_rate_pct=max_rate,
        rate_type="Floating",
        spread_pct=spread_str,
        women_concession_pct=women_conc,
        category_concessions=concessions,
        benchmark=f"RLLR ({rllr_pct}%)" if rllr_pct is not None else "RLLR",
        raw_text=raw,
        source_urls=[source_url],
    )


def parse_gold_charges_html(html: str) -> Dict[str, str]:
    """Parse `/service-charges-on-gold-loan-schemes` into Swarna & Agri Gold fee strings."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["header", "nav", "footer", "script", "style"]):
        tag.decompose()
    text = _clean(soup.get_text(" "))
    charges: Dict[str, str] = {}
    m_swarna = re.search(r"Swarna\s+loan\s+(0\.30%[^S]+?)(?=Swarna\s+Overdraft|$)", text, re.I)
    if m_swarna:
        charges["swarna_loan"] = m_swarna.group(1).strip()
    m_exp = re.search(r"Swarna\s+Express\s+(0\.15%[^3]+?)(?=3\.|Safe-Keeping|$)", text, re.I)
    if m_exp:
        charges["swarna_other"] = m_exp.group(1).strip()
    m_agri = re.search(r"Processing\s+Charges\s+for\s+all\s+Canara\s+Agricultural\s+Gold\s+Loan\s+Schemes\s*:?\s*(.+?)(?=2\.|Processing\s+Charges\s+for\s+Swarna)", text, re.I)
    if m_agri:
        charges["agri_gold"] = _clean(m_agri.group(1))[:360]
    m_safe = re.search(r"Safe-Keeping\s+Charges[^.]{0,220}", text, re.I)
    if m_safe:
        charges["safe_keeping"] = m_safe.group(0).strip()
    m_app = re.search(r"Jewel\s+Appraiser\s+Charges[^.]{0,180}\.", text, re.I)
    if m_app:
        charges["jewel_appraiser"] = m_app.group(0).strip()
    return charges


def parse_card_charges_html(html: str) -> Dict[str, str]:
    """Parse `/service-charges-related-to-cards` into per-variant enrolment/annual/inactivity fees."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["header", "nav", "footer", "script", "style"]):
        tag.decompose()
    text = _clean(soup.get_text(" "))
    out: Dict[str, str] = {}
    if "Service Charges related to Credit Card" in text:
        idx = text.find("Service Charges related to Credit Card")
        out["summary"] = text[idx:idx + 600]
    for variant, pat in (
        ("visa corporate", r"Canara\s+Card\s+Visa\s+corporate[^C]{0,120}"),
        ("signature", r"Canara\s+Card\s+signature[^C]{0,140}"),
        ("select", r"Canara\s+Card\s+Select[^C]{0,140}"),
        ("world", r"Canara\s+Card\s+(?:Select/\s*)?World[^C]{0,140}"),
        ("platinum", r"Canara\s+Card\s+Platinum[^C]{0,140}"),
        ("gold", r"Canara\s+Card\s+Gold[^C]{0,140}"),
        ("classic", r"Canara\s+Card\s+(?:Visa\s+)?Classic[^C]{0,140}"),
        ("standard", r"Mastercard\s+Standard[^C]{0,140}"),
    ):
        matches = re.findall(pat, text, re.I)
        if matches:
            out[variant] = " | ".join(_clean(m) for m in matches[:3])
    return out


def parse_contact_us_html(html: str) -> Dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["header", "nav", "footer", "script", "style"]):
        tag.decompose()
    text = _clean(soup.get_text(" "))
    tolls = sorted(set(re.findall(r"\b1800[\s-]?\d{3,4}(?:[\s-]?\d{4})?\b", text)))
    emails = sorted(set(re.findall(r"[A-Za-z0-9._%+-]+@canarabank\.(?:bank\.in|com)", text, re.I)))
    return {
        "toll_free_helplines": tolls[:5] or ["1800 1030"],
        "official_emails": emails[:4],
        "branch_locator_url": "https://www.canarabank.bank.in/Locator",
        "contact_us_url": "https://www.canarabank.bank.in/contact-us",
    }


def build_rate_registry(client: CanaraHttpClient, errors: List[Dict[str, Any]]) -> CanaraRateRegistry:
    """Fetch Canara Bank's centralized HTML & PDF rate, charge, and contact schedules."""
    registry = CanaraRateRegistry()

    # 1. Retail RLLR Master Table
    rllr_url = RATE_PAGE_URLS["retail_rllr"]
    res = client.fetch(rllr_url)
    if res.text:
        rllr_pct, eff_date, retail_map = parse_retail_rllr_html(res.text, res.final_url)
        registry.rllr_pct = rllr_pct
        registry.rllr_effective_date = eff_date
        registry.retail_rllr_products = retail_map
        registry.rate_sources.append(res.final_url)
    elif res.error:
        errors.append({"url": rllr_url, "stage": "rate_registry", "status_code": res.status_code, "error": res.error})

    # 2. Retail Fixed-Rate Table
    fixed_url = RATE_PAGE_URLS["retail_fixed"]
    fixed_res = client.fetch(fixed_url)
    if fixed_res.text:
        registry.retail_fixed_products = parse_retail_fixed_html(fixed_res.text, fixed_res.final_url)
        registry.rate_sources.append(fixed_res.final_url)
    elif fixed_res.error:
        errors.append({"url": fixed_url, "stage": "rate_registry", "status_code": fixed_res.status_code, "error": fixed_res.error})

    # 3. MSME RLLR Rates
    msme_url = RATE_PAGE_URLS["msme_rllr"]
    msme_res = client.fetch(msme_url)
    if msme_res.text:
        registry.msme_summary = parse_msme_rllr_html(msme_res.text, msme_res.final_url, registry.rllr_pct)
        registry.rate_sources.append(msme_res.final_url)
    elif msme_res.error:
        errors.append({"url": msme_url, "stage": "rate_registry", "status_code": msme_res.status_code, "error": msme_res.error})

    # 4. MCLR PDF (parsed before Loans Master & Agri PDF so 1-Yr MCLR can resolve effective rates!)
    mclr_pdf_url = RATE_PAGE_URLS["mclr_pdf"]
    mclr_res = client.fetch(mclr_pdf_url, allow_js_fallback=False)
    if mclr_res.is_pdf and mclr_res.raw_bytes:
        mclr_info = parse_mclr_pdf(mclr_res.raw_bytes)
        registry.mclr_effective_date = mclr_info.get("effective_date")
        registry.one_yr_mclr_pct = mclr_info.get("one_yr_mclr_pct")
        registry.rate_sources.append(mclr_res.final_url)
    elif mclr_res.error:
        errors.append({"url": mclr_pdf_url, "stage": "rate_registry", "status_code": mclr_res.status_code, "error": mclr_res.error})

    # 5. Gold / Swarna / Benchmark Master HTML
    master_url = RATE_PAGE_URLS["loans_master"]
    master_res = client.fetch(master_url)
    if master_res.text:
        registry.gold_rates = parse_loans_master_gold_rates(
            master_res.text, master_res.final_url, registry.rllr_pct, registry.one_yr_mclr_pct
        )
        registry.rate_sources.append(master_res.final_url)
    elif master_res.error:
        errors.append({"url": master_url, "stage": "rate_registry", "status_code": master_res.status_code, "error": master_res.error})

    # 6. Agriculture & Allied / KCC ROI PDF (`roi-18-08-2026`)
    agri_pdf_url = RATE_PAGE_URLS["agri_roi_pdf"]
    agri_res = client.fetch(agri_pdf_url, allow_js_fallback=False)
    if agri_res.is_pdf and agri_res.raw_bytes:
        registry.agri_rates = parse_agri_roi_pdf(agri_res.raw_bytes)
        registry.rate_sources.append(agri_res.final_url)
    elif agri_res.error:
        errors.append({"url": agri_pdf_url, "stage": "rate_registry", "status_code": agri_res.status_code, "error": agri_res.error})

    # 7. Credit Card MITC PDF
    mitc_url = RATE_PAGE_URLS["credit_card_mitc_pdf"]
    mitc_res = client.fetch(mitc_url, allow_js_fallback=False)
    if mitc_res.is_pdf and mitc_res.raw_bytes:
        registry.credit_card_mitc = parse_credit_card_mitc_pdf(mitc_res.raw_bytes)
        registry.rate_sources.append(mitc_res.final_url)
    elif mitc_res.error:
        errors.append({"url": mitc_url, "stage": "rate_registry", "status_code": mitc_res.status_code, "error": mitc_res.error})

    # 8. Gold Service Charges, Card Service Charges, Penal Charges, Credit Service Charges & Contact Us
    gold_ch_res = client.fetch(CHARGE_PAGE_URLS["gold_charges"])
    if gold_ch_res.text:
        registry.gold_charges = parse_gold_charges_html(gold_ch_res.text)
        registry.rate_sources.append(gold_ch_res.final_url)

    card_ch_res = client.fetch(CHARGE_PAGE_URLS["card_charges"])
    if card_ch_res.text:
        registry.card_charges = parse_card_charges_html(card_ch_res.text)
        registry.rate_sources.append(card_ch_res.final_url)

    penal_res = client.fetch(CHARGE_PAGE_URLS["penal_charges_pdf"], allow_js_fallback=False)
    if penal_res.is_pdf and penal_res.raw_bytes:
        penal_info = parse_penal_charges_pdf(penal_res.raw_bytes)
        registry.penal_charges_summary = penal_info.get("summary")
        registry.rate_sources.append(penal_res.final_url)

    credit_ch_res = client.fetch(CHARGE_PAGE_URLS["credit_charges_pdf"], allow_js_fallback=False)
    if credit_ch_res.is_pdf and credit_ch_res.raw_bytes:
        ch_info = parse_service_charges_pdf(credit_ch_res.raw_bytes)
        registry.credit_charges_summary = ch_info.get("summary")
        registry.rate_sources.append(credit_ch_res.final_url)

    contact_res = client.fetch(CHARGE_PAGE_URLS["contact_us"])
    if contact_res.text:
        registry.bank_contact_info = parse_contact_us_html(contact_res.text)
    else:
        registry.bank_contact_info = {
            "toll_free_helplines": ["1800 1030"],
            "official_emails": [],
            "branch_locator_url": "https://www.canarabank.bank.in/Locator",
            "contact_us_url": CHARGE_PAGE_URLS["contact_us"],
        }

    return registry


def match_rate_for_product(loan_name: str, categories: List[str], registry: CanaraRateRegistry) -> Optional[MatchedRateData]:
    """Match a scraped loan product against Canara Bank's centralized RLLR/Fixed/MSME/Gold/Agri rate tables."""
    norm = _normalize_key(loan_name)

    direct_aliases = [
        ("home loan plus", "canara home loan plus term loan"),
        ("home loan secure", "canara home loan secure"),
        ("site loan", "canara site"),
        ("apna ghar", "canara apna ghar"),
        ("kuteer", "housing loan"),
        ("housing loan", "housing loan"),
        ("home loan", "housing loan"),
        ("rooftop solar", "canara rooftop solar crts pm surya ghar yojana pmsgy"),
        ("crts", "canara rooftop solar crts pm surya ghar yojana pmsgy"),
        ("green wheels", "canara green vehicle ev"),
        ("canara vehicle", "canara vehicle loan"),
        ("canara mortgage", "canara mortgage"),
        ("canara rent", "canara rent"),
        ("canara jeevan", "canara jeevan"),
        ("canara budget", "canara budget individual"),
        ("canara pension", "canara pension"),
        ("canara heal", "canara heal"),
        ("canara cash", "canara cash"),
        ("canara ready cash", "canara readycash"),
        ("readycash", "canara readycash"),
        ("insta mf", "canara insta mf loan"),
        ("skill loan", "education loans"),
        ("vidyalaxmi", "pm vidyalaxmi scheme"),
        ("vidya", "education loans"),
        ("education loan", "education loans"),
        ("masters degree", "education loans"),
    ]
    for substr, target in direct_aliases:
        if substr in norm:
            if target in registry.retail_rllr_products:
                return registry.retail_rllr_products[target]
            if target in registry.retail_fixed_products:
                return registry.retail_fixed_products[target]
            for table in (registry.retail_rllr_products, registry.retail_fixed_products):
                for k, v in table.items():
                    if substr in k:
                        return v

    if "gold" in categories or "swarna" in norm:
        if "agriculture" in categories and "agriculture gold loans" in registry.gold_rates:
            return registry.gold_rates["agriculture gold loans"]
        for k, v in registry.gold_rates.items():
            if any(w in norm for w in k.split() if len(w) > 3):
                return v
        if "swarna loans" in registry.gold_rates:
            return registry.gold_rates["swarna loans"]

    mclr = registry.one_yr_mclr_pct
    if "kisan credit card" in norm and registry.agri_rates.get("kcc_upto_3lakh_pct"):
        rate = float(registry.agri_rates["kcc_upto_3lakh_pct"])
        slabs = registry.agri_rates.get("slabs", [])
        return MatchedRateData(
            min_rate_pct=rate,
            max_rate_pct=round(mclr + 2.30, 2) if mclr else None,
            rate_type="Floating / GoI Subvention",
            spread_pct="7.00% fixed (subvented <=3L); 1-Yr MCLR + 1.40%–2.30%",
            benchmark=f"GoI Subvention / 1-Year MCLR ({mclr}%)" if mclr else "GoI Subvention / 1-Year MCLR",
            effective_date=registry.agri_rates.get("effective_date") or registry.mclr_effective_date,
            raw_text=f"{rate:.2f}% p.a. up to Rs. 3.00 Lakh (with GoI subvention); 1-Yr MCLR + spread above Rs. 3.00 Lakh",
            slabs=slabs,
            source_urls=[RATE_PAGE_URLS["agri_roi_pdf"]],
        )

    if "agriculture" in categories and registry.agri_rates.get("slabs"):
        min_agri = round(mclr + 1.40, 2) if mclr else None
        max_agri = round(mclr + 2.30, 2) if mclr else None
        return MatchedRateData(
            min_rate_pct=min_agri,
            max_rate_pct=max_agri,
            rate_type="Floating",
            spread_pct="+1.40% to +2.30% over 1-Yr MCLR" if mclr else "Applicable MCLR spread",
            benchmark=f"1-Year MCLR ({mclr}%)" if mclr else "1-Year MCLR",
            effective_date=registry.agri_rates.get("effective_date") or registry.mclr_effective_date,
            raw_text=(
                f"{min_agri:.2f}% – {max_agri:.2f}% p.a. (1-Yr MCLR {mclr}% + spread)"
                if (min_agri and max_agri and mclr)
                else "As per Canara Bank Agriculture & Allied ROI Schedule (1-Yr MCLR + applicable spread)"
            ),
            slabs=registry.agri_rates.get("slabs", []),
            source_urls=[RATE_PAGE_URLS["agri_roi_pdf"]],
        )

    if "business" in categories and registry.msme_summary:
        return registry.msme_summary

    return None
