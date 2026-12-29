"""Strict normalization and zero-fabrication extractors for Indian loan disclosures."""

from __future__ import annotations

import hashlib
import re
from typing import Dict, List, Optional, Tuple

from .models import (
    AgeLimits,
    CategoryAgeCondition,
    IncomeLimits,
    InterestRateInfo,
    LoanAmountInfo,
    LoanProduct,
    RepaymentTenureInfo,
)

# --- Text hygiene ---

_WS_RE = re.compile(r"\s+")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def clean_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return _WS_RE.sub(" ", value.replace("\xa0", " ").replace("\u200b", "")).strip()


def normalize_name_key(name: str) -> str:
    s = clean_text(name).lower()
    s = re.sub(r"\biob\b", "", s)
    s = _NON_ALNUM_RE.sub(" ", s).strip()
    return s


def make_product_id(slug_or_url: str, loan_name: str) -> str:
    digest = hashlib.sha1(f"{slug_or_url}|{loan_name.lower()}".encode("utf-8")).hexdigest()[:10]
    base = _NON_ALNUM_RE.sub("-", slug_or_url.lower()).strip("-")[:36]
    return f"iob-{base}-{digest}" if base else f"iob-{digest}"


def dedup_list(items: List[str], max_items: int = 25, min_len: int = 3) -> List[str]:
    seen = set()
    out: List[str] = []
    for raw in items:
        s = clean_text(raw)
        if len(s) < min_len:
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= max_items:
            break
    return out


# --- Currency / Loan Amount normalization (INR) ---

_UNIT_MULT = {
    "crore": 10_000_000.0,
    "crores": 10_000_000.0,
    "cr": 10_000_000.0,
    "crs": 10_000_000.0,
    "lakh": 100_000.0,
    "lakhs": 100_000.0,
    "lac": 100_000.0,
    "lacs": 100_000.0,
    "l": 100_000.0,
    "thousand": 1_000.0,
    "thousands": 1_000.0,
    "k": 1_000.0,
}

_AMOUNT_TOKEN_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|thousands?|k|l)?\b",
    re.IGNORECASE,
)

_UNIT_ONLY_RE = re.compile(
    r"\b([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?)\b",
    re.IGNORECASE,
)

_NO_UPPER_LIMIT_RE = re.compile(
    r"\b(?:no\s+(?:upper\s+)?(?:limit|ceiling|cap)|without\s+(?:any\s+)?ceiling|need[\s-]?based\s+(?:with\s+)?no\s+ceiling)\b",
    re.IGNORECASE,
)


def _to_inr(num_str: str, unit_str: Optional[str]) -> Optional[float]:
    try:
        val = float(num_str.replace(",", ""))
    except ValueError:
        return None
    if val <= 0:
        return None
    if unit_str:
        mult = _UNIT_MULT.get(unit_str.lower(), 1.0)
        val *= mult
    # Guard against tiny non-monetary artefacts unless explicitly suffixed
    if val < 500 and not unit_str:
        return None
    return round(val, 2)


def extract_amounts_from_text(text: str) -> List[float]:
    amounts: List[float] = []
    seen = set()
    for m in _AMOUNT_TOKEN_RE.finditer(text):
        val = _to_inr(m.group(1), m.group(2))
        if val is not None and 500 <= val <= 10_000_000_000 and val not in seen:
            seen.add(val)
            amounts.append(val)
    for m in _UNIT_ONLY_RE.finditer(text):
        val = _to_inr(m.group(1), m.group(2))
        if val is not None and 10_000 <= val <= 10_000_000_000 and val not in seen:
            seen.add(val)
            amounts.append(val)
    return amounts


