"""Configuration, official seed URLs, PDFs, and category mappings for Canara Bank."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

CANARA_BASE_URL = "https://www.canarabank.bank.in"

ALLOWED_HOSTS = frozenset(
    {
        "www.canarabank.bank.in",
        "canarabank.bank.in",
        "canarabank.com",
        "www.canarabank.com",
        "portal.digiloans.canarabank.bank.in",
        "csis.canarabank.bank.in",
        "jns.canarabank.bank.in",
        "pmvidyalaxmi.co.in",
        "www.pmvidyalaxmi.co.in",
        "www.jansamarth.in",
        "jansamarth.in",
    }
)

CREDVANIAI_CATEGORIES: Tuple[str, ...] = (
    "home",
    "personal",
    "education",
    "vehicle",
    "business",
    "gold",
    "lap",
    "credit_line",
    "women",
    "disability",
    "agriculture",
)

CATEGORY_LABELS: Dict[str, str] = {
    "home": "Home Loans",
    "personal": "Personal Loans",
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

SITEMAP_URL = f"{CANARA_BASE_URL}/sitemap.xml"

DISCOVERY_INDEX_URLS: Tuple[str, ...] = (
    f"{CANARA_BASE_URL}/view-all-schemes",
    f"{CANARA_BASE_URL}/pages/msme-products-and-schemes",
    f"{CANARA_BASE_URL}/msme-government-sponsored-schemes",
    f"{CANARA_BASE_URL}/general-schemes",
    f"{CANARA_BASE_URL}/other-credit-facilities",
    f"{CANARA_BASE_URL}/export-finance",
    f"{CANARA_BASE_URL}/credit-cards",
    f"{CANARA_BASE_URL}/loans-interest-rates",
    f"{CANARA_BASE_URL}/download-centers",
)

RATE_PAGE_URLS: Dict[str, str] = {
    "retail_rllr": f"{CANARA_BASE_URL}/pages/rates-of-interest-for-retail-lending-schemes-linked-to-rllr",
    "retail_fixed": f"{CANARA_BASE_URL}/pages/interest-for-retail-lending-schemes-linked-to-fixed-rate-of%20interest",
    "retail_range": f"{CANARA_BASE_URL}/pages/interest-rate-range-on-loans",
    "msme_rllr": f"{CANARA_BASE_URL}/pages/interest-rates-on-msme-loans",
    "loans_master": f"{CANARA_BASE_URL}/pages/loans-interest-rates",
    "agri_roi_pdf": f"{CANARA_BASE_URL}/documents/d/guest/roi-18-08-2026",
    "rllr_pdf": f"{CANARA_BASE_URL}/documents/d/guest/rllrwebsiteupdationenglish12052026",
    "mclr_pdf": f"{CANARA_BASE_URL}/documents/d/guest/mclrwebsiteupdationenglish-3-",
    "credit_card_mitc_pdf": f"{CANARA_BASE_URL}/documents/d/guest/credit-card-mitc-english-1-",
    "credit_card_variants_pdf": f"{CANARA_BASE_URL}/documents/d/guest/credit-20card-20variants-20and-20features",
}

CHARGE_PAGE_URLS: Dict[str, str] = {
    "gold_charges": f"{CANARA_BASE_URL}/pages/service-charges-on-gold-loan-schemes",
    "card_charges": f"{CANARA_BASE_URL}/pages/service-charges-related-to-cards",
    "credit_charges_pdf": f"{CANARA_BASE_URL}/documents/d/guest/service-charges-to-be-updated-in-website-1-1",
    "penal_charges_pdf": f"{CANARA_BASE_URL}/documents/d/guest/policy-on-penal-charges-101125",
    "contact_us": f"{CANARA_BASE_URL}/contact-us",
}

# Global header/footer/policy/non-loan links repeated on every Liferay page that must NOT
# be mistakenly attributed as product-specific documents or loan schemes.
GLOBAL_BOILERPLATE_PATTERNS: Tuple[str, ...] = (
    "the esg statement",
    "green deposit policy",
    "green-deposit-policy",
    "green-20deposit",
    "deposit policy",
    "educative_series",
    "educative-series",
    "iob25321",
    "holiday-list",
    "wcag",
    "wim",
    "copyright-policy",
    "terms-and-conditions",
    "privacy-and-cookies",
    "privacy-policy-for-loan-recovery-apps",
    "102654_booklet",
    "aadhaar-_pan_linking",
    "contigency-management",
    "designated-officers",
    "cgrs_web",
    "cpgrs",
    "form16awebportal",
    "dsa_canara",
    "gstinvoice",
    "easyfee",
    "dcrpl",
    "cap-1",
    "cmap-1",
    "crp-1",
    "change",
    "divyangjan-accessible-centers",
    "closure-of-credit-card",
    "hotlisting-debit-and-credit-cards",
    "disclosure-on-",
    "savings-bank-products",
    "current-account",
    "canara-gigstar",
    "approved-housing-projects",
    "exclusive-credit-card-offers",
    "atal-pension-yojana",
    "national-pension-system",
    "pensioners-portal",
    "forex-card",
    "prepaid-cards",
    "debit-card",
    "nri-banking",
    "pradhan-mantri-fasal-bima-yojana",
    "lost-card-liability",
    "faq-on-e-mandate",
    "mitc-hindi",
    "credit-card-application-hindi",
    "sovereign-gold-bond",
    "payroll-package",
    "faq_nach",
    "chatbot-terms",
    "customer-educations",
    "canara-jeevandhara",
    "kisan-vikas-patra",
    "pradhan-mantri-jeevan-jyoti",
    "canara-premium-payroll",
    "credit-card-policy",
    "credit-card-application",
    "credit-card-manual",
    "interest-rates-on-msme-loans",
    "msme-products-and-schemes",
    "msme-government-sponsored-schemes",
    "loans-interest-rates",
    "view-all-schemes",
    "general-schemes",
    "other-credit-facilities",
    "download-centers",
    "pps-1",
    "positive-pay-system",
    "international_services",
    "whatsapp-banking",
    "service-charges-to-be-updated",
)


@dataclass(frozen=True)
class SeedSource:
    url: str
    categories: Tuple[str, ...]
    source_type: str = "html"  # "html" | "pdf"
    fallback_title: str | None = None


# Curated official Canara Bank pages & PDFs mapped across all 11 CredVaniAI categories.
# Additional URLs discovered via sitemap.xml and index pages are merged & deduplicated.
CURATED_SEEDS: Tuple[SeedSource, ...] = (
    # 1. Home Loans
    SeedSource(f"{CANARA_BASE_URL}/housing-loan", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-home-loan-plus", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-site-loan", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/housing-cum-solar-loan", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-kuteer", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/pradhan-mantri-awas-yojana", ("home", "women")),
    SeedSource(f"{CANARA_BASE_URL}/home-loan-for-nri", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-apna-ghar", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-rooftop-solar-crts-pmsgy-upto-rs-2-lakhs", ("home",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-rooftop-solar-crts-pmsgy-above-rs-2-lakhs", ("home",)),

    # 2. Personal Loans
    SeedSource(f"{CANARA_BASE_URL}/canara-budget", ("personal",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-pension", ("personal",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/canara-heal", ("personal",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-cash", ("personal", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/canara-insta-mf-loan", ("personal",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/Canara-Consumption-Loan", ("personal", "agriculture")),

    # 3. Education Loans
    SeedSource(f"{CANARA_BASE_URL}/iba-model-education-loan-scheme", ("education",)),
    SeedSource(f"{CANARA_BASE_URL}/vidya-turant", ("education",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/pradhan-mantri-vidyalaxmi-scheme", ("education",)),
    SeedSource(f"{CANARA_BASE_URL}/education-loan-scheme-for-pursuing-masters-degree", ("education",)),
    SeedSource(f"{CANARA_BASE_URL}/iba-skill-loan-scheme", ("education",)),
    SeedSource(f"{CANARA_BASE_URL}/interest-subsidy-educational-loans", ("education",)),

    # 4. Vehicle Loans
    SeedSource(f"{CANARA_BASE_URL}/canara-vehicle", ("vehicle",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-green-wheels", ("vehicle",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-vehicle-to-agriculturists", ("vehicle", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/pages/scheme-for-financing-allhv", ("vehicle", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-vahan", ("business", "vehicle")),

    # 5. Business / MSME Loans
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-star", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-inn", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-pharma", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-vishvakarma", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/cgtmse", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/pmegp", ("business", "women", "disability")),
    SeedSource(f"{CANARA_BASE_URL}/pm-svanidhi", ("business", "women")),
    SeedSource(f"{CANARA_BASE_URL}/weaver-s-mudra", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/pradhan-mantri-mudra-yojana", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-micro-credit-card", ("business", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-credit-card", ("business", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-laghu-udhyam-credit-card", ("business", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/canara-gst", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-egst", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/doctors-choice", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-caravan", ("business", "vehicle")),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-contractor", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-expo", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-easy-equipment-finance", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-start-up", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-solar-vendor", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-beml", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-atithi", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-msme-smart-professional", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/msme-textile", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/psb-loans-in-59-minutes", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/emergency-credit-line-guarantee-scheme", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/energy-savings-for-msme", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/export-finance", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/packing-credit-and-pcfc", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/letter-of-credit", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/foreign-letter-of-credit", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/treds", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/stand-by-credit-for-capital-expenditure-for-msmes", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/stand-by-term-loan-for-apparel-exporters", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/reimbursement-of-investment-made-in-fixed-assets", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/risk-capital-assistance-quasi-equity", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/term-loans", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/working-capital-finance", ("business",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/msme-digital", ("business",)),

    # 6. Gold Loans
    SeedSource(f"{CANARA_BASE_URL}/swarna-loan", ("gold",)),
    SeedSource(f"{CANARA_BASE_URL}/swarna-express", ("gold",)),
    SeedSource(f"{CANARA_BASE_URL}/swarna-overdraft", ("gold", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/swarna-monthly-interest-loan", ("gold",)),
    SeedSource(f"{CANARA_BASE_URL}/loans-against-gold-jewellery-for-crop-cultivation", ("gold", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/loans-against-gold-jewellery-for-allied-activities-monthly-instalments-", ("gold", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/overdraft-against-gold-jewellery-for-allied-activities", ("gold", "agriculture", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/loans-against-gold-jewellery-for-land-development-activities", ("gold", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/overdraft-against-gold-jewellery-for-crop-cultivation", ("gold", "agriculture", "credit_line")),

    # 7. Loan Against Property (LAP)
    SeedSource(f"{CANARA_BASE_URL}/canara-mortgage", ("lap",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-rent", ("lap",)),
    SeedSource(f"{CANARA_BASE_URL}/canara-jeevan", ("lap", "personal")),

    # 8. Credit Cards / Credit Lines
    SeedSource(f"{CANARA_BASE_URL}/visa-signature-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/rupay-select-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/mastercard-world-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/visa-platinum-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/rupay-select-secured-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/mastercard-platinum-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/rupay-platinum-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/rupay-platinum-secured-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/visa-gold-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/visa-gold-secured-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/mastercard-gold-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/mastercard-gold-secured-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/mastercard-standard-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/visa-classic-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/rupay-classic-credit-card", ("credit_line",)),
    SeedSource(f"{CANARA_BASE_URL}/visa-corporate-credit-card", ("credit_line", "business")),
    SeedSource(f"{CANARA_BASE_URL}/pages/canara-ready-cash", ("credit_line", "personal")),

    # 9. Women-Focused Loans
    SeedSource(f"{CANARA_BASE_URL}/canara-mahila-vikas", ("women", "business")),
    SeedSource(f"{CANARA_BASE_URL}/pages/canara-stree-shakti", ("women", "business")),
    SeedSource(f"{CANARA_BASE_URL}/pages/Scheme-for-financing-through-shgs", ("women", "agriculture")),
    SeedSource(f"{CANARA_BASE_URL}/pages/lending-to-micro-credit-groups", ("agriculture",)),

    # 10. Persons with Disabilities / Weaker-section official schemes
    SeedSource(f"{CANARA_BASE_URL}/pages/agricultural-dri-loans", ("agriculture",)),

    # 11. Agriculture / KCC Loans
    SeedSource(f"{CANARA_BASE_URL}/pages/kisan-credit-card-scheme", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/canara-kisan-od", ("agriculture", "credit_line")),
    SeedSource(f"{CANARA_BASE_URL}/pages/krishi-mitra-card-scheme", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/kisan-all-purpose-term-loan", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/kisan-tatkal", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/farm-machinery-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/dairy-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/fisheries", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/bee-keeping-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/estate-purchase-loan", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/hi-tech-agriculture", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/housing-loan-to-agriculturists", ("agriculture", "home")),
    SeedSource(f"{CANARA_BASE_URL}/pages/KCC-Working-Capital-for-Animal-Husbandry", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/agri-gst-scheme", ("agriculture", "business")),
    SeedSource(f"{CANARA_BASE_URL}/pages/Scheme-for-credit-to-JLGs", ("agriculture", "women")),
    SeedSource(f"{CANARA_BASE_URL}/pages/biogas-plant-loan", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/piggery-loan", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/poultry-and-duck-rearing-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/sheep-and-goat-rearing-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/sericulture-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/produce-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/Produce-Loan-against-Electronic-Negotiable-Warehouse-Receipts", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/development-loans-for-plantation", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/development-loans-for-farm-level-storage-structures", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/farm-development-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/farm-forestry-loans", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/minor-irrigation", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/cold-storage", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/rural-godown", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/scheme-for-financing-setting-up-of-agri-clinics", ("agriculture", "business")),
    SeedSource(f"{CANARA_BASE_URL}/pages/Scheme-for-Financing-Farmers-For-Purchase-of-Land-For-Agricultural-Purpose", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/scheme-for-financing-customer-hiring-centres", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/Scheme-of-financing-harvesting", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/canara-drones", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/scheme-for-redemption-of-debts", ("agriculture",)),
    SeedSource(f"{CANARA_BASE_URL}/pages/scheme-for-financing-micro-finance-institutions", ("agriculture", "business")),
)

# URL keyword classifiers for dynamically discovered pages
URL_CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "home": ("housing", "home-loan", "site-loan", "kuteer", "apna-ghar", "awas", "rooftop-solar"),
    "personal": ("canara-budget", "canara-pension", "canara-heal", "consumption-loan", "insta-mf", "canara-cash"),
    "education": ("education-loan", "iba-model-education", "vidya", "skill-loan", "masters-degree", "subsidy-educational"),
    "vehicle": ("vehicle", "vahan", "caravan", "green-wheels"),
    "business": ("msme", "cgtmse", "pmegp", "svanidhi", "mudra", "vishvakarma", "textile", "59-minutes", "working-capital", "export-finance", "packing-credit", "treds", "canara-gst", "canara-egst", "start-up", "doctors-choice", "equipment-finance", "term-loans", "letter-of-credit", "emergency-credit-line"),
    "gold": ("swarna", "gold-jewellery"),
    "lap": ("mortgage", "canara-rent", "canara-jeevan"),
    "credit_line": ("credit-card", "ready-cash", "readycash", "overdraft", "micro-credit-card"),
    "women": ("mahila", "stree-shakti", "through-shgs"),
    "disability": ("divyang", "disab", "nhfdc"),
    "agriculture": ("kisan", "kcc", "krishi", "agri", "dairy", "fisheries", "bee-keeping", "poultry", "piggery", "sericulture", "sheep", "farm-", "estate-purchase", "biogas", "solar-pumpset", "jlg", "crop-cultivation", "land-development", "allied-activities", "plantation", "produce-loan", "minor-irrigation", "cold-storage", "rural-godown", "drones", "harvesting", "redemption-of-debts", "customer-hiring"),
}

# Canonical URL alias map (Canara Bank sitemap has a few singular/plural duplicates)
CANONICAL_PATH_ALIASES: Dict[str, str] = {
    "/canara-mortgages": "/canara-mortgage",
    "/canara-rents": "/canara-rent",
    "/canara-cashs": "/canara-cash",
    "/canara-vehicles": "/canara-vehicle",
    "/home-loan-for-nris": "/home-loan-for-nri",
    "/swarna-loans": "/swarna-loan",
    "/pages/housing-loan": "/housing-loan",
    "/pages/canara-ready-cash": "/canara-ready-cash",
    "/pages/hitech-agriculture": "/hi-tech-agriculture",
    "/scheme-for-financing-through-self-help-groups-shgs-": "/pages/Scheme-for-financing-through-shgs",
    "/scheme-for-financing-agriculturists-for-purchase-of-vehicles-allhv-": "/pages/scheme-for-financing-allhv",
}
