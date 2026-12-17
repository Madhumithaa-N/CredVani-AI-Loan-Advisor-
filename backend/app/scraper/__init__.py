"""Canara Bank official loan & credit card scraper package for CredVaniAI."""

from app.scraper.config import CATEGORY_LABELS, CREDVANIAI_CATEGORIES
from app.scraper.models import (
    CategoryReportEntry,
    IncompleteRecordEntry,
    IncompleteRecordsSummary,
    LoanProductRecord,
    ScraperOutput,
    ValidationReport,
)
from app.scraper.pipeline import CanaraBankScraper, run_canara_scrape, save_output_json, sync_scraped_to_db

__all__ = [
    "CATEGORY_LABELS",
    "CREDVANIAI_CATEGORIES",
    "CanaraBankScraper",
    "CategoryReportEntry",
    "IncompleteRecordEntry",
    "IncompleteRecordsSummary",
    "LoanProductRecord",
    "ScraperOutput",
    "ValidationReport",
    "run_canara_scrape",
    "save_output_json",
    "sync_scraped_to_db",
]
