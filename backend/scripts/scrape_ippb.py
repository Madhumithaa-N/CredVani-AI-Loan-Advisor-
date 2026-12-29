#!/usr/bin/env python3
"""CLI entry point for the India Post Payments Bank (IPPB) Loan Referral Services scraper."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.ippb_scraper import IPPBLoanScraperPipeline, IPPBScraperConfig


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract and validate IPPB Loan Referral Services from https://ippbonline.bank.in/web/ippb/loan-referral-services."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("backend/data/ippb_loans.json"),
        help="Path for validated JSON output (default: backend/data/ippb_loans.json; avoids overwriting existing sbi_loans.json).",
    )
    parser.add_argument(
        "--errors-output",
        type=Path,
        default=Path("backend/data/ippb_scrape_errors.json"),
        help="Path for failed URLs and extraction errors JSON (default: backend/data/ippb_scrape_errors.json).",
    )
    parser.add_argument("--delay", type=float, default=0.5, help="Minimum delay in seconds between requests.")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP timeout in seconds.")
    parser.add_argument("--max-pages", type=int, default=40, help="Maximum loan referral pages to fetch.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    config = IPPBScraperConfig(
        min_delay_seconds=max(0.25, args.delay),
        max_delay_seconds=max(0.5, args.delay + 0.45),
        timeout_seconds=args.timeout,
        max_pages=args.max_pages,
        output_path=args.output,
        errors_output_path=args.errors_output,
    )

    pipeline = IPPBLoanScraperPipeline(config)
    dataset = pipeline.run()

    print(
        f"Done! Extracted {dataset.total_products} unique validated IPPB loan referral products "
        f"({len(dataset.errors)} logged errors) -> {config.output_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
