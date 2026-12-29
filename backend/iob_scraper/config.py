"""Configuration, seed URLs, and category taxonomy for the IOB loan scraper."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

BASE_URL = "https://www.iob.bank.in"
EN_HOME_URL = "https://www.iob.bank.in/en/"
ROBOTS_URL = "https://www.iob.bank.in/robots.txt"
SITEMAP_URL = "https://www.iob.bank.in/sitemap.xml"

ALLOWED_HOSTS = ("www.iob.bank.in", "iob.bank.in")

DEFAULT_USER_AGENT = "CredVaniAIBot/1.0 (+https://www.iob.bank.in/en/; respectful public loan data indexing)"

# CredVaniAI canonical loan categories (matches existing bank snapshots & DB schema)
CATEGORIES: List[Tuple[str, str]] = [
    ("home", "Home Loans"),
    ("personal", "Personal Loans"),
    ("education", "Education Loans"),
    ("vehicle", "Vehicle Loans"),
    ("business", "Business / MSME Loans"),
    ("gold", "Gold / Jewel Loans"),
    ("lap", "Loan Against Property"),
    ("credit_line", "Credit Cards / Credit Lines"),
    ("women", "Women-Focused Loans"),
    ("disability", "Loans for Persons with Disabilities"),
    ("agriculture", "Agriculture / KCC Loans"),
    ("other", "Other Loan Schemes"),
]

CATEGORY_LABELS: Dict[str, str] = dict(CATEGORIES)

# Hub and directory pages used for internal link discovery
HUB_SEED_URLS: List[Tuple[str, str]] = [
    ("https://www.iob.bank.in/en/", "other"),
    ("https://www.iob.bank.in/en/home-loan", "home"),
    ("https://www.iob.bank.in/en/home-loan-mortgages", "lap"),
    ("https://www.iob.bank.in/en/iob-personal-loans", "personal"),
    ("https://www.iob.bank.in/en/iob-vehicle-loans", "vehicle"),
    ("https://www.iob.bank.in/en/education-loans", "education"),
    ("https://www.iob.bank.in/en/msme-credit-schemes-at-a-glance", "business"),
    ("https://www.iob.bank.in/en/msme-schemes", "business"),
    ("https://www.iob.bank.in/en/agriculture-credit", "agriculture"),
    ("https://www.iob.bank.in/en/loans-and-advances", "business"),
    ("https://www.iob.bank.in/en/various-government-schemes", "other"),
]

# Known official IOB product pages (ensures high recall across all categories even when hub nav rearranges)
PRODUCT_SEED_URLS: List[Tuple[str, str]] = [
    # Home Loans
    ("https://www.iob.bank.in/en/housing-loan-subhagruha", "home"),
    ("https://www.iob.bank.in/en/home-advantage", "home"),
    ("https://www.iob.bank.in/en/home-decor", "home"),
    ("https://www.iob.bank.in/en/home-improvement-scheme", "home"),
    ("https://www.iob.bank.in/en/housing-loan-elm-u", "home"),
    ("https://www.iob.bank.in/en/housing-loan-for-corporates", "home"),
    # Personal Loans
    ("https://www.iob.bank.in/en/personal-loans", "personal"),
    ("https://www.iob.bank.in/en/consumer-durable-loan", "personal"),
    ("https://www.iob.bank.in/en/elite-consumer-durable-loan", "personal"),
    ("https://www.iob.bank.in/en/iob-sb-pensioner", "personal"),
    ("https://www.iob.bank.in/en/iob-sixty-plus-non-pensioner", "personal"),
    # Education Loans
    ("https://www.iob.bank.in/en/iob-vidya-shrest", "education"),
    ("https://www.iob.bank.in/en/iob-career-dreams", "education"),
    ("https://www.iob.bank.in/en/iob-skill-loan", "education"),
    ("https://www.iob.bank.in/en/Education-Loan-Vidyajyoti", "education"),
    # Vehicle Loans
    ("https://www.iob.bank.in/en/vehicle-loans", "vehicle"),
    ("https://www.iob.bank.in/en/iob-pink-wheels", "vehicle"),
    ("https://www.iob.bank.in/en/vehicle-loan-against-deposit", "vehicle"),
    # Gold / Jewel Loans
    ("https://www.iob.bank.in/en/jewel-loan", "gold"),
    ("https://www.iob.bank.in/en/iob-gold", "gold"),
    ("https://www.iob.bank.in/en/iob-cd-gold-formerly-cd-public", "gold"),
    ("https://www.iob.bank.in/en/loan-against-sovereign-gold-bond", "gold"),
    ("https://www.iob.bank.in/en/msme-gold", "gold"),
    # Loan Against Property / Mortgage / Securities
    ("https://www.iob.bank.in/en/loan-against-property", "lap"),
    ("https://www.iob.bank.in/en/mortgage-loan", "lap"),
    ("https://www.iob.bank.in/en/mortgages-liquirent-loan-against-rent-receivables", "lap"),
    ("https://www.iob.bank.in/en/loan-against-securities", "lap"),
    # Credit Cards / Credit Lines
    ("https://www.iob.bank.in/en/credit-card", "credit_line"),
    ("https://www.iob.bank.in/en/iob-merchant-credit-card-m-card", "credit_line"),
    # Women-Focused
    ("https://www.iob.bank.in/en/IOB-Mahila-Samriddhi", "women"),
    ("https://www.iob.bank.in/en/IOB-STHREE-SHAKTHI-YOJANA", "women"),
    # Business / MSME
    ("https://www.iob.bank.in/en/IOB-Pragathi", "business"),
    ("https://www.iob.bank.in/en/IOB-Tejas", "business"),
    ("https://www.iob.bank.in/en/IOB-MSME-Easy", "business"),
    ("https://www.iob.bank.in/en/IOB-MSME-Machinery", "business"),
    ("https://www.iob.bank.in/en/msme-machinery-add-on", "business"),
    ("https://www.iob.bank.in/en/MSME-INSTA-FUND", "business"),
    ("https://www.iob.bank.in/en/msme-cash-flow-based-lending", "business"),
    ("https://www.iob.bank.in/en/IOB-e-GST", "business"),
    ("https://www.iob.bank.in/en/PRIME-MINISTER-MUDRA-YOJNA-PMMY", "business"),
    ("https://www.iob.bank.in/en/PM-Vishwakarma", "business"),
    ("https://www.iob.bank.in/en/Restructured-PM-SVANidhi-Scheme", "business"),
    ("https://www.iob.bank.in/en/MUTUAL-CREDIT-GUARANTEE-SCHEME-for-MSMEs", "business"),
    ("https://www.iob.bank.in/en/IOB-Guarantee-Plus", "business"),
    ("https://www.iob.bank.in/en/IOB-Hospital-And-Equipment-Finance-Scheme", "business"),
    ("https://www.iob.bank.in/en/IOB-CA-CHARTERED-ACCOUNTANTS", "business"),
    ("https://www.iob.bank.in/en/SME-CONTRACTOR", "business"),
    ("https://www.iob.bank.in/en/MSME-COMMERCIAL-VEHICLE-LOAN", "business"),
    ("https://www.iob.bank.in/en/IOB-SME-300-DAILY", "business"),
    ("https://www.iob.bank.in/en/PMSGMBY-Vendor-Financing-Scheme", "business"),
    ("https://www.iob.bank.in/en/AAJEVIKA-SAHAYATA-RIN", "business"),
    ("https://www.iob.bank.in/en/loans-for-professional-and-self-employed", "business"),
    ("https://www.iob.bank.in/en/iob-dealer-finance-scheme", "business"),
    ("https://www.iob.bank.in/en/export-credit", "business"),
    # Agriculture / Rural
    ("https://www.iob.bank.in/en/AGRI-MUDRA", "agriculture"),
    ("https://www.iob.bank.in/en/AGRI-POULTRY-FINANCE-TO-POULTRY-UNITS", "agriculture"),
    ("https://www.iob.bank.in/en/Agriculture-Cluster-Finance", "agriculture"),
    ("https://www.iob.bank.in/en/Agriculture-Infrastructure-Fund", "agriculture"),
    ("https://www.iob.bank.in/en/Bhumilakshmi", "agriculture"),
    ("https://www.iob.bank.in/en/CBG-under-SATAT", "agriculture"),
    ("https://www.iob.bank.in/en/DAIRY", "agriculture"),
    ("https://www.iob.bank.in/en/FARM-MECHANIZATION", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Agri-Transport-Yojana", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-FPO-Finance", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Harit-Kranti", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Krishi-Saral", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Krishi-Saral-Plus", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Krishi-Vriddhi", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Krishi-Vriddhi-Plus", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Matsya-Samridhi", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Urban-Horticulture-Yojana", "agriculture"),
    ("https://www.iob.bank.in/en/IOB-Warehouse-Receipt-Finance-Scheme", "agriculture"),
    ("https://www.iob.bank.in/en/JOINT-LIABILITY-GROUP", "agriculture"),
]

# Official IOB rate schedule & benchmark pages
RATE_SCHEDULE_URLS: List[str] = [
    "https://www.iob.bank.in/en/lending-rates-mclr",
    "https://www.iob.bank.in/en/Lending-Interest-Rates",
    "https://www.iob.bank.in/en/advance-jewel-loan-interest-rates",
]

# URL substrings indicating non-loan pages (never crawl as loan products)
EXCLUDED_URL_SUBSTRINGS: Tuple[str, ...] = (
    "/login",
    "/careers",
    "/tender",
    "/customer-care",
    "/customers-care",
    "/grievance",
    "/complaint",
    "/contact",
    "/about-us",
    "/investor",
    "/shareholder",
    "/press-release",
    "/financial-result",
    "/annual-report",
    "/rtis",
    "/vigilance",
    "/forex-rates",
    "/fcnr-rates",
    "/domestic-rates",
    "/domestic-nro-nre",
    "/floating-rate-deposits",
    "/term-deposit",
    "/savings-account",
    "/current-account",
    "/debit-card",
    "/generate-tds",
    "/nps-national-pension-system",
    "/iccw-",
    "/insurance-scheme",
    "/green-deposit",
    "/frsb-",
    "/gold-monetization",
    "/rates-at-a-glance",
    "/lending-rates-mclr",
    "/lending-interest-rates",
    "/advance-jewel-loan-interest-rates",
    "/checklist-for-msme-loans",
    "/msme-loan-application-status",
    "/msme-website",
    "/mudra-loan-application",
    "/apply-iob-e-gst-loan",
    "/credit-card-offers",
    "/download-forms",
    "/documents/",
    "/group/control_panel",
    "/c/",
    "/api/",
    "/search?",
    "/asset_publisher/",
    "/blog/-/blogs/",
    "mailto:",
    "tel:",
    "javascript:",
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
)

# URL substrings that indicate a page is likely a loan product or loan hub
LOAN_URL_KEYWORDS: Tuple[str, ...] = (
    "loan",
    "housing",
    "home-advantage",
    "home-decor",
    "home-improvement",
    "subhagruha",
    "vidya",
    "career-dreams",
    "skill-loan",
    "vehicle",
    "pink-wheels",
    "jewel",
    "gold",
    "swarna",
    "mortgage",
    "liquirent",
    "property",
    "msme",
    "mudra",
    "pmmy",
    "vishwakarma",
    "svanidhi",
    "pragathi",
    "tejas",
    "mahila",
    "sthree",
    "shakthi",
    "aajevika",
    "sme-",
    "krishi",
    "agri",
    "bhumilakshmi",
    "dairy",
    "poultry",
    "matsya",
    "horticulture",
    "farm-mechanization",
    "harit-kranti",
    "warehouse-receipt",
    "joint-liability",
    "fpo-finance",
    "satat",
    "credit-card",
    "m-card",
    "consumer-durable",
    "pensioner",
    "sixty-plus",
    "export-credit",
    "dealer-finance",
    "guarantee-plus",
    "hospital-and-equipment",
    "chartered-accountants",
    "vendor-financing",
    "credit-guarantee",
    "advance",
)

# Hub pages whose own body is primarily a directory rather than a single loan product
DIRECTORY_ONLY_SLUGS: Tuple[str, ...] = (
    "",
    "home",
    "home-loan",
    "home-loan-mortgages",
    "iob-personal-loans",
    "iob-vehicle-loans",
    "education-loans",
    "msme-credit-schemes-at-a-glance",
    "msme-schemes",
    "msme",
    "agri-rural",
    "agriculture-credit",
    "retail-loans",
    "corporate",
    "personal-banking",
    "various-government-schemes",
    "government-business",
    "loans-and-advances",
    "loans",
)


@dataclass
class IOBScraperConfig:
    """Runtime settings for respectful crawling and output generation."""

    base_url: str = BASE_URL
    en_home_url: str = EN_HOME_URL
    robots_url: str = ROBOTS_URL
    user_agent: str = DEFAULT_USER_AGENT
    timeout_seconds: float = 20.0
    min_delay_seconds: float = 0.65
    max_delay_seconds: float = 1.15
    max_retries: int = 3
    backoff_base_seconds: float = 1.0
    max_pages: int = 120
    respect_robots_txt: bool = True
    follow_discovered_links: bool = True
    max_pagination_pages: int = 5
    output_path: Path = field(default_factory=lambda: Path("backend/data/iob_bank.json"))
    errors_output_path: Path = field(default_factory=lambda: Path("backend/data/iob_bank_scrape_errors.json"))