def parse_loan_amount(snippets: List[str]) -> LoanAmountInfo:
    if not snippets:
        return LoanAmountInfo()

    joined = " | ".join(dedup_list(snippets, max_items=10))
    no_upper = bool(_NO_UPPER_LIMIT_RE.search(joined))

    min_candidates: List[float] = []
    max_candidates: List[float] = []
    all_amounts: List[float] = []

    for snip in snippets:
        low = snip.lower()
        # Skip unrelated income / net-worth / processing fee lines
        if any(k in low for k in ("processing fee", "processing charge", "monthly salary", "annual income", "take home", "stamp duty", "penalty", "penal")):
            continue

        # Explicit "from X to Y" or "between X and Y"
        m_range = re.search(
            r"(?:from|between|min(?:imum)?)\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|thousands?|k|l)?\s*(?:to|and|-|–)\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|thousands?|k|l)?",
            snip,
            re.IGNORECASE,
        )
        if m_range:
            u1 = m_range.group(2) or m_range.group(4)
            u2 = m_range.group(4) or m_range.group(2)
            v1 = _to_inr(m_range.group(1), u1)
            v2 = _to_inr(m_range.group(3), u2)
            if v1 and v2 and v1 <= v2:
                min_candidates.append(v1)
                max_candidates.append(v2)
                continue

        # Explicit minimum
        for m in re.finditer(
            r"(?:min(?:imum)?|starts?\s+(?:at|from))\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|thousands?|k|l)?",
            snip,
            re.IGNORECASE,
        ):
            v = _to_inr(m.group(1), m.group(2))
            if v:
                min_candidates.append(v)

        # Explicit maximum / up to
        for m in re.finditer(
            r"(?:max(?:imum)?|up\s*to|upto|ceiling(?:\s+of)?)\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(crores?|crs?|lakhs?|lacs?|thousands?|k|l)?",
            snip,
            re.IGNORECASE,
        ):
            v = _to_inr(m.group(1), m.group(2))
            if v:
                max_candidates.append(v)

        all_amounts.extend(extract_amounts_from_text(snip))

    min_amt = min(min_candidates) if min_candidates else None
    max_amt = max(max_candidates) if max_candidates else None

    if max_amt is None and not no_upper and all_amounts:
        # Only use fallback max if snippet explicitly discusses quantum/limit
        quantum_text = " ".join(s for s in snippets if any(k in s.lower() for k in ("quantum", "loan amount", "limit", "amount of loan", "finance up")))
        q_amts = extract_amounts_from_text(quantum_text)
        if q_amts:
            max_amt = max(q_amts)

    if min_amt is not None and max_amt is not None and min_amt > max_amt:
        # Keep safer max when range extraction picked conflicting tiers
        min_amt = None

    margin = None
    for snip in snippets:
        m_margin = re.search(r"(margin[^.;|]{0,120})", snip, re.IGNORECASE)
        if m_margin:
            margin = clean_text(m_margin.group(1))[:220]
            break

    multiplier = None
    for snip in snippets:
        m_mult = re.search(r"(\d+\s*times?\s+(?:of\s+)?(?:gross|net|monthly|annual)[^.;|]{0,80})", snip, re.IGNORECASE)
        if m_mult:
            multiplier = clean_text(m_mult.group(1))[:180]
            break

    return LoanAmountInfo(
        min_amount_inr=min_amt,
        max_amount_inr=max_amt,
        no_upper_limit=True if no_upper else None,
        income_based_multiplier=multiplier,
        margin_requirement=margin,
        raw_text=joined[:600] if joined else None,
    )


# --- Tenure normalization (months) ---

def _to_months(value: float, unit: str) -> Optional[int]:
    u = unit.lower()
    if u.startswith("y"):
        months = int(round(value * 12))
    elif u.startswith("m"):
        months = int(round(value))
    elif u.startswith("d"):
        months = max(1, int(round(value / 30)))
    else:
        return None
    if 1 <= months <= 600:
        return months
    return None


