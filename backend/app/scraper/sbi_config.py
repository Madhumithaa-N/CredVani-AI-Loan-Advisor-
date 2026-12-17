"""Configuration, official SBI URLs, rate/charge endpoints, PDFs, and category mappings."""

from __future__ import annotations

from typing import Dict, FrozenSet, Tuple

from app.scraper.config import SeedSource

SBI_BANK_ID = "sbi"
SBI_BANK_NAME = "State Bank of India"
SBI_BASE_URL = "https://sbi.co.in"
SBI_PORTAL_BASE_URL = "https://sbi.bank.in"

SBI_CANONICAL_HOSTS: FrozenSet[str] = frozenset(
    {
        "sbi.co.in",
        "www.sbi.co.in",
        "sbi.bank.in",
        "www.sbi.bank.in",
        "bank.sbi",
        "www.bank.sbi",
    }
)

SBI_ALLOWED_HOSTS: FrozenSet[str] = frozenset(
    {
        "sbi.co.in",
        "www.sbi.co.in",
        "sbi.bank.in",
        "www.sbi.bank.in",
        "bank.sbi",
        "www.bank.sbi",
        "onlineapply.sbi.bank.in",
        "onlineapply.sbi.co.in",
        "homeloans.sbi.bank.in",
        "homeloans.sbi",
        "www.homeloans.sbi",
        "eduloans.sbi",
        "emudra.sbi.bank.in",
        "emudra.sbi.co.in",
        "raas.sbi.bank.in",
        "www.sbicard.com",
        "sbicard.com",
        "www.pmvidyalaxmi.co.in",
        "pmvidyalaxmi.co.in",
        "www.jansamarth.in",
        "jansamarth.in",
    }
)

SBI_ALLOWED_SUFFIXES: Tuple[str, ...] = (
    ".sbi.co.in",
    ".sbi.bank.in",
    ".bank.sbi",
    ".sbi",
    ".sbicard.com",
)

SBI_SITEMAP_URLS: Tuple[str, ...] = (
    f"{SBI_BASE_URL}/sitemap.xml",
    f"{SBI_PORTAL_BASE_URL}/sitemap.xml",
)

SBI_DISCOVERY_INDEX_URLS: Tuple[str, ...] = (
    f"{SBI_PORTAL_BASE_URL}/web/home/sitemap",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/home",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/personal-loans",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/gold-loan",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-property",
    f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities",
    f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans",
    f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-government-schemes",
    f"{SBI_PORTAL_BASE_URL}/web/agri-rural/home",
    f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/crop-loan",
    f"{SBI_PORTAL_BASE_URL}/web/sbi-green/home",
)

SBI_RATE_PAGE_URLS: Dict[str, str] = {
    "eblr": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/external-benchmark-based-lending-rate",
    "mclr": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/mclr",
    "home_rates": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current",
    "personal_rates": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/loan-schemes-interest-rates/personal-loans-schemes",
    "auto_rates": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/loan-schemes-interest-rates/auto-loans",
    "education_rates": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/loan-schemes-interest-rates/education-loan-scheme",
    "securities_rates": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/loan-schemes-interest-rates/loan-against-securities-and-consumer-durable-loans",
    "sme_segment": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/sme-segment",
    "sme_range": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/sme-interest-range",
    "agri_segment": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/agricultural-segment",
    "agri_roi_pdf": (
        f"{SBI_PORTAL_BASE_URL}/documents/26242/843061/"
        "Agriculture+Segment+Interest+Structure+as+on+15.10.2026.pdf/"
        "3ab2f79f-eae8-d0e7-a63e-f45797ba3402?t=1793182447329"
    ),
    "credit_card_kfs_pdf": "https://www.sbicard.com/sbi-card-en/assets/docs/pdf/kfs/key-fact-statement.pdf",
    "credit_card_mitc_page": "https://www.sbicard.com/en/most-important-terms-and-conditions.page",
}

SBI_CHARGE_PAGE_URLS: Dict[str, str] = {
    "processing_fees": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/processing-fees",
    "penal_charges": f"{SBI_PORTAL_BASE_URL}/web/interest-rates/interest-rates/penal-interest-other-charges",
    "home_processing_fee_pdf": "https://homeloans.sbi/downloads/Processing-Fee-Card-Rates.pdf",
}

