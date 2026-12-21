"""Configuration, official HDFC Bank URLs, rate/charge endpoints, sitemaps, and category mappings."""

from __future__ import annotations

from typing import Dict, FrozenSet, Tuple

from app.scraper.config import SeedSource

HDFC_BANK_ID = "hdfc_bank"
HDFC_BANK_NAME = "HDFC Bank"
HDFC_BASE_URL = "https://www.hdfc.bank.in"
HDFC_HOMELOANS_BASE_URL = "https://homeloans.hdfc.bank.in"
HDFC_LEGACY_BASE_URL = "https://www.hdfcbank.com"

HDFC_CANONICAL_HOSTS: FrozenSet[str] = frozenset(
    {
        "hdfc.bank.in",
        "www.hdfc.bank.in",
        "hdfcbank.com",
        "www.hdfcbank.com",
    }
)

HDFC_HOMELOANS_HOSTS: FrozenSet[str] = frozenset(
    {
        "homeloans.hdfc.bank.in",
        "www.hdfc.com",
        "hdfc.com",
    }
)

HDFC_ALLOWED_HOSTS: FrozenSet[str] = frozenset(
    {
        "hdfc.bank.in",
        "www.hdfc.bank.in",
        "homeloans.hdfc.bank.in",
        "hdfcbank.com",
        "www.hdfcbank.com",
        "hdfc.com",
        "www.hdfc.com",
        "connect.hdfc.bank.in",
        "applyonline.hdfc.bank.in",
        "applynow.hdfc.bank.in",
        "applycarloan.hdfc.bank.in",
        "xpressway.hdfc.bank.in",
        "portal.hdfc.bank.in",
        "leads.hdfcbank.com",
        "applyonline.hdfcbank.com",
        "applynow.hdfcbank.com",
        "www.jansamarth.in",
        "jansamarth.in",
        "www.pmvidyalaxmi.co.in",
        "pmvidyalaxmi.co.in",
        "udyamimitra.in",
        "www.udyamimitra.in",
    }
)

HDFC_ALLOWED_SUFFIXES: Tuple[str, ...] = (
    ".hdfc.bank.in",
    ".hdfcbank.com",
)

HDFC_ROBOTS_URLS: Tuple[str, ...] = (
    f"{HDFC_BASE_URL}/robots.txt",
    f"{HDFC_HOMELOANS_BASE_URL}/robots.txt",
)

HDFC_SITEMAP_URLS: Tuple[str, ...] = (
    f"{HDFC_BASE_URL}/sitemap.xml",
    f"{HDFC_BASE_URL}/msme-banking/sitemap.xml",
    f"{HDFC_BASE_URL}/agri-banking/sitemap.xml",
    f"{HDFC_BASE_URL}/nri-banking/sitemap.xml",
    f"{HDFC_HOMELOANS_BASE_URL}/english-sitemap.xml",
)

HDFC_DISCOVERY_INDEX_URLS: Tuple[str, ...] = (
    f"{HDFC_BASE_URL}/loans",
    f"{HDFC_BASE_URL}/msme-banking",
    f"{HDFC_BASE_URL}/agri-banking/rural-loans",
    f"{HDFC_BASE_URL}/agri-banking/gov-schemes",
    f"{HDFC_BASE_URL}/nri-banking/loans",
    f"{HDFC_HOMELOANS_BASE_URL}/housing-loans",
    f"{HDFC_HOMELOANS_BASE_URL}/non-housing-loans",
)