def parse_repayment_tenure(snippets: List[str]) -> RepaymentTenureInfo:
    if not snippets:
        return RepaymentTenureInfo()

    joined = " | ".join(dedup_list(snippets, max_items=10))
    min_months_c: List[int] = []
    max_months_c: List[int] = []

    for snip in snippets:
        low = snip.lower()
        # Skip age/experience/moratorium lines when pulling tenure
        if any(k in low for k in ("age", "years of service", "years of experience", "minimum service", "standing of", "old flat", "old house", "vintage")):
            continue

        # Explicit range e.g. "12 months to 84 months" or "5 to 30 years"
        for m in re.finditer(
            r"(\d{1,3}(?:\.\d+)?)\s*(years?|yrs?|months?|mos?)?\s*(?:to|-|–)\s*(\d{1,3}(?:\.\d+)?)\s*(years?|yrs?|months?|mos?)\b",
            snip,
            re.IGNORECASE,
        ):
            u2 = m.group(4)
            u1 = m.group(2) or u2
            m1 = _to_months(float(m.group(1)), u1)
            m2 = _to_months(float(m.group(3)), u2)
            if m1 and m2 and m1 <= m2:
                # Filter out short moratorium ranges unless repayment mentioned
                if "moratorium" not in low and "holiday" not in low:
                    min_months_c.append(m1)
                    max_months_c.append(m2)

        # Max / up to
        if "moratorium" not in low and "holiday" not in low:
            for m in re.finditer(
                r"(?:max(?:imum)?|up\s*to|upto|period\s+(?:of|is))\s*[:\-]?\s*(\d{1,3}(?:\.\d+)?)\s*(years?|yrs?|months?|mos?)\b",
                snip,
                re.IGNORECASE,
            ):
                mm = _to_months(float(m.group(1)), m.group(2))
                if mm:
                    max_months_c.append(mm)

            for m in re.finditer(
                r"(?:min(?:imum)?)\s*[:\-]?\s*(\d{1,3}(?:\.\d+)?)\s*(years?|yrs?|months?|mos?)\b",
                snip,
                re.IGNORECASE,
            ):
                mm = _to_months(float(m.group(1)), m.group(2))
                if mm:
                    min_months_c.append(mm)

    min_m = min(min_months_c) if min_months_c else None
    max_m = max(max_months_c) if max_months_c else None
    if min_m and max_m and min_m > max_m:
        min_m = None

    moratorium = None
    repayment_freq = None
    repayment_opts = None
    prepayment = None
    foreclosure = None

    for snip in snippets:
        low = snip.lower()
        if moratorium is None and ("moratorium" in low or "holiday period" in low):
            moratorium = clean_text(snip)[:300]
        if repayment_freq is None:
            if re.search(r"\bemi\b", low) or "equated monthly" in low:
                repayment_freq = "Monthly (EMI)"
            elif "bullet" in low:
                repayment_freq = "Bullet repayment"
            elif "half-yearly" in low or "half yearly" in low:
                repayment_freq = "Half-yearly"
            elif "quarterly" in low:
                repayment_freq = "Quarterly"
            elif "monthly" in low:
                repayment_freq = "Monthly"
        if repayment_opts is None and (re.search(r"\bemi\b", low) or any(k in low for k in ("installment", "instalment", "overdraft", "bullet", "step-up", "revolving", "running facility"))):
            repayment_opts = clean_text(snip)[:280]
        if prepayment is None and ("prepay" in low or "pre-pay" in low or "pre payment" in low):
            prepayment = clean_text(snip)[:300]
        if foreclosure is None and ("foreclos" in low or "pre-clos" in low or "preclos" in low or "early closure" in low):
            foreclosure = clean_text(snip)[:300]

    return RepaymentTenureInfo(
        min_months=min_m,
        max_months=max_m,
        moratorium_period=moratorium,
        repayment_frequency=repayment_freq,
        repayment_options=repayment_opts,
        prepayment_rules=prepayment,
        foreclosure_charges=foreclosure,
        raw_text=joined[:550] if joined else None,
    )


# --- Interest rate normalization ---

_PCT_RE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")


def detect_benchmark(text: str) -> Optional[str]:
    low = text.lower()
    if "rllr" in low or "repo linked" in low or "repo-linked" in low:
        return "RLLR"
    if "eblr" in low:
        return "EBLR"
    if "mclr" in low:
        return "MCLR"
    if "base rate" in low:
        return "Base Rate"
    if "repo rate" in low:
        return "Repo Rate"
    if "bplr" in low:
        return "BPLR"
    return None


