"""Configuration, allowlists, rate-page registries, and curated verified seeds for Axis Bank scraping."""

from __future__ import annotations

from typing import Dict, FrozenSet, List, Tuple

AXIS_BANK_ID = "axis_bank"
AXIS_BANK_NAME = "Axis Bank"
AXIS_BASE_URL = "https://www.axis.bank.in"

AXIS_ALLOWED_HOSTS: FrozenSet[str] = frozenset(
    {
        "www.axis.bank.in",
        "axis.bank.in",
        "www.axisbank.com",
        "axisbank.com",
        "application.axis.bank.in",
        "application.axisbank.com",
        "maximus.axisbank.com",
        "digital.axisbank.com",
        "digital.axis.bank.in",
        "www.jansamarth.in",
        "jansamarth.in",
        "www.pmvidyalaxmi.co.in",
        "pmvidyalaxmi.co.in",
        "www.udyamimitra.in",
    }
)

AXIS_ALLOWED_SUFFIXES: Tuple[str, ...] = (
    ".axis.bank.in",
    ".axisbank.com",
)

AXIS_CANONICAL_HOSTS: Dict[str, str] = {
    "axis.bank.in": "www.axis.bank.in",
    "axisbank.com": "www.axis.bank.in",
    "www.axisbank.com": "www.axis.bank.in",
}

AXIS_CANONICAL_PATH_ALIASES: Dict[str, str] = {
    "/retail/loans/home-loan": "/loans/home-loan",
    "/retail/loans/personal-loan": "/loans/personal-loan",
    "/retail/loans/car-loan": "/loans/car-loan",
    "/retail/loans/gold-loan": "/loans/gold-loan",
    "/retail/loans/loan-against-property": "/loans/loan-against-property",
    "/retail/loans/education-loan": "/loans/education-loan",
    "/retail/loans": "/loans",
}

AXIS_ROBOTS_URLS: Tuple[str, ...] = (
    "https://www.axis.bank.in/robots.txt",
)

AXIS_SITEMAP_URLS: Tuple[str, ...] = (
    "https://www.axis.bank.in/sitemap.xml",
    "https://www.axis.bank.in/sitemap-english.xml",
)

AXIS_DISCOVERY_INDEX_URLS: Tuple[str, ...] = (
    "https://www.axis.bank.in/loans",
    "https://www.axis.bank.in/agri-and-rural/loans",
    "https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans",
)

AXIS_RATE_PAGE_URLS: Dict[str, str] = {
    "home_loan_rates": "https://www.axis.bank.in/loans/home-loan/interest-rates-charges",
    "personal_loan_rates": "https://www.axis.bank.in/loans/personal-loan/interest-rates-charges",
    "car_loan_rates": "https://www.axis.bank.in/loans/car-loan/interest-rates-charges",
    "used_car_loan_rates": "https://www.axis.bank.in/loans/car-loan/used-car-loan/interest-rates-charges",
    "two_wheeler_loan_rates": "https://www.axis.bank.in/loans/two-wheeler-loans/interest-rates",
    "education_loan_rates": "https://www.axis.bank.in/loans/education-loan/interest-rates-charges",
    "gold_loan_rates": "https://www.axis.bank.in/loans/gold-loan/interest-rates-charges",
    "lap_rates": "https://www.axis.bank.in/loans/loan-against-property/interest-rate-on-loans",
    "las_rates": "https://www.axis.bank.in/loans/loan-against-securities/interest-rates-charges",
}

AXIS_SUBPAGE_SUFFIXES: Tuple[str, ...] = (
    "/interest-rates-charges",
    "/interest-rate-on-loans",
    "/interest-rates",
    "/fees-and-charges",
    "/eligibility-documentations",
    "/eligibility",
    "/documents",
    "/documentation",
)

AXIS_BOILERPLATE_PATTERNS: Tuple[str, ...] = (
    "/sitefinity/",
    "/hindi/",
    "/blog/",
    "/progress-with-us/",
    "/quiz/",
    "/financial-firsts/",
    "/fraud-awareness/",
    "/offers/",
    "/about-us/",
    "/important-links/",
    "/useful-links/",
    "/download-forms/",
    "/download-e-brochures/",
    "/download-product-guide/",
    "/faq",
    "calculator",
    "branch-locator",
    "atm-locator",
    "terms-and-conditions-for-axis-bank-primus-credit-card.pdf",
)

# SEO city, salary, and loan-amount clone URLs in Axis Bank's sitemap
AXIS_SEO_CLONE_PATTERNS: Tuple[str, ...] = (
    "-in-bangalore",
    "-in-chennai",
    "-in-delhi",
    "-in-hyderabad",
    "-in-jaipur",
    "-in-mumbai",
    "-in-pune",
    "-in-kolkata",
    "-in-ahmedabad",
    "-salary",
    "-emis",
    "-lakh-personal-loan",
    "50000-personal-loan",
    "60000-personal-loan",
    "70000-personal-loan",
    "80000-personal-loan",
    "compare-home-loans",
    "compare-credit-cards",
)