HDFC_RATE_PAGE_URLS: Dict[str, str] = {
    "overview": f"{HDFC_BASE_URL}/interest-rates",
    "home_loan_rates": f"{HDFC_HOMELOANS_BASE_URL}/checklist/home-loan-interest-rates",
    "personal_loan_rates": f"{HDFC_BASE_URL}/personal-loan/interest-rates-and-charges",
    "business_loan_rates": f"{HDFC_BASE_URL}/business-loan/interest-rates-and-charges",
    "car_loan_rates": f"{HDFC_BASE_URL}/car-loan/interest-rates-and-charges",
    "ev_car_loan_rates": f"{HDFC_BASE_URL}/ev-car-loan/interest-rates-and-charges",
    "used_car_loan_rates": f"{HDFC_BASE_URL}/used-car-loan/interest-rates-and-charges",
    "two_wheeler_rates": f"{HDFC_BASE_URL}/two-wheeler-loan/interest-rates-and-charges",
    "super_bike_rates": f"{HDFC_BASE_URL}/super-bike-loan/interest-rates-and-charges",
    "education_loan_rates": f"{HDFC_BASE_URL}/education-loan/interest-rates-and-charges",
    "foreign_education_rates": f"{HDFC_BASE_URL}/education-loan/foreign-education/interest-rates-and-charges",
    "gold_loan_rates": f"{HDFC_BASE_URL}/gold-loan/interest-rates-and-charges",
    "agri_gold_loan_rates": f"{HDFC_BASE_URL}/agri-banking/rural-loans/agri-gold-loan/interest-rates-and-charges",
    "lap_rates": f"{HDFC_BASE_URL}/loan-against-property/interest-rates-and-charges",
    "las_rates": f"{HDFC_BASE_URL}/loan-against-securities/interest-rates-and-charges",
    "lamf_rates": f"{HDFC_BASE_URL}/digital-loan-against-mutual-funds/interest-rates-and-charges",
    "lac_rates": f"{HDFC_BASE_URL}/loan-against-car/interest-rates-and-charges",
    "stand_up_india_rates": f"{HDFC_BASE_URL}/stand-up-india-scheme/interest-rates-and-charges",
    "eclgs_rates": f"{HDFC_BASE_URL}/emergency-credit-line-facility/interest-rates-and-charges",
}

HDFC_CHARGE_PAGE_URLS: Dict[str, str] = {
    "personal_loan_charges": f"{HDFC_BASE_URL}/personal-loan/interest-rates-and-charges",
    "car_loan_charges": f"{HDFC_BASE_URL}/car-loan/interest-rates-and-charges",
    "two_wheeler_charges": f"{HDFC_BASE_URL}/two-wheeler-loan/interest-rates-and-charges",
    "ev_bike_charges": f"{HDFC_BASE_URL}/ev-bike-loan/fees-and-charges",
    "gold_loan_charges": f"{HDFC_BASE_URL}/gold-loan/interest-rates-and-charges",
    "lap_charges": f"{HDFC_BASE_URL}/loan-against-property/interest-rates-and-charges",
    "kisan_charges": f"{HDFC_BASE_URL}/agri-banking/kisan-card-and-kisan-gold-card/fees-and-charges",
    "fd_od_charges": f"{HDFC_BASE_URL}/fixed-deposit/overdraft-against-fixed-deposits/fees-and-charges",
}

# Non-product boilerplate, blogs, calculators, campaigns, service utilities, and archived pages
HDFC_BOILERPLATE_PATTERNS: Tuple[str, ...] = (
    "/blogs",
    "/blog/",
    "/blog",
    "/glossary",
    "/calculators/",
    "emi-calculator",
    "eligibility-calculator",
    "affordability-calculator",
    "-emi-calc",
    "/campaign/",
    "/press-release/",
    "/news-room/",
    "/auction-notices/",
    "/auction-properties",
    "/archived-documents",
    "/about-us/",
    "/about-hdfc",
    "/services/",
    "/myloans/",
    "/myloans",
    "/payments/",
    "/important-messages/",
    "/need-help/",
    "/forms-centre",
    "/loan-restructuring",
    "/loans/offers",
    "/reviews",
    "-test",
    "-old",
    "/compare-page",
    "/redemption",
    "/value-chart",
    "/emv-chip",
    "/block-loststolen-card",
    "/savings-account/",
    "/salary-account/",
    "/current-account/",
    "/debit-cards/",
    "/life-insurance/",
    "/two-wheeler-insurance/",
    "/bonds-and-securities/",
    "/education-fees",
    "/card-swipe-pos-machine",
    "/merchant-solutions",
    "/payment-gateway",
    "/smarthub-vyapar",
    "/fx-retail",
    "/msme-accounts",
    "/mybusiness",
    "/rural-account/",
    "/business-correspondent",
    "/wholesale-banking/",
    "/hindi/",
    "/marathi/",
    "/telugu/",
    "/tamil/",
    "/kannada/",
    "/malayalam/",
    "/page-not-found",
    "/apply-now",
    "/agifcampaign",
    "/home-loan-process",
    "/home-loan-sanction-letter",
    "/what-is-credit-score",
    "/what-is-home-a-loan",
    "/types-of-personal-loan",
    "/online-app",
    "/application-form-in-vernacular-languages",
    "/xpressway/",
    "/terms-and-conditions",
    "/merchants",
    "/application-process",
    "/home-loan-uk/",
    "/home-loan-other/",
    "/plot-loans-uk/",
    "/united-kingdom/",
    "/other-locations/",
    "/fund-transfer",
    "/indialink",
    "/telegraphicwire-transfer",
    "/loans/services",
    "/easyemi/credit-card",
    "/easyemi/debit-card",
    "/accounts-payable-program",
    "/accounts-receivable",
    "/central-travel-account",
    "/dealer-credit-card",
    "/fleet-credit-card",
    "/auto-insurance-card",
)