def parse_interest_rate_text(snippets: List[str], benchmarks: Dict[str, Optional[float]] | None = None) -> InterestRateInfo:
    if not snippets:
        return InterestRateInfo()

    joined = " | ".join(dedup_list(snippets, max_items=10))
    low = joined.lower()
    rates: List[float] = []
    spreads: List[str] = []

    for snip in snippets:
        s_low = snip.lower()
        # Ignore LTV, margin, fee, age, CIBIL, or subsidy/subvention lines
        if any(k in s_low for k in ("ltv", "margin", "processing fee", "stamp duty", "take home", "gst", "cashback", "subsidy", "subvention", "concessional")):
            continue

        # Match "RLLR + 0.80%" or "RLLR - 0.55%" or "1 Year MCLR + 0.05%"
        for m in re.finditer(r"((?:rllr|eblr|1\s*y(?:ea)?r\s*mclr|one\s*year\s*mclr|mclr|base\s*rate)\s*([+-])\s*(\d{1,2}(?:\.\d{1,2})?)\s*%?)", snip, re.IGNORECASE):
            spread_txt = clean_text(m.group(1))
            spreads.append(spread_txt)
            sign = 1.0 if m.group(2) == "+" else -1.0
            delta = float(m.group(3))
            if benchmarks:
                token = m.group(1).lower()
                base_val = None
                if "rllr" in token:
                    base_val = benchmarks.get("rllr_pct")
                elif "mclr" in token:
                    base_val = benchmarks.get("mclr_1yr_pct")
                elif "base" in token:
                    base_val = benchmarks.get("base_rate_pct")
                if base_val is not None:
                    computed = round(base_val + sign * delta, 2)
                    if 1.0 <= computed <= 45.0:
                        rates.append(computed)

        # Direct percentages explicitly tied to interest/ROI/p.a.
        if any(k in s_low for k in ("interest", "roi", "p.a", "per annum", "rate of", "rllr", "mclr", "eblr", "floating", "fixed")):
            for m in _PCT_RE.finditer(snip):
                val = float(m.group(1))
                # Skip tiny spread-only numbers right after +/-
                start = max(0, m.start() - 4)
                prefix = snip[start:m.start()]
                if "+" in prefix or "-" in prefix:
                    continue
                if 3.0 <= val <= 42.0:
                    rates.append(round(val, 2))

    benchmark = detect_benchmark(joined)
    bench_rate = None
    if benchmarks and benchmark:
        if benchmark == "RLLR":
            bench_rate = benchmarks.get("rllr_pct")
        elif benchmark == "MCLR":
            bench_rate = benchmarks.get("mclr_1yr_pct")
        elif benchmark == "Base Rate":
            bench_rate = benchmarks.get("base_rate_pct")
        elif benchmark == "Repo Rate":
            bench_rate = benchmarks.get("repo_rate_pct")

    rate_type = None
    if "fixed" in low and "floating" in low:
        rate_type = "Fixed / Floating"
    elif "fixed" in low:
        rate_type = "Fixed"
    elif "floating" in low or benchmark in ("RLLR", "EBLR", "MCLR", "Repo Rate"):
        rate_type = "Floating"

    women_concession = None
    m_wc = re.search(r"women[^.;|]{0,60}?(\d(?:\.\d{1,2})?)\s*%\s*(?:concession|rebate|less|discount|lower)", joined, re.IGNORECASE)
    if m_wc:
        women_concession = float(m_wc.group(1))

    concessions = [
        clean_text(s)[:220]
        for s in snippets
        if any(k in s.lower() for k in ("concession", "rebate", "discount", "women borrower"))
    ][:4]

    return InterestRateInfo(
        min_rate_pct=min(rates) if rates else None,
        max_rate_pct=max(rates) if rates else None,
        rate_type=rate_type,
        benchmark=benchmark,
        benchmark_rate_pct=bench_rate,
        spread_pct=" | ".join(dedup_list(spreads, max_items=4)) if spreads else None,
        women_concession_pct=women_concession,
        category_concessions=dedup_list(concessions, max_items=4),
        raw_text=joined[:500] if joined else None,
    )


# --- Age limits ---