# Global header/footer/policy/non-loan URL fragments repeated on every SBI Liferay page
# that must NOT be attributed as product-specific schemes or PDFs.
SBI_BOILERPLATE_PATTERNS: Tuple[str, ...] = (
    "/documents/136/",
    "/documents/14463/",
    "/documents/16012/",
    "/documents/16337/",
    "/documents/18562491/",
    "/documents/21077/",
    "/documents/26274/",
    "/documents/43752844/",
    "bank+calendar",
    "forex_card_rates",
    "fx+services",
    "human+rights+policy",
    "ombudsman",
    "equal+opportunity+policy",
    "sustainability+and+business",
    "co-lending",
    "ba+policy",
    "mircorfinance+loan+policy",
    "account+aggregator",
    "step+by+step+process",
    "gold_rates.pdf",
    "new+pension+system+faqs",
    "branch+accessible+to+divyangjan",
    "touch+points+identified",
    "service-charges_in_english",
    "facilities+for+senior+citizens",
    "update_language",
    "/hi/web/",
    "/web/personal-banking/loans/calculators",
    "/web/personal-banking/irac-norms",
    "/web/customer-care",
    "/web/contact-us",
    "/web/about-us",
    "/web/careers",
    "/web/affiliates",
    "/web/corporate-governance",
    "/web/personal-banking/auto-loans-blogs",
    "/web/personal-banking/loans/personal-loans/terms-conditions",
    "/web/personal-banking/loans/auto-loans/most-important-terms-conditions",
    "/web/personal-banking/loans/education-loans/education-loan-mitc",
    "/web/personal-banking/loans/education-loans/repayment",
    "current-accounts",
    "fixed-deposits",
    "deposit-rates",
    "savings-bank-account",
    "debit-card",
    "prepaid-cards",
    "forex-cards",
    "privacy-policy",
    "disclaimer",
    "holiday-list",
    "track-credit-card-application",
    "odr-portal",
    "posh-policy",
    "government-links-and-information",
    "timelines-for-conveying-credit-decisions",
    "lead-bank-scheme",
    "rural-self-employment-training-institutes",
    "/rural/flc",
    "regional-rural-banks",
    "financial-inclusion",
    "direct-benefit-transfer",
    "agriculture-loan-application",
    "kisan-credit-card-review",
    "link-your-sbi-credit-card",
    "apply-for-credit-card",
    "/web/business/sme/sme-loans/digital-loans",
    "/web/business/sme/sme-loans/other-business-loans",
    "/web/business/sme/sme-loans/industry-specific-loans",
    "/web/agri-rural/rural",
    "/blog/",
)