# SEO city/amount clone pages that duplicate canonical product pages
HDFC_SEO_CLONE_PATTERNS: Tuple[str, ...] = (
    "/personal-loan/ahmedabad",
    "/personal-loan/bengaluru",
    "/personal-loan/bangalore",
    "/personal-loan/chandigarh",
    "/personal-loan/chennai",
    "/personal-loan/coimbatore",
    "/personal-loan/delhi",
    "/personal-loan/hyderabad",
    "/personal-loan/india",
    "/personal-loan/kochi",
    "/personal-loan/kolkata",
    "/personal-loan/mumbai",
    "/personal-loan/nashik",
    "/personal-loan/pune",
    "/personal-loan/surat",
    "/personal-loan/jaipur",
    "/personal-loan/lucknow",
    "/personal-loan/nagpur",
    "/personal-loan/indore",
    "/personal-loan/bhopal",
    "/personal-loan/patna",
    "/personal-loan/vadodara",
    "/home-loans-in-",
    "-home-loan-emi",
    "-lakh-home-loan",
    "-crore-home-loan",
    "-lakh-personal-loan",
    "/car-loan/tata-car-loan",
    "/car-loan/toyota-car-loan",
)

# Supplemental product subpages merged into their parent loan product
HDFC_SUPPLEMENTAL_SUBPAGE_SUFFIXES: Tuple[str, ...] = (
    "/interest-rates-and-charges",
    "/interest-rates",
    "/fees-and-charges",
    "/eligibility-criteria",
    "/eligibility",
    "/documentation",
    "/documents-required",
    "/required-documents",
)

# Non-loan portal hosts never used as standalone product records (only allowed as apply links)
HDFC_APPLICATION_ONLY_HOSTS: Tuple[str, ...] = (
    "connect.hdfc.bank.in",
    "applyonline.hdfc.bank.in",
    "applynow.hdfc.bank.in",
    "applycarloan.hdfc.bank.in",
    "apply.fastag.hdfc.bank.in",
    "xpressway.hdfc.bank.in",
    "portal.hdfc.bank.in",
    "leads.hdfcbank.com",
    "applyonline.hdfcbank.com",
    "applynow.hdfcbank.com",
    "jansamarth.in",
    "pmvidyalaxmi.co.in",
    "udyamimitra.in",
)