def parse_age_limits(snippets: List[str], source_url: Optional[str]) -> AgeLimits:
    age_lines = [s for s in snippets if "age" in s.lower() or "attaining" in s.lower() or "years of age" in s.lower() or "senior citizen" in s.lower()]
    if not age_lines:
        return AgeLimits(data_status="not_disclosed", source_url=source_url)

    min_ages: List[int] = []
    max_ages: List[int] = []
    maturity_ages: List[int] = []
    conditions: List[CategoryAgeCondition] = []

    for line in age_lines:
        low = line.lower()
        # Skip property/building age lines ("age of the old flat should not exceed 25 years")
        if any(k in low for k in ("flat", "house", "building", "vehicle", "property", "car", "asset")):
            continue

        # "18 to 60 years" / "21-65 years"
        for m in re.finditer(r"(\d{2})\s*(?:to|-|–)\s*(\d{2})\s*(?:years|yrs)", line, re.IGNORECASE):
            a1, a2 = int(m.group(1)), int(m.group(2))
            if 15 <= a1 <= 85 and 18 <= a2 <= 95 and a1 < a2:
                min_ages.append(a1)
                max_ages.append(a2)

        for m in re.finditer(r"(?:min(?:imum)?\s*age|not\s+less\s+than)\s*(?:is|of|:)?\s*(\d{2})\s*(?:years|yrs)?", line, re.IGNORECASE):
            a = int(m.group(1))
            if 15 <= a <= 80:
                min_ages.append(a)

        for m in re.finditer(r"(?:max(?:imum)?\s*age|not\s+(?:more|exceed|above)\s*(?:than)?)\s*(?:at\s+the\s+time\s+of\s+availing[^0-9]{0,20})?(?:is|of|:)?\s*(\d{2})\s*(?:years|yrs)?", line, re.IGNORECASE):
            a = int(m.group(1))
            if 25 <= a <= 95:
                max_ages.append(a)

        for m in re.finditer(r"(?:liquidated|repaid|closed|settled)\s+(?:before|by|on\s+or\s+before)[^0-9]{0,30}(\d{2})\s*(?:years|yrs)", line, re.IGNORECASE):
            a = int(m.group(1))
            if 45 <= a <= 100:
                maturity_ages.append(a)

        if any(k in low for k in ("legal heir", "pensioner", "non-pensioner", "salaried", "self-employed", "woman", "women", "girl", "retired")):
            if min_ages or max_ages or maturity_ages:
                cond_txt = clean_text(line)[:260]
                if not any(c.condition_text == cond_txt for c in conditions):
                    conditions.append(
                        CategoryAgeCondition(
                            applicant_category="Conditional Applicant",
                            min_age_years=min_ages[-1] if min_ages else None,
                            max_age_years=max_ages[-1] if max_ages else None,
                            age_at_loan_maturity=maturity_ages[-1] if maturity_ages else None,
                            condition_text=cond_txt,
                        )
                    )

    if not min_ages and not max_ages and not maturity_ages and not conditions:
        return AgeLimits(data_status="not_disclosed", source_url=source_url)

    return AgeLimits(
        min_age_years=min(min_ages) if min_ages else None,
        max_age_years=max(max_ages) if max_ages else None,
        age_at_loan_maturity=max(maturity_ages) if maturity_ages else None,
        category_age_conditions=conditions[:5],
        raw_text=" | ".join(dedup_list(age_lines, max_items=4))[:450],
        data_status="verified",
        source_url=source_url,
    )


# --- Income limits ---

def parse_income_limits(snippets: List[str]) -> IncomeLimits:
    income_lines = [
        s for s in snippets
        if any(k in s.lower() for k in ("income", "salary", "take home", "take-home", "turnover", "pension", "net annual"))
    ]
    if not income_lines:
        return IncomeLimits()

    monthly_vals: List[float] = []
    annual_min_vals: List[float] = []
    annual_max_vals: List[float] = []

    for line in income_lines:
        low = line.lower()
        amts = extract_amounts_from_text(line)
        if not amts:
            continue
        if "month" in low or "per month" in low or "p.m" in low:
            monthly_vals.extend([a for a in amts if 1_000 <= a <= 5_000_000])
        elif "annual" in low or "per annum" in low or "p.a" in low or "year" in low:
            if any(k in low for k in ("not exceed", "upto", "up to", "maximum", "less than")):
                annual_max_vals.extend([a for a in amts if 10_000 <= a <= 500_000_000])
            else:
                annual_min_vals.extend([a for a in amts if 10_000 <= a <= 500_000_000])

    return IncomeLimits(
        min_monthly_income_inr=min(monthly_vals) if monthly_vals else None,
        min_annual_income_inr=min(annual_min_vals) if annual_min_vals else None,
        max_annual_income_inr=max(annual_max_vals) if annual_max_vals else None,
        raw_text=" | ".join(dedup_list(income_lines, max_items=4))[:400],
    )


# --- Credit score & employment ---

def extract_credit_score(snippets: List[str]) -> Optional[str]:
    for s in snippets:
        low = s.lower()
        if any(k in low for k in ("cibil", "credit score", "cic score", "cic-", "equifax", "experian", "crif")):
            return clean_text(s)[:240]
    return None


