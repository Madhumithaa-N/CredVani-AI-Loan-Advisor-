"""Configuration, allowlists, rate-page registries, and official seeds for Union Bank of India scraping."""

from __future__ import annotations

from typing import Dict, FrozenSet, List, Tuple

UBI_BANK_ID = "union_bank_of_india"
UBI_BANK_NAME = "Union Bank of India"
UBI_BASE_URL = "https://www.unionbankofindia.bank.in"

UBI_ALLOWED_HOSTS: FrozenSet[str] = frozenset(
    {
        "www.unionbankofindia.bank.in",
        "unionbankofindia.bank.in",
        "www.unionbankofindia.co.in",
        "unionbankofindia.co.in",
        "www.unionbankonline.co.in",
        "digital.unionbankofindia.co.in",
        "icmt.unionbankofindia.co.in",
        "www.jansamarth.in",
        "jansamarth.in",
        "www.pmvidyalaxmi.co.in",
        "pmvidyalaxmi.co.in",
        "www.udyamimitra.in",
    }
)

UBI_ALLOWED_SUFFIXES: Tuple[str, ...] = (
    ".unionbankofindia.bank.in",
    ".unionbankofindia.co.in",
)

UBI_CANONICAL_HOSTS: Dict[str, str] = {
    "unionbankofindia.bank.in": "www.unionbankofindia.bank.in",
    "unionbankofindia.co.in": "www.unionbankofindia.bank.in",
    "www.unionbankofindia.co.in": "www.unionbankofindia.bank.in",
}

UBI_CANONICAL_PATH_ALIASES: Dict[str, str] = {
    "/english/home.aspx": "/en/home",
    "/english/": "/en/home",
    "/en": "/en/home",
}

UBI_ROBOTS_URLS: Tuple[str, ...] = (
    "https://www.unionbankofindia.bank.in/robots.txt",
)

UBI_SITEMAP_URLS: Tuple[str, ...] = (
    "https://www.unionbankofindia.bank.in/sitemap.xml",
)

UBI_DISCOVERY_INDEX_URLS: Tuple[str, ...] = (
    "https://www.unionbankofindia.bank.in/en/home",
    "https://www.unionbankofindia.bank.in/en/details/personal-loans",
    "https://www.unionbankofindia.bank.in/en/details/home-loans",
    "https://www.unionbankofindia.bank.in/en/details/education-loans",
    "https://www.unionbankofindia.bank.in/en/details/vehicle-loans",
    "https://www.unionbankofindia.bank.in/en/details/gold-loans",
    "https://www.unionbankofindia.bank.in/en/details/msme-loans",
    "https://www.unionbankofindia.bank.in/en/details/agriculture-loans",
)

UBI_RATE_PAGE_URLS: Dict[str, str] = {
    "benchmark_rates": "https://www.unionbankofindia.bank.in/en/details/mclr-and-eblr",
    "retail_rates": "https://www.unionbankofindia.bank.in/en/details/rate-of-interest",
    "service_charges": "https://www.unionbankofindia.bank.in/en/details/service-charges",
    "gold_loan_rates": "https://www.unionbankofindia.bank.in/en/details/gold-loan-interest-rates",
    "msme_rates": "https://www.unionbankofindia.bank.in/en/details/msme-interest-rates",
}

UBI_SUBPAGE_SUFFIXES: Tuple[str, ...] = (
    "/interest-rates",
    "/interest-rate",
    "/service-charges",
    "/fees-and-charges",
    "/processing-fees",
    "/eligibility",
    "/documents",
    "/documentation",
    "/how-to-apply",
)

UBI_BOILERPLATE_PATTERNS: Tuple[str, ...] = (
    "/hi/",
    "/hindi/",
    "/mr/",
    "/gu/",
    "/ta/",
    "/te/",
    "/kn/",
    "/ml/",
    "/bn/",
    "/pa/",
    "/or/",
    "/blog/",
    "/news/",
    "/press-release",
    "/tenders",
    "/careers",
    "/about-us",
    "/shareholder",
    "/investor",
    "/cyber-security",
    "/vigilance",
    "/grievance",
    "/locate-us",
    "/branch-locator",
    "/atm-locator",
    "calculator",
    "download-forms",
    "/faq",
)

UBI_SEO_CLONE_PATTERNS: Tuple[str, ...] = (
    "-calculator",
    "-emi",
    "compare-",
)

UBI_CATEGORY_HUB_PATHS: FrozenSet[str] = frozenset(
    {
        "",
        "/",
        "/en",
        "/en/home",
        "/en/details/personal-loans",
        "/en/details/home-loans",
        "/en/details/education-loans",
        "/en/details/vehicle-loans",
        "/en/details/gold-loans",
        "/en/details/msme-loans",
        "/en/details/agriculture-loans",
    }
)

UBI_NON_APPLY_PATHS: Tuple[str, ...] = (
    "/locate-us",
    "/branch-locator",
    "/atm-locator",
    "/contact-us",
    "/support",
    "/careers",
    "/privacy-policy",
    "/disclaimer",
    "/grievance",
    "/tenders",
    "/download-forms",
    "/vigilance",
)