# Curated canonical seeds verified against live https://www.hdfc.bank.in/ and https://homeloans.hdfc.bank.in/ sitemaps
HDFC_CURATED_SEEDS: Tuple[SeedSource, ...] = (
    # 1. Home Loans
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/home-loans", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/hdfc-reach-home-loans", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/home-extension-loan", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/home-renovation-loans", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/plot-loans", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/top-up-loans", ("home",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/rural-housing-loans", ("home", "agriculture")),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/housing-loans/pradhan-mantri-awas-yojana-urban-2-0", ("home", "women")),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/home-loan-balance-transfer", ("home",)),
    SeedSource(f"{HDFC_BASE_URL}/nri-banking/home-loan", ("home",)),

    # 2. Personal Loans & Loans Against Securities/Assets
    SeedSource(f"{HDFC_BASE_URL}/personal-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/balance-transfer", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/top-up-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/instant-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/home-renovation-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/loan-for-government-employees", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/loan-for-medical-emergency", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/loan-for-salaried", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/loan-for-students", ("personal", "education")),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/loan-for-women", ("personal", "women")),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/marriage-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/premium-personal-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/teachers-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/personal-loan/travel-loan", ("personal",)),
    SeedSource(f"{HDFC_BASE_URL}/easyemi/consumer-loans", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/easyemi/cardless-easyemi", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/loan-against-securities", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/digital-loan-against-mutual-funds", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/loan-against-car", ("personal", "vehicle")),
    SeedSource(f"{HDFC_BASE_URL}/fixed-deposit/overdraft-against-fixed-deposits", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/nri-banking/loan-against-assets/loan-against-fixed-deposit", ("personal", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/nri-banking/loan-against-assets/loan-against-securities", ("personal",)),

    # 3. Education Loans
    SeedSource(f"{HDFC_BASE_URL}/education-loan", ("education",)),
    SeedSource(f"{HDFC_BASE_URL}/education-loan/foreign-education", ("education",)),
    SeedSource(f"{HDFC_BASE_URL}/education-loan/central-government-interest-subsidy-scheme", ("education",)),

    # 4. Vehicle Loans
    SeedSource(f"{HDFC_BASE_URL}/car-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/ev-car-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/pre-owned-car-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/two-wheeler-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/two-wheeler-loan/top-up-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/ev-bike-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/super-bike-loan", ("vehicle",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-vehicle-loan/commercial-vehicle-loan", ("vehicle", "business")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/loan-for-specific-industry-segments/commercial-construction-equipment", ("vehicle", "business")),

    # 5. Business / MSME Loans
    SeedSource(f"{HDFC_BASE_URL}/business-loan", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-ca", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-doctors", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-manufacturers", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-medical-shop", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-professionals", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-restaurants", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-traders", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/business-loan/loan-for-women", ("business", "women")),
    SeedSource(f"{HDFC_BASE_URL}/pm-mudra-yojana", ("business", "women")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/business-overdraft-loan/dukandar-overdraft-facility", ("business", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/business-overdraft-loan/gst-overdraft-loan", ("business", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/business-overdraft-loan/xpress-gst-overdraft-loan", ("business", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/business-overdraft-loan/overdraft-loan-against-property", ("business", "lap", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/loan-for-specific-industry-segments/medical-equipment-loan", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/loan-for-self-employed-professionals/loan-for-architects", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/credit-guarantee-fund-trust-for-micro-and-small-enterprises-cgtmse", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/credit-guarantee-scheme-for-startups-cgss", ("business",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/emergency-credit-line-guarantee-scheme-eclgs", ("business", "credit_line")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/prime-ministers-employment-generation-programme-pmegp", ("business", "women")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/what-is-pm-fme-scheme-pmfmes", ("business", "agriculture")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/easyemi-sme", ("business", "credit_line")),

    # 6. Gold Loans
    SeedSource(f"{HDFC_BASE_URL}/gold-loan", ("gold",)),
    SeedSource(f"{HDFC_BASE_URL}/gold-loan/top-up-loan", ("gold",)),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/for-business-expansion/msme-gold-loan", ("gold", "business")),

    # 7. Loan Against Property (LAP)
    SeedSource(f"{HDFC_BASE_URL}/loan-against-property", ("lap",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/non-housing-loans/loan-against-property", ("lap",)),
    SeedSource(f"{HDFC_HOMELOANS_BASE_URL}/non-housing-loans/commercial-property-loans", ("lap", "business")),

    # 8. Credit Lines / Loan on Credit Card
    SeedSource(f"{HDFC_BASE_URL}/loan-on-credit-card", ("credit_line",)),
    SeedSource(f"{HDFC_BASE_URL}/credit-cards/credit-card-against-fd", ("credit_line",)),
    SeedSource(f"{HDFC_BASE_URL}/credit-cards/freedom-credit-card", ("credit_line",)),
    SeedSource(f"{HDFC_BASE_URL}/credit-cards/hdfc-bank-upi-rupay-credit-card", ("credit_line",)),

    # 9. Women-Focused Schemes
    SeedSource(f"{HDFC_BASE_URL}/stand-up-india-scheme", ("women", "business")),
    SeedSource(f"{HDFC_BASE_URL}/msme-banking/msme-government-schemes/stand-up-india-scheme-sis", ("women", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/stand-up-india-scheme", ("women", "agriculture", "business")),

    # 10. Agriculture & Rural Loans
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/tractor-loan", ("agriculture", "vehicle")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/agri-gold-loan", ("agriculture", "gold")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/kisan-shakti-loan", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/horticulture-loan", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/allied-activity-loan", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/agri-allied-financing-program", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/rural-housing-loans", ("agriculture", "home")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/rural-loans/business-credit", ("agriculture", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/small-agri-business-loan", ("agriculture", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/agriculture-infrastructure-fund", ("agriculture", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/central-interest-subvention-scheme", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/animal-husbandry-infrastructure", ("agriculture",)),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/farmer-producer-organization", ("agriculture", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/gov-schemes/pradhan-mantri-formalisation", ("agriculture", "business")),
    SeedSource(f"{HDFC_BASE_URL}/agri-banking/kgc-shaurya", ("agriculture", "credit_line")),
)

HDFC_NOT_LISTED_CATEGORIES: FrozenSet[str] = frozenset()

HDFC_URL_CATEGORY_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "home": (
        "home-loan",
        "housing-loans/",
        "plot-loan",
        "home-renovation",
        "home-extension",
        "rural-housing",
        "pradhan-mantri-awas",
        "hdfc-reach",
    ),
    "personal": (
        "personal-loan",
        "easyemi/consumer-loans",
        "easyemi/cardless-easyemi",
        "loan-against-securities",
        "loan-against-mutual-funds",
        "loan-against-car",
        "overdraft-against-fixed-deposits",
        "loan-against-fixed-deposit",
        "marriage-loan",
        "travel-loan",
        "teachers-loan",
        "medical-emergency",
    ),
    "education": (
        "education-loan",
        "foreign-education",
        "central-government-interest-subsidy",
        "loan-for-students",
    ),
    "vehicle": (
        "car-loan",
        "ev-car-loan",
        "pre-owned-car",
        "used-car-loan",
        "two-wheeler-loan",
        "ev-bike-loan",
        "super-bike-loan",
        "commercial-vehicle-loan",
        "commercial-construction-equipment",
        "tractor-loan",
    ),
    "business": (
        "business-loan",
        "msme-banking/",
        "pm-mudra-yojana",
        "cgtmse",
        "cgss",
        "eclgs",
        "pmegp",
        "pm-fme",
        "stand-up-india",
        "medical-equipment-loan",
        "small-agri-business-loan",
        "commercial-property-loans",
    ),
    "gold": (
        "gold-loan",
        "agri-gold-loan",
        "msme-gold-loan",
    ),
    "lap": (
        "loan-against-property",
        "overdraft-loan-against-property",
        "commercial-property-loans",
    ),
    "credit_line": (
        "overdraft",
        "loan-on-credit-card",
        "credit-card",
        "cardless-easyemi",
        "easyemi-sme",
        "eclgs",
        "kgc-shaurya",
    ),
    "women": (
        "loan-for-women",
        "stand-up-india",
        "pmay",
        "pradhan-mantri-awas",
        "mahila",
    ),
    "disability": (
        "divyang",
        "disab",
        "differently-abled",
        "physically-disabled",
    ),
    "agriculture": (
        "agri-banking/",
        "kisan",
        "kgc-shaurya",
        "tractor-loan",
        "horticulture",
        "allied-activity",
        "rural-housing",
        "animal-husbandry",
        "farmer-producer",
        "agriculture-infrastructure",
        "central-interest-subvention",
    ),
}

HDFC_CANONICAL_PATH_ALIASES: Dict[str, str] = {
    "/housing-loans/home-loans": "/housing-loans/home-loans",
    "/home-loan": "/housing-loans/home-loans",
    "/non-housing-loan": "/loan-against-property",
    "/msme-banking/eclgs": "/msme-banking/msme-government-schemes/emergency-credit-line-guarantee-scheme-eclgs",
    "/msme-banking/for-business-expansion/digital-loan-against-mutual-funds": "/digital-loan-against-mutual-funds",
    "/msme-banking/for-business-expansion/loan-against-property": "/loan-against-property",
    "/msme-banking/msme-government-schemes/agriculture-infrastructure-fund-aif": "/agri-banking/gov-schemes/agriculture-infrastructure-fund",
    "/agri-banking/rural-loans/rural-housing-loans": "/housing-loans/rural-housing-loans",
}

__all__ = [
    "HDFC_ALLOWED_HOSTS",
    "HDFC_ALLOWED_SUFFIXES",
    "HDFC_APPLICATION_ONLY_HOSTS",
    "HDFC_BANK_ID",
    "HDFC_BANK_NAME",
    "HDFC_BASE_URL",
    "HDFC_BOILERPLATE_PATTERNS",
    "HDFC_CANONICAL_HOSTS",
    "HDFC_CANONICAL_PATH_ALIASES",
    "HDFC_CHARGE_PAGE_URLS",
    "HDFC_CURATED_SEEDS",
    "HDFC_DISCOVERY_INDEX_URLS",
    "HDFC_HOMELOANS_BASE_URL",
    "HDFC_HOMELOANS_HOSTS",
    "HDFC_LEGACY_BASE_URL",
    "HDFC_NOT_LISTED_CATEGORIES",
    "HDFC_RATE_PAGE_URLS",
    "HDFC_ROBOTS_URLS",
    "HDFC_SEO_CLONE_PATTERNS",
    "HDFC_SITEMAP_URLS",
    "HDFC_SUPPLEMENTAL_SUBPAGE_SUFFIXES",
    "HDFC_URL_CATEGORY_KEYWORDS",
]