def extract_employment_types(snippets: List[str]) -> List[str]:
    joined = " ".join(snippets).lower()
    found: List[str] = []
    checks = [
        ("Salaried", ("salaried", "employees in government", "confirmed in service", "salary slip")),
        ("Self-Employed", ("self-employed", "self employed", "businessmen", "businessman", "traders", "entrepreneurs")),
        ("Professionals", ("professional", "doctors", "chartered accountant", "architect", "engineer")),
        ("Pensioners", ("pensioner", "retired employee")),
        ("Farmers / Agriculturists", ("farmer", "agriculturist", "cultivator", "kisan", "agri")),
        ("Students", ("student", "pursuing higher education", "girl student")),
        ("MSME / Enterprises", ("msme", "micro", "small enterprise", "medium enterprise", "manufacturing", "service unit")),
        ("SHG / JLG / Women Groups", ("shg", "self help group", "joint liability", "jlg", "women group")),
        ("NRI / PIO", ("nri", "pio", "oci", "non-resident")),
    ]
    for label, keywords in checks:
        if any(k in joined for k in keywords):
            found.append(label)
    return found


def extract_experience_requirement(snippets: List[str]) -> Optional[str]:
    for s in snippets:
        low = s.lower()
        if any(k in low for k in ("minimum period of", "years service", "years of service", "years experience", "years of activity", "standing of", "confirmed in service", "vintage")):
            return clean_text(s)[:260]
    return None


# --- Effective / Last updated date ---

_DATE_PATTERNS = (
    re.compile(r"page\s+last\s+updated\s*(?:\(date\))?\s*[:|\-\s]{1,8}([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", re.IGNORECASE),
    re.compile(r"page\s+last\s+updated\s*(?:\(date\))?\s*[:|\-\s]{1,8}(\d{1,2}[./-]\d{1,2}[./-]\d{4})", re.IGNORECASE),
    re.compile(r"(?:last\s+updated(?:\s*\(date\))?|revised\s+.*?w\.e\.f\.?|effective\s+(?:from|date)|w\.e\.f\.?)\s*[:|\-\s]{1,8}([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", re.IGNORECASE),
    re.compile(r"(?:last\s+updated(?:\s*\(date\))?|revised\s+.*?w\.e\.f\.?|effective\s+(?:from|date)|w\.e\.f\.?)\s*[:|\-\s]{1,8}(\d{1,2}[./-]\d{1,2}[./-]\d{4})", re.IGNORECASE),
)


def extract_last_updated_date(text: str) -> Optional[str]:
    for pat in _DATE_PATTERNS:
        m = pat.search(text)
        if m:
            return clean_text(m.group(1))
    return None


# --- Category classification ---

def classify_categories(url: str, title: str, text: str, seed_category: Optional[str] = None) -> Tuple[str, List[str]]:
    u = url.lower()
    t = title.lower()
    hay = f"{u} {t}"
    tags: List[str] = []

    if any(k in hay for k in ("mahila", "sthree", "shakthi", "pink-wheel", "women", "swarna-lakshmi", "girl student")):
        tags.append("women")
    if any(k in hay for k in ("divyang", "disabilit", "differently abled", "handicap")):
        tags.append("disability")
    if any(k in hay for k in ("home", "housing", "subhagruha", "subha-gruha", "surya", "easy-plot", "home-decor", "home-advantage", "home-improvement")):
        tags.append("home")
    if any(k in hay for k in ("vidya", "education", "career-dreams", "skill-loan", "student")):
        tags.append("education")
    if any(k in hay for k in ("vehicle", "auto", "car-loan", "two-wheeler", "pink-wheel", "commercial-vehicle")):
        tags.append("vehicle")
    if any(k in hay for k in ("jewel", "gold", "swarna")):
        tags.append("gold")
    if any(k in hay for k in ("loan-against-property", "mortgage", "liquirent", "rent-receivable", "loan-against-securities")):
        tags.append("lap")
    if any(k in hay for k in ("credit-card", "m-card", "merchant-credit", "credit-line", "overdraft")):
        tags.append("credit_line")
    if any(k in hay for k in ("agri", "krishi", "bhumilakshmi", "dairy", "poultry", "matsya", "horticulture", "farm-", "harit-kranti", "warehouse-receipt", "joint-liability", "fpo", "satat", "kcc", "kisan")):
        tags.append("agriculture")
    if any(k in hay for k in ("msme", "sme", "mudra", "pmmy", "vishwakarma", "svanidhi", "pragathi", "tejas", "e-gst", "business", "contractor", "hospital-and-equipment", "chartered-accountant", "dealer-finance", "export-credit", "vendor-financing", "guarantee-plus", "credit-guarantee", "aajevika", "commercial-vehicle")):
        tags.append("business")
    if any(k in hay for k in ("personal", "consumer-durable", "pensioner", "sixty-plus")):
        tags.append("personal")

    # Add secondary women/disability tags if mentioned meaningfully in product body
    body_low = text[:3000].lower()
    if "women" not in tags and any(k in body_low for k in ("exclusively for women", "only for women", "women entrepreneur", "women borrower")):
        tags.append("women")
    if "disability" not in tags and any(k in body_low for k in ("persons with disabilit", "divyangjan", "differently abled")):
        tags.append("disability")

    if seed_category and seed_category != "other" and seed_category not in tags:
        tags.insert(0, seed_category)

    if not tags:
        tags = ["other"]

    # Choose primary category prioritizing the most specific scheme type
    primary = seed_category if (seed_category and seed_category != "other" and seed_category in tags) else tags[0]
    return primary, dedup_list(tags, max_items=6, min_len=2)