# Curated official SBI loan pages & portals across all CredVaniAI categories.
# Categories without standalone scheme pages (such as `disability`) are evaluated strictly from verified pages.
SBI_CURATED_SEEDS: Tuple[SeedSource, ...] = (
    # 1. Home Loans
    SeedSource("https://homeloans.sbi.bank.in/", ("home",), fallback_title="SBI Home Loans"),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/nri/loans/home-loan", ("home",), fallback_title="NRI Home Loan"),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/yono/home-loan", ("home",), fallback_title="Home Loan"),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/yono/insta-home-top-up-loan", ("home",), fallback_title="Insta Home Top up Loan"),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/pm-surya-ghar-loan-for-solar-roof-top", ("home", "personal"), fallback_title="SBI PM Surya Ghar Solar Rooftop Loan"),

    # 2. Personal Loans & Loans Against Securities / Pension Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/personal-loans/sbi-personal-loan", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/personal-loans/real-time-xpress-credit", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/personal-loans/pre-approved-personal-loans", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-to-pensioners", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities/loan-against-time-deposit", ("personal", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities/nsc-kvp", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities/loan-against-mutual-fund-units", ("personal",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities/loan-against-sovereign-gold-bond", ("personal", "gold")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-securities/loan-against-insurance-policies", ("personal",)),

    # 3. Education Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans/student-loan-scheme", ("education",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans/scholar-loan-scheme", ("education",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans/global-ed-vantage-scheme", ("education",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans/takeover-of-education-loans", ("education",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/education-loans/csis-scheme", ("education",)),

    # 4. Vehicle Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/sbi-new-car-loan-scheme", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/sbi-assured-car-loan-scheme", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/sbi-loyalty-car-loan-scheme", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/certified-pre-owned-car-loan", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/green-car-loan", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/sbi-two-wheeler-loan-scheme", ("vehicle",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/auto-loans/super-bike-loan-scheme", ("vehicle",)),

    # 5. Business / MSME Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/small-business-loans", ("business",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/asset-backed-loan", ("business", "lap")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/sme-smart-score", ("business",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/e-dealer-finance-scheme", ("business", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/e-vendor-finance-scheme", ("business", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/healthcare-business-loan", ("business",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/commercial-vehicle-loan", ("business", "vehicle")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/fleet-finance", ("business", "vehicle")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/sme-car-loan", ("business", "vehicle")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-government-schemes/pmmy", ("business", "credit_line", "women")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-government-schemes/pmegp", ("business", "women")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-government-schemes/cgtmse", ("business",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/emergency-credit-line-guarantee-scheme-5", ("business", "credit_line")),

    # 6. Gold Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/gold-loan/personal-gold-loans", ("gold",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/gold-loan/multi-purpose-gold-loan", ("gold", "agriculture")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/gold-loan", ("gold", "agriculture")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/yono/agriculture-gold-loan", ("gold", "agriculture")),

    # 7. Loan Against Property (LAP)
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-property/loans-against-property", ("lap",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-property/loan-against-mortgage-of-immovable-property", ("lap",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/personal-banking/loans/loans-against-property/rent-plus", ("lap",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/loan-against-property", ("lap", "business")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/asset-backed-loan-commercial-real-estate", ("lap", "business")),

    # 8. Credit Cards / Credit Lines / Overdrafts
    SeedSource("https://www.sbicard.com/en/personal/credit-cards.page", ("credit_line",), fallback_title="SBI Credit Cards"),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/sme-credit-card", ("credit_line", "business")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/micro-credit-card", ("credit_line", "business")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/nri/loans/over-draft-against-deposits", ("credit_line", "personal")),

    # 9. Women-Focused Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-loans/sme-loan-to-women-entrepreneur-sbi-asmita", ("women", "business")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/business/sme/sme-government-schemes/sui", ("women", "business")),

    # 11. Agriculture / KCC Loans
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/crop-loan/kisan-credit-card", ("agriculture", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/yuva-kisan-credit-card", ("agriculture", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/kcc-for-alied-activities", ("agriculture", "credit_line")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agri-rural/agriculture-banking/kisan-samriddhi-rin", ("agriculture",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/farm-mechanization-loan/tractor-loan", ("agriculture", "vehicle")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/farm-mechanization-loan/combine-harvester-loan", ("agriculture",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/miscellaneous-activities/produce-marketing-loan", ("agriculture",)),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/miscellaneous-activities/setting-up-of-agri-clinic-and-agri-business-centres", ("agriculture", "business")),
    SeedSource(f"{SBI_PORTAL_BASE_URL}/web/agri-rural/agriculture-banking/government-schemes/aif-scheme", ("agriculture",)),
)

# Categories with no standalone SBI loan scheme page currently listed on official pages
SBI_NOT_LISTED_CATEGORIES: FrozenSet[str] = frozenset({"disability"})

SBI_URL_CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "home": ("home-loan", "homeloan", "home-top-up", "surya-ghar", "solar-roof-top", "housing", "reality"),
    "personal": (
        "personal-loan",
        "xpress-credit",
        "pension-loan",
        "loans-to-pensioners",
        "loan-against-time-deposit",
        "loan-against-mutual-fund",
        "loan-against-insurance",
        "nsc-kvp",
    ),
    "education": ("education-loan", "student-loan", "scholar-loan", "global-ed-vantage", "csis-scheme", "vidyalaxmi"),
    "vehicle": ("car-loan", "auto-loan", "two-wheeler", "super-bike", "commercial-vehicle", "fleet-finance", "tractor-loan"),
    "business": (
        "sme-loan",
        "sme-government-schemes",
        "small-business",
        "asset-backed-loan",
        "open-term-loan",
        "smart-score",
        "dealer-finance",
        "vendor-finance",
        "healthcare-business",
        "packing-credit",
        "pmmy",
        "mudra",
        "pmegp",
        "cgtmse",
        "emergency-credit-line",
        "udaan",
        "shaurya-maan",
        "supply-chain",
    ),
    "gold": ("gold-loan", "sovereign-gold-bond"),
    "lap": ("loans-against-property", "loan-against-property", "mortgage-of-immovable", "rent-plus", "lease-rental-discounting", "commercial-real-estate"),
    "credit_line": ("credit-card", "credit-cards", "overdraft", "over-draft", "credit-line", "kisan-credit-card", "dealer-finance", "vendor-finance", "emergency-credit-line"),
    "women": ("women", "asmita", "stand-up-india", "/sui"),
    "disability": ("disability", "divyang", "differently-abled", "handicapped", "nhfdc"),
    "agriculture": ("agri-rural", "kisan", "kcc", "crop-loan", "tractor", "harvester", "drip-irrigation", "produce-marketing", "agri-clinic", "aif-scheme", "power-tiller"),
}

SBI_CANONICAL_PATH_ALIASES: Dict[str, str] = {
    "/web/personal-banking/loans/loans-against-property/loans-against-property": "/web/personal-banking/loans/loans-against-property/loans-against-property",
    "/web/business/sme/sme-loans/pm-mudra-yojana": "/web/business/sme/sme-government-schemes/pmmy",
    "/web/business/sme/sme-loans/stand-up-india": "/web/business/sme/sme-government-schemes/sui",
    "/web/business/s/sme/sme-loans/finance-to-start-ups-msme-udaan": "/web/business/sme/sme-loans/finance-to-start-ups-msme-udaan",
}
