"""Configuration and seed URLs for the India Post Payments Bank (IPPB) loan scraper."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

BASE_URL = "https://ippbonline.bank.in"
HUB_URL = "https://ippbonline.bank.in/web/ippb/loan-referral-services"
GRO_URL = "https://ippbonline.bank.in/web/ippb/gro-loan-referral-services"
ROBOTS_URL = "https://ippbonline.bank.in/robots.txt"

ALLOWED_HOSTS = ("ippbonline.bank.in", "www.ippbonline.bank.in")

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (compatible; CredVaniAIBot/1.0; +https://ippbonline.bank.in/web/ippb/loan-referral-services)"
)

# Canonical CredVaniAI category taxonomy
CATEGORIES: List[Tuple[str, str]] = [
    ("home", "Home Loans"),
    ("personal", "Personal Loans"),
    ("education", "Education Loans"),
    ("vehicle", "Vehicle Loans"),
    ("business", "Business / MSME Loans"),
    ("gold", "Gold Loans"),
    ("lap", "Loan Against Property"),
    ("credit_line", "Credit Cards / Credit Lines"),
    ("women", "Women-Focused Loans"),
    ("disability", "Loans for Persons with Disabilities"),
    ("agriculture", "Agriculture / KCC Loans"),
    ("other", "Other Loan Schemes"),
]

CATEGORY_LABELS: Dict[str, str] = dict(CATEGORIES)

# Known official IPPB loan referral pages (fallback seed + verified via hub link discovery)
LOAN_PAGE_SEEDS: List[Tuple[str, str]] = [
    ("https://ippbonline.bank.in/web/ippb/home-loan", "home"),
    ("https://ippbonline.bank.in/web/ippb/vehicle-loan", "vehicle"),
    ("https://ippbonline.bank.in/web/ippb/gold-loan", "gold"),
    ("https://ippbonline.bank.in/web/ippb/personal-loan", "personal"),
    ("https://ippbonline.bank.in/web/ippb/kcc-loan", "agriculture"),
    ("https://ippbonline.bank.in/web/ippb/business-loan", "business"),
]

EXCLUDED_PATH_TOKENS: Tuple[str, ...] = (
    "/hi/",
    "/mr/",
    "/ta/",
    "/te/",
    "/kn/",
    "/ml/",
    "/bn/",
    "/gu/",
    "/pa/",
    "/or/",
    "/as/",
    "/login",
    "/contact",
    "/career",
    "/tender",
    "/gro-loan-referral-services",
    "/loan-referral-services",
    "p_p_id=",
    "mailto:",
    "tel:",
    "javascript:",
)

LOAN_URL_KEYWORDS: Tuple[str, ...] = (
    "loan",
    "kcc",
    "credit",
    "lap",
    "mortgage",
    "mudra",
)


@dataclass
class IPPBScraperConfig:
    """Runtime settings for polite IPPB crawling and output persistence."""

    base_url: str = BASE_URL
    hub_url: str = HUB_URL
    gro_url: str = GRO_URL
    robots_url: str = ROBOTS_URL
    user_agent: str = DEFAULT_USER_AGENT
    timeout_seconds: float = 20.0
    min_delay_seconds: float = 0.65
    max_delay_seconds: float = 1.15
    max_retries: int = 3
    backoff_base_seconds: float = 1.0
    max_pages: int = 40
    max_pagination_pages: int = 5
    respect_robots_txt: bool = True
    follow_discovered_links: bool = True
    # Safe default avoids overwriting existing State Bank of India backend/data/sbi_loans.json
    output_path: Path = field(default_factory=lambda: Path("backend/data/ippb_loans.json"))
    errors_output_path: Path = field(default_factory=lambda: Path("backend/data/ippb_scrape_errors.json"))
