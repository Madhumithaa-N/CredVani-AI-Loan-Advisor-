"""Canonical registry of all 8 supported Indian banks and 11 loan categories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class BankSpec:
    bank_code: str
    bank_name: str
    snapshot_filename: str
    report_filename: Optional[str]
    errors_filename: Optional[str]
    official_hosts: Tuple[str, ...]
    aliases: Tuple[str, ...]
    notes: str = ""


BANK_REGISTRY: Tuple[BankSpec, ...] = (
    BankSpec(
        bank_code="axis",
        bank_name="Axis Bank",
        snapshot_filename="axis_loans.json",
        report_filename=None,
        errors_filename="axis_scrape_errors.json",
        official_hosts=("www.axisbank.com", "axisbank.com", "www.axis.bank.in", "axis.bank.in"),
        aliases=("axis", "axis bank"),
    ),
    BankSpec(
        bank_code="canarabank",
        bank_name="Canara Bank",
        snapshot_filename="canarabank_loans.json",
        report_filename=None,
        errors_filename=None,
        official_hosts=("www.canarabank.com", "canarabank.com", "www.canarabank.bank.in", "canarabank.bank.in"),
        aliases=("canara", "canara bank", "canarabank"),
    ),
    BankSpec(
        bank_code="hdfc",
        bank_name="HDFC Bank",
        snapshot_filename="hdfc_loans.json",
        report_filename="hdfc_loans_report.md",
        errors_filename="hdfc_scrape_errors.json",
        official_hosts=("www.hdfcbank.com", "hdfcbank.com", "homeloans.hdfc.com", "homeloans.hdfc.bank.in", "www.hdfc.bank.in", "hdfc.bank.in"),
        aliases=("hdfc", "hdfc bank", "hdfc home loans"),
    ),
    BankSpec(
        bank_code="icici",
        bank_name="ICICI Bank",
        snapshot_filename="icici_loans.json",
        report_filename=None,
        errors_filename=None,
        official_hosts=("www.icicibank.com", "icicibank.com", "www.icici.bank.in", "icici.bank.in"),
        aliases=("icici", "icici bank"),
    ),
    BankSpec(
        bank_code="iob",
        bank_name="Indian Overseas Bank",
        snapshot_filename="iob_bank.json",
        report_filename="iob_bank_report.md",
        errors_filename="iob_bank_scrape_errors.json",
        official_hosts=("www.iob.in", "iob.in", "www.iob.bank.in", "iob.bank.in"),
        aliases=("iob", "indian overseas bank"),
    ),
    BankSpec(
        bank_code="ippb",
        bank_name="India Post Payments Bank (IPPB)",
        snapshot_filename="ippb_loans.json",
        report_filename="ippb_loans_report.md",
        errors_filename="ippb_scrape_errors.json",
        official_hosts=("www.ippbonline.com", "ippbonline.com", "www.ippbonline.bank.in", "ippbonline.bank.in"),
        aliases=("ippb", "india post", "india post payments bank"),
        notes="IPPB primarily operates as a referral/doorstep distribution partner for lending partners such as HDFC Bank.",
    ),
    BankSpec(
        bank_code="sbi",
        bank_name="State Bank of India",
        snapshot_filename="sbi_loans.json",
        report_filename=None,
        errors_filename=None,
        official_hosts=("sbi.co.in", "www.sbi.co.in", "homeloans.sbi", "sbi.bank.in", "www.sbi.bank.in"),
        aliases=("sbi", "state bank", "state bank of india"),
    ),
    BankSpec(
        bank_code="unionbank",
        bank_name="Union Bank of India",
        snapshot_filename="union_bank_of_india.json",
        report_filename=None,
        errors_filename="union_bank_scrape_errors.json",
        official_hosts=("www.unionbankofindia.co.in", "unionbankofindia.co.in", "www.unionbankofindia.bank.in", "unionbankofindia.bank.in"),
        aliases=("union", "union bank", "union bank of india", "ubi"),
        notes="Current scraped snapshot contains 0 product records because official portal URLs timed out during scraping.",
    ),
)

BANK_BY_CODE: Dict[str, BankSpec] = {spec.bank_code: spec for spec in BANK_REGISTRY}

ALL_OFFICIAL_HOSTS: Tuple[str, ...] = tuple(
    sorted({host.lower() for spec in BANK_REGISTRY for host in spec.official_hosts})
)

LOAN_CATEGORIES: Dict[str, str] = {
    "personal": "Personal Loans",
    "home": "Home Loans",
    "education": "Education Loans",
    "vehicle": "Vehicle Loans",
    "business": "Business / MSME Loans",
    "gold": "Gold Loans",
    "lap": "Loan Against Property",
    "credit_line": "Credit Cards / Credit Lines",
    "women": "Women-Focused Loans",
    "disability": "Loans for Persons with Disabilities",
    "agriculture": "Agriculture / KCC Loans",
}

LANGUAGE_NAMES: Dict[str, str] = {
    "en": "English",
    "kn": "Kannada (ಕನ್ನಡ)",
    "ta": "Tamil (தமிழ்)",
    "hi": "Hindi (हिन्दी)",
    "te": "Telugu (తెలుగు)",
    "ml": "Malayalam (മലയാളം)",
    "mr": "Marathi (मराठी)",
    "ur": "Urdu (اردو)",
    "bn": "Bengali (বাংলা)",
    "gu": "Gujarati (ગુજરાતી)",
    "pa": "Punjabi (ਪੰਜਾਬੀ)",
    "or": "Odia (ଓଡ଼ିଆ)",
    "as": "Assamese (অসমীয়া)",
    "kok": "Konkani (कोंकणी)",
}


def resolve_bank_code(raw: Optional[str]) -> Optional[str]:
    """Normalize bank names/aliases/codes to canonical bank_code."""
    if not raw:
        return None
    norm = raw.strip().lower()
    if norm in BANK_BY_CODE:
        return norm
    for spec in BANK_REGISTRY:
        if norm == spec.bank_name.lower() or norm in spec.aliases:
            return spec.bank_code
    for spec in BANK_REGISTRY:
        if any(alias in norm for alias in spec.aliases):
            return spec.bank_code
    return None


def resolve_category_slug(raw: Optional[str]) -> Optional[str]:
    """Normalize loan category aliases to canonical category slug."""
    if not raw:
        return None
    norm = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if norm in LOAN_CATEGORIES:
        return norm
    aliases: Dict[str, List[str]] = {
        "home": ["housing", "home_loan", "home_loans", "mortgage_home", "flat"],
        "personal": ["personal_loan", "personal_loans", "salaried", "pension"],
        "education": ["education_loan", "student", "study", "vidya"],
        "vehicle": ["auto", "car", "bike", "two_wheeler", "ev", "vehicle_loan"],
        "business": ["msme", "sme", "mudra", "cgtmse", "business_loan"],
        "gold": ["gold_loan", "jewel", "swarna"],
        "lap": ["loan_against_property", "property", "mortgage"],
        "credit_line": ["credit_card", "credit_cards", "overdraft", "od", "creditline"],
        "women": ["woman", "mahila", "stree", "nari", "stand_up_india"],
        "disability": ["divyang", "divyangjan", "nhfdc", "pwd"],
        "agriculture": ["agri", "kcc", "kisan", "crop", "farm", "tractor", "dairy"],
    }
    for slug, terms in aliases.items():
        if norm in terms:
            return slug
    return None