AXIS_CATEGORY_HUB_PATHS: FrozenSet[str] = frozenset(
    {
        "",
        "/",
        "/loans",
        "/agri-and-rural",
        "/agri-and-rural/loans",
        "/agri-and-rural/loans/farmer-funding",
        "/business-banking",
        "/business-banking/small-business-banking/working-capital-loans",
        "/business-banking/small-business-banking/unsecured-loans",
        "/business-banking/small-business-banking/long-term-loans",
        "/business-banking/small-business-banking/merchant-finance",
        "/business-banking/supply-chain-finance",
        "/cards/credit-card",
    }
)

AXIS_NON_APPLY_PATHS: Tuple[str, ...] = (
    "/branch-locator",
    "/atm-locator",
    "/contact-us",
    "/support",
    "/careers",
    "/privacy-policy",
    "/disclaimer",
    "/grievance",
    "/fair-practice-code",
    "/download-forms",
)

AXIS_TAB_ALIASES: Dict[str, str] = {
    "overview": "purpose",
    "about": "purpose",
    "purpose": "purpose",
    "what is": "purpose",
    "features": "features",
    "key features": "features",
    "highlights": "features",
    "benefits": "benefits",
    "advantage": "benefits",
    "subsidy": "benefits",
    "concession": "benefits",
    "government": "benefits",
    "tax benefit": "benefits",
    "eligibility": "eligibility",
    "who can apply": "eligibility",
    "criteria": "eligibility",
    "document": "documents",
    "kyc": "documents",
    "paperwork": "documents",
    "interest rate": "interest_rates",
    "roi": "interest_rates",
    "rates": "interest_rates",
    "fee": "fees",
    "charge": "fees",
    "penalty": "fees",
    "schedule of charges": "fees",
    "tenure": "repayment",
    "repayment": "repayment",
    "moratorium": "repayment",
    "prepayment": "repayment",
    "foreclosure": "repayment",
    "loan amount": "quantum",
    "margin": "quantum",
    "collateral": "collateral",
    "security": "collateral",
    "guarantor": "collateral",
    "how to apply": "apply_online",
    "application process": "apply_online",
    "steps to apply": "apply_online",
    "apply online": "apply_online",
    "terms": "terms",
    "faq": "faqs",
}

AXIS_NOISE_PATTERNS: Tuple[str, ...] = (
    r"^home\s*>\s*",
    r"^skip to main",
    r"^read more$",
    r"^know more$",
    r"^learn more$",
    r"^apply now$",
    r"^check eligibility$",
    r"^calculate emi$",
    r"^close$",
    r"^next$",
    r"^previous$",
    r"^view all$",
    r"^submit$",
    r"^reset$",
    r"^\s*©",
    r"copyright\s+axis\s+bank",
    r"all rights reserved",
    r"toll[\s-]?free",
    r"cookies?\s+policy",
    r"terms\s*&\s*conditions\s+apply\s*\.?$",
)

