"""Indian Overseas Bank (IOB) Loan Data Extraction package for CredVaniAI."""

from .config import IOBScraperConfig
from .models import BankLoanDataset, LoanProduct, ScrapeErrorRecord
from .pipeline import IOBLoanScraperPipeline

__all__ = [
    "IOBScraperConfig",
    "BankLoanDataset",
    "LoanProduct",
    "ScrapeErrorRecord",
    "IOBLoanScraperPipeline",
]
