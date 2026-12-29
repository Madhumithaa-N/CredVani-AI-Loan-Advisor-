#!/usr/bin/env python3
"""CLI entry point for the Indian Overseas Bank (IOB) Loan Data Extraction module."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Allow running directly as `python backend/scripts/scrape_iob.py`
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.iob_scraper import IOBLoanScraperPipeline, IOBScraperConfig


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Scrape and validate loan products from Indian Overseas Bank (https://www.iob.bank.in/en/)."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("backend/data/iob_bank.json"),
        help="Path for validated loan JSON output (default: backend/data/iob_bank.json).",
    )
    parser.add_argument(
        "--errors-output",
        type=Path,
        default=Path("backend/data/iob_bank_scrape_errors.json"),
        help="Path for failed URLs and extraction errors JSON (default: backend/data/iob_bank_scrape_errors.json).",
    )
    parser.add_argument("--delay", type=float, default=0.5, help="Minimum delay in seconds between requests.")
    parser.add_argument("--timeout", type=float, default=20.0, help="HTTP request timeout in seconds.")
    parser.add_argument("--max-pages", type=int, default=120, help="Maximum product pages to fetch.")
    parser.add_argument("--no-discovery", action="store_true", help="Only fetch curated seed URLs without hub crawling.")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    config = IOBScraperConfig(
        min_delay_seconds=max(0.25, args.delay),
        max_delay_seconds=max(0.5, args.delay + 0.45),
        timeout_seconds=args.timeout,
        max_pages=args.max_pages,
        follow_discovered_links=not args.no_discovery,
        output_path=args.output,
        errors_output_path=args.errors_output,
    )

    pipeline = IOBLoanScraperPipeline(config)
    dataset = pipeline.run()

    print(
        f"Done! Extracted {dataset.total_products} unique validated IOB loan products "
        f"({dataset.validation_report['strict_db_sync_candidates_count']} strict DB sync eligible, "
        f"{len(dataset.errors)} logged errors)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