# Verified live official Axis Bank product seed URLs across CredVaniAI categories
AXIS_CURATED_SEEDS: List[Tuple[str, List[str]]] = [
    # --- HOME LOANS ---
    ("https://www.axis.bank.in/loans/home-loan", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/asha-home-loan", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/shubh-aarambh-home-loan", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/fast-forward-home-loan", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/power-home-loans", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/quikpay-home-loans", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/saakaar-home-loan", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/super-saver-home-loans", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/top-up-home-loans", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/balance-transfer", ["home"]),
    ("https://www.axis.bank.in/loans/home-loan/pradhan-mantri-awas-yojana-urban", ["home"]),
    ("https://www.axis.bank.in/nri/nri-home-loan", ["home"]),
    ("https://www.axis.bank.in/nri/nri-home-loan/home-loans-for-self-employed-nris", ["home"]),
    ("https://www.axis.bank.in/nri/nri-home-loan/top-up-loan", ["home"]),

    # --- PERSONAL LOANS ---
    ("https://www.axis.bank.in/loans/personal-loan", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/emergency-loans", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-higher-education", ["personal", "education"]),
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-home-renovation", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-salaried", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-travel", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-wedding", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/pre-approved-personal-loan", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/top-up-personal-loan", ["personal"]),
    ("https://www.axis.bank.in/loans/personal-loan/unsecured-loans", ["personal"]),
    ("https://www.axis.bank.in/loans/loan-against-fixed-deposit", ["personal", "credit_line"]),
    ("https://www.axis.bank.in/loans/loan-against-securities", ["personal", "credit_line"]),

    # --- EDUCATION LOANS ---
    ("https://www.axis.bank.in/loans/education-loan", ["education"]),
    ("https://www.axis.bank.in/loans/education-loan/central-scheme-subsidy", ["education"]),

    # --- VEHICLE LOANS ---
    ("https://www.axis.bank.in/loans/car-loan", ["vehicle"]),
    ("https://www.axis.bank.in/loans/car-loan/used-car-loan", ["vehicle"]),
    ("https://www.axis.bank.in/loans/car-loan/balance-transfer-and-top-up-car-loan", ["vehicle"]),
    ("https://www.axis.bank.in/loans/car-loan/loan-against-car", ["vehicle", "personal"]),
    ("https://www.axis.bank.in/loans/two-wheeler-loans", ["vehicle"]),
    ("https://www.axis.bank.in/loans/two-wheeler-loans/super-bike-loan", ["vehicle"]),
    ("https://www.axis.bank.in/loans/commercial-vehicle-construction-equipment-loan", ["vehicle", "business"]),
    ("https://www.axis.bank.in/loans/commercial-vehicle-construction-equipment-loan/new-commercial-vehicle-construction-equipment-loan", ["vehicle", "business"]),
    ("https://www.axis.bank.in/loans/commercial-vehicle-construction-equipment-loan/used-commercial-vehicle-loan", ["vehicle", "business"]),

    # --- BUSINESS / MSME LOANS ---
    ("https://www.axis.bank.in/loans/business-loan", ["business"]),
    ("https://www.axis.bank.in/loans/business-loan/business-loans-for-doctors", ["business"]),
    ("https://www.axis.bank.in/loans/business-loan/mudra-loan", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/credit-guarantee-fund-trust-for-micro-and-small-enterprises-cgtmse", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/credit-guarantee-scheme-for-startups-cgss", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/gst-based-overdraft", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/max-overdraft", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/quick-overdraft", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/cash-credit-and-overdraft", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/working-capital-loans/working-capital-finance", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-instant-business-loan", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-business-loan-basis-gst-returns", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-business-loan-basis-itr", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-business-loan-for-self-employed", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-dropline-od", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-medical-equipment-loan", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/unsecured-loans/unsecured-industrial-equipment-loan", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/merchant-finance/merchant-loan", ["business"]),
    ("https://www.axis.bank.in/business-banking/small-business-banking/merchant-finance/merchant-cash-advance", ["business"]),
    ("https://www.axis.bank.in/business-banking/supply-chain-finance/dealer-finance", ["business"]),
    ("https://www.axis.bank.in/business-banking/supply-chain-finance/vendor-finance", ["business"]),
    ("https://www.axis.bank.in/business-banking/sme/mpower", ["business"]),
    ("https://www.axis.bank.in/business-banking/sme/power-od", ["business", "credit_line"]),
    ("https://www.axis.bank.in/business-banking/sme/zero-collateral-loans", ["business"]),
    ("https://www.axis.bank.in/business-banking/solution-for-exporters/exporters-gold-card-scheme", ["business"]),

    # --- GOLD LOANS ---
    ("https://www.axis.bank.in/loans/gold-loan", ["gold"]),

    # --- LOAN AGAINST PROPERTY ---
    ("https://www.axis.bank.in/loans/loan-against-property", ["lap"]),
    ("https://www.axis.bank.in/loans/loan-against-property/lease-rental-discounting", ["lap"]),
    ("https://www.axis.bank.in/loans/loan-against-property/overdraft-facility-against-property", ["lap", "credit_line"]),
    ("https://www.axis.bank.in/loans/loan-against-property/reverse-mortgage-loan", ["lap"]),
    ("https://www.axis.bank.in/nri/nri-home-loan/loan-against-property-for-nri-salaried", ["lap"]),

    # --- AGRICULTURE / RURAL LOANS ---
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/kisan-credit-card", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/tractor-loans", ["agriculture", "vehicle"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/agri-gold-loan", ["agriculture", "gold"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/agpro-power", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/dairy-power", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/poultry-power", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/kisan-matsya", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/kisan-power", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/kisan-samarth-2", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/kisan-tatkal", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/farm-development-term-loan", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/overdraft-consumption", ["agriculture", "credit_line"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/farmer-funding/pradhan-mantri-kisan-urja-suraksha-evam-utthan-mahabhiyan-pmkususm", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/kisan-mitra", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/loans-for-horticulture-projects", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/warehouse-receipt-loans", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/micro-loans", ["agriculture"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/microfinance", ["agriculture", "women"]),
    ("https://www.axis.bank.in/agri-and-rural/loans/msme-samriddhi-loans", ["agriculture", "business"]),

    # --- WOMEN-FOCUSED LOANS ---
    ("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-women", ["women", "personal"]),
    ("https://www.axis.bank.in/cards/credit-card/credit-card-for-housewife", ["women", "credit_line"]),
    ("https://www.axis.bank.in/cards/credit-card/my-wings-credit-card", ["women", "credit_line"]),

    # --- CREDIT CARDS / CREDIT LINES ---
    ("https://www.axis.bank.in/cards/credit-card/instant-loan-on-credit-card", ["credit_line"]),
    ("https://www.axis.bank.in/cards/credit-card/credit-card-against-fixed-deposit", ["credit_line"]),
    ("https://www.axis.bank.in/cards/credit-card/rupay-credit-card", ["credit_line"]),
    ("https://www.axis.bank.in/cards/credit-card/cashback-credit-card", ["credit_line"]),
]