# --- Deduplication by (loan_name, primary_category) ---

def _completeness_score(p: LoanProduct) -> int:
    score = 0
    if p.description:
        score += 2
    if p.interest_rate.min_rate_pct is not None:
        score += 4
    if p.loan_amount.max_amount_inr is not None or p.loan_amount.no_upper_limit:
        score += 3
    if p.repayment_tenure.max_months is not None:
        score += 2
    if p.eligibility_criteria:
        score += 2
    if p.processing_fees:
        score += 2
    if p.required_documents:
        score += 2
    if p.application_info.official_application_url:
        score += 1
    score += min(len(p.source_urls), 3)
    return score


def deduplicate_products(products: List[LoanProduct]) -> Tuple[List[LoanProduct], int]:
    """Deduplicate products using normalized (product_name, primary_category) while merging richer fields."""
    buckets: Dict[Tuple[str, str], LoanProduct] = {}
    merged_count = 0

    for item in products:
        key = (normalize_name_key(item.loan_name), item.primary_category)
        if key not in buckets:
            buckets[key] = item
            continue

        merged_count += 1
        existing = buckets[key]
        primary, secondary = (item, existing) if _completeness_score(item) > _completeness_score(existing) else (existing, item)

        # Merge unique URLs, tags, lists, and fill nulls from secondary
        primary.category_tags = dedup_list(primary.category_tags + secondary.category_tags, max_items=6, min_len=2)
        primary.source_urls = dedup_list(primary.source_urls + secondary.source_urls, max_items=10)
        primary.source_pdfs = dedup_list(primary.source_pdfs + secondary.source_pdfs, max_items=10)
        primary.application_links = dedup_list(primary.application_links + secondary.application_links, max_items=10)
        primary.eligibility_criteria = dedup_list(primary.eligibility_criteria + secondary.eligibility_criteria, max_items=20)
        primary.required_documents = dedup_list(primary.required_documents + secondary.required_documents, max_items=20)
        primary.special_benefits = dedup_list(primary.special_benefits + secondary.special_benefits, max_items=16)
        primary.target_customers = dedup_list(primary.target_customers + secondary.target_customers, max_items=10)

        if not primary.description and secondary.description:
            primary.description = secondary.description
        if not primary.loan_purpose and secondary.loan_purpose:
            primary.loan_purpose = secondary.loan_purpose
        if not primary.processing_fees and secondary.processing_fees:
            primary.processing_fees = secondary.processing_fees
        if primary.interest_rate.min_rate_pct is None and secondary.interest_rate.min_rate_pct is not None:
            primary.interest_rate = secondary.interest_rate
        if primary.loan_amount.max_amount_inr is None and secondary.loan_amount.max_amount_inr is not None:
            primary.loan_amount = secondary.loan_amount
        if primary.repayment_tenure.max_months is None and secondary.repayment_tenure.max_months is not None:
            primary.repayment_tenure = secondary.repayment_tenure
        if not primary.last_updated_date and secondary.last_updated_date:
            primary.last_updated_date = secondary.last_updated_date

        buckets[key] = primary

    return list(buckets.values()), merged_count
