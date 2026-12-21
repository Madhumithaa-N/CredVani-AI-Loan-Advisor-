"""CLI entry point to scrape official HDFC Bank loan pages and PDFs into JSON + separate error log."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.hdfc_pipeline import run_hdfc_scrape


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape HDFC Bank official website (hdfc.bank.in & homeloans.hdfc.bank.in) across CredVaniAI loan categories."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_ROOT / "data" / "hdfc_loans.json",
        help="Destination JSON path (default: backend/data/hdfc_loans.json)",
    )
    parser.add_argument(
        "--error-log",
        type=Path,
        default=BACKEND_ROOT / "data" / "hdfc_scrape_errors.json",
        help="Separate JSON log path for failed URLs and extraction errors (default: backend/data/hdfc_scrape_errors.json)",
    )
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=list(CREDVANIAI_CATEGORIES),
        default=None,
        help="Optional subset of CredVaniAI category slugs to scrape.",
    )
    parser.add_argument(
        "--playwright",
        action="store_true",
        help="Enable Playwright headless Chromium fallback for JS-rendered pages.",
    )
    parser.add_argument(
        "--no-sitemap",
        action="store_true",
        help="Skip XML sitemap auto-discovery.",
    )
    parser.add_argument(
        "--no-navigation",
        action="store_true",
        help="Skip navigation hub & pagination auto-discovery.",
    )
    parser.add_argument(
        "--no-subpages",
        action="store_true",
        help="Skip fetching supplemental /interest-rates-and-charges, /eligibility, and /documentation subpages.",
    )
    parser.add_argument(
        "--no-pdfs",
        action="store_true",
        help="Skip fetching product PDFs.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="HTTP request timeout in seconds (default: 20.0).",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=2,
        help="Bounded HTTP retry attempts per URL (default: 2).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.75,
        help="Polite delay in seconds between HTTP requests (default: 0.75).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable detailed INFO logging.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    output = run_hdfc_scrape(
        output_path=args.output,
        error_log_path=args.error_log,
        categories_filter=args.categories,
        enable_playwright_fallback=args.playwright,
        discover_from_sitemap=not args.no_sitemap,
        discover_from_navigation=not args.no_navigation,
        respect_robots_txt=True,
        fetch_product_pdfs=not args.no_pdfs,
        fetch_subpages=not args.no_subpages,
        timeout_seconds=args.timeout,
        max_retries=args.retries,
        delay_seconds=args.delay,
    )

    vr = output.validation_report
    print(
        f"Scraped {output.total_unique_products} unique HDFC Bank products "
        f"({output.total_category_product_tags} category-tagged memberships) -> {args.output}"
    )
    print(
        f"URLs (unique): attempted={vr.unique_attempted_urls_count}, "
        f"accessible={vr.unique_accessible_urls_count}, "
        f"inaccessible={vr.unique_inaccessible_urls_count}"
    )
    print("Category-wise report:")
    for cat, entry in output.category_report.items():
        print(
            f"  - {cat:12s} ({entry.label}): "
            f"tagged={entry.products_tagged_in_category}, "
            f"primary={entry.primary_category_count}, "
            f"status={entry.status}, search={entry.search_status}, "
            f"urls(acc/inacc/att)={entry.accessible_urls_count}/{entry.inaccessible_urls_count}/{entry.attempted_urls_count}"
        )
    if output.not_listed_categories:
        print(f"Categories not listed on official HDFC pages: {output.not_listed_categories}")
    if output.inaccessible_categories:
        print(f"Inaccessible categories: {output.inaccessible_categories}")
    print(
        f"Record completeness: complete={vr.total_verified_complete}, "
        f"partial={vr.total_partial}, incomplete={vr.total_incomplete} | "
        f"duplicates_merged={vr.duplicate_records_merged}, "
        f"rate_conflicts={len(vr.conflicting_interest_rates)}"
    )
    if vr.dataset_validation_errors:
        print(f"Dataset validation ERRORS ({len(vr.dataset_validation_errors)}): {vr.dataset_validation_errors}")
    else:
        print("Dataset validation: PASSED (0 integrity errors)")
    print(f"Errors logged separately ({len(output.errors)}) -> {args.error_log}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
