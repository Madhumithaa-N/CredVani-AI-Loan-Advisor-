"""CLI entry point to scrape official State Bank of India (SBI) loan pages and PDFs into JSON."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.sbi_pipeline import run_sbi_scrape


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape State Bank of India (SBI) official website & PDFs across CredVaniAI loan categories."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_ROOT / "data" / "sbi_loans.json",
        help="Destination JSON path (default: backend/data/sbi_loans.json)",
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
        help="Skip navigation menu and category hub auto-discovery.",
    )
    parser.add_argument(
        "--no-pdfs",
        action="store_true",
        help="Skip fetching secondary product PDFs linked inside product pages.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="HTTP request timeout in seconds (default: 15.0).",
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

    output = run_sbi_scrape(
        output_path=args.output,
        categories_filter=args.categories,
        enable_playwright_fallback=args.playwright,
        discover_from_sitemap=not args.no_sitemap,
        discover_from_navigation=not args.no_navigation,
        fetch_product_pdfs=not args.no_pdfs,
        timeout_seconds=args.timeout,
        max_retries=args.retries,
        delay_seconds=args.delay,
    )

    vr = output.validation_report
    print(
        f"Scraped {output.total_unique_products} unique SBI products "
        f"({output.total_category_product_tags} category-tagged memberships) -> {args.output}"
    )
    print(
        f"URLs (unique): attempted={vr.unique_attempted_urls_count}, "
        f"accessible={vr.unique_accessible_urls_count}, "
        f"inaccessible={vr.unique_inaccessible_urls_count} "
        f"(category-tagged inaccessible sum={vr.category_tagged_inaccessible_urls_sum})"
    )
    print("Category-wise report:")
    for cat, entry in output.category_report.items():
        print(
            f"  - {cat:12s} ({entry.label}): "
            f"Products Tagged in Category={entry.products_tagged_in_category}, "
            f"Primary Category Count={entry.primary_category_count}, "
            f"status={entry.status}, search={entry.search_status}, "
            f"urls(acc/inacc/att)={entry.accessible_urls_count}/{entry.inaccessible_urls_count}/{entry.attempted_urls_count}"
        )
    if output.zero_product_categories:
        print(f"Categories searched with 0 products: {output.zero_product_categories}")
    if output.not_listed_categories:
        print(f"Categories not listed on official SBI pages: {output.not_listed_categories}")
    if output.inaccessible_categories:
        print(f"Inaccessible categories (HTTP/WAF/CDN failure): {output.inaccessible_categories}")
    print(
        f"Age limits audit: verified={vr.verified_age_limits_count}, "
        f"not_applicable={vr.not_applicable_age_limits_count}, "
        f"missing={vr.missing_age_limits_count} | "
        f"incomplete_eligibility={len(vr.incomplete_eligibility_products)}"
    )
    print(
        f"Application statuses: {vr.application_status_counts} | "
        f"strict_db_sync_candidates={vr.strict_db_sync_candidates_count}"
    )
    print(
        f"Record completeness: complete={vr.total_verified_complete}, "
        f"partial={vr.total_partial}, incomplete={vr.total_incomplete} | "
        f"duplicates_merged={vr.duplicate_records_merged}, "
        f"invalid_links={len(vr.invalid_application_links)}, "
        f"rate_conflicts={len(vr.conflicting_interest_rates)}"
    )
    if vr.dataset_validation_errors:
        print(f"Dataset validation ERRORS ({len(vr.dataset_validation_errors)}): {vr.dataset_validation_errors}")
    else:
        print("Dataset validation: PASSED (0 integrity errors)")
    if output.errors:
        print(f"Non-fatal fetch/parse errors recorded: {len(output.errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
