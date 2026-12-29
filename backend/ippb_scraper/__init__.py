"""India Post Payments Bank (IPPB) Loan Referral Services extraction package for CredVaniAI."""

from .config import IPPBScraperConfig
from .models import BankLoanDataset, LoanProduct, ScrapeErrorRecord
from .pipeline import IPPBLoanScraperPipeline

__all__ = [
    "IPPBScraperConfig",
    "BankLoanDataset",
    "LoanProduct",
    "ScrapeErrorRecord",
    "IPPBLoanScraperPipeline",
]