UBI_TAB_ALIASES: Dict[str, str] = {
    "overview": "purpose",
    "about": "purpose",
    "purpose": "purpose",
    "objective": "purpose",
    "features": "features",
    "key features": "features",
    "highlights": "features",
    "benefits": "benefits",
    "advantage": "benefits",
    "subsidy": "benefits",
    "subvention": "benefits",
    "concession": "benefits",
    "government": "benefits",
    "tax benefit": "benefits",
    "eligibility": "eligibility",
    "who can apply": "eligibility",
    "criteria": "eligibility",
    "target group": "eligibility",
    "target customer": "eligibility",
    "document": "documents",
    "kyc": "documents",
    "paperwork": "documents",
    "interest rate": "interest_rates",
    "rate of interest": "interest_rates",
    "roi": "interest_rates",
    "eblr": "interest_rates",
    "mclr": "interest_rates",
    "benchmark": "interest_rates",
    "processing fee": "fees",
    "service charge": "fees",
    "fee": "fees",
    "charge": "fees",
    "penalty": "fees",
    "tenure": "repayment",
    "repayment": "repayment",
    "moratorium": "repayment",
    "holiday period": "repayment",
    "prepayment": "repayment",
    "foreclosure": "repayment",
    "quantum": "quantum",
    "loan amount": "quantum",
    "limit": "quantum",
    "margin": "quantum",
    "collateral": "collateral",
    "security": "collateral",
    "guarantor": "collateral",
    "how to apply": "apply_online",
    "application process": "apply_online",
    "apply online": "apply_online",
    "terms": "terms",
    "faq": "faqs",
}

UBI_NOISE_PATTERNS: Tuple[str, ...] = (
    r"^home\s*[>/]\s*",
    r"^skip to main",
    r"^read more$",
    r"^know more$",
    r"^learn more$",
    r"^apply now$",
    r"^check eligibility$",
    r"^calculate emi$",
    r"^view all$",
    r"^close$",
    r"^next$",
    r"^previous$",
    r"^submit$",
    r"^reset$",
    r"^\s*©",
    r"copyright\s+union\s+bank",
    r"all rights reserved",
    r"toll[\s-]?free",
    r"cookies?\s+policy",
    r"terms\s*&\s*conditions\s+apply\s*\.?$",
)

# Official Union Bank of India product seed URLs across CredVaniAI categories.
# Supplemented at runtime via sitemap.xml and navigation/pagination discovery.
UBI_CURATED_SEEDS: List[Tuple[str, List[str]]] = [
    # --- HOME LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-home", ["home"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-awas", ["home"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-home-smart-save", ["home"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-home-top-up", ["home"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-ashiyana", ["home", "personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/pradhan-mantri-awas-yojana", ["home"]),

    # --- PERSONAL LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-personal", ["personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-personal-salaried", ["personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-personal-non-salaried", ["personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-digital-personal-loan", ["personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-personal-women-professionals", ["personal", "women"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-personal-pensioners", ["personal"]),

    # --- EDUCATION LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-education", ["education"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-digital-education-loan", ["education"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-education-premier-institutions", ["education"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-education-abroad", ["education"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-skill-loan", ["education"]),

    # --- VEHICLE LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-miles", ["vehicle"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-green-miles", ["vehicle"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-digital-vehicle-loan", ["vehicle"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-two-wheeler-loan", ["vehicle"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-used-car-loan", ["vehicle"]),

    # --- GOLD LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-swarna-shakti", ["gold"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-krishi-kamdhenu-gold-loan", ["gold", "agriculture"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-msme-gold-loan-plus", ["gold", "business"]),

    # --- LOAN AGAINST PROPERTY / MORTGAGE LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-mortgage", ["lap"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-mortgage-plus", ["lap"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-reverse-mortgage", ["lap"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-mortgage-sod", ["lap", "credit_line"]),

    # --- BUSINESS / MSME LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-msme-suvidha", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-yuva-shakti", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-contractor-scheme", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/pradhan-mantri-mudra-yojana", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/pmegp", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/cgtmse", ["business"]),
    ("https://www.unionbankofindia.bank.in/en/details/stand-up-india", ["business", "women"]),

    # --- AGRICULTURE / KCC LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/kisan-credit-card", ["agriculture"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-kisan-pushpak", ["agriculture", "vehicle"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-dairy-scheme", ["agriculture"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-shg-finance", ["agriculture", "women"]),

    # --- WOMEN-FOCUSED LOANS ---
    ("https://www.unionbankofindia.bank.in/en/details/union-nari-shakti", ["women", "business"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-nari-shakti-stp", ["women", "business"]),

    # --- CREDIT LINES / OVERDRAFT ---
    ("https://www.unionbankofindia.bank.in/en/details/union-overdraft-against-deposits", ["credit_line", "personal"]),
    ("https://www.unionbankofindia.bank.in/en/details/union-loan-against-securities", ["credit_line", "personal"]),
]
