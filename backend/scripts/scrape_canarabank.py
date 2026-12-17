"""CLI entry point to scrape Canara Bank official loan pages and PDFs into JSON."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.pipeline import run_canara_scrape, sync_scraped_to_db


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scrape Canara Bank official website & PDFs for all 11 CredVaniAI loan categories."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BACKEND_ROOT / "data" / "canarabank_loans.json",
        help="Destination JSON path (default: backend/data/canarabank_loans.json)",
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
        help="Skip sitemap/index auto-discovery and scrape curated official seeds only.",
    )
    parser.add_argument(
        "--no-pdfs",
        action="store_true",
        help="Skip fetching secondary product PDFs linked inside product pages.",
    )
    parser.add_argument(
        "--merge-existing",
        action="store_true",
        help="Merge newly scraped categories into an existing output JSON file without losing prior products.",
    )
    parser.add_argument(
        "--sync-db",
        action="store_true",
        help="Also upsert qualifying records into CredVaniAI_DB via SQLAlchemy.",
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

    output = run_canara_scrape(
        output_path=args.output,
        categories_filter=args.categories,
        enable_playwright_fallback=args.playwright,
        discover_from_sitemap=not args.no_sitemap,
        fetch_product_pdfs=not args.no_pdfs,
        merge_existing=args.merge_existing,
    )

    vr = output.validation_report
    print(
        f"Scraped {output.total_unique_products} unique Canara Bank products "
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
    if output.inaccessible_categories:
        print(f"Inaccessible categories (HTTP/WAF failure): {output.inaccessible_categories}")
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
    if output.incomplete_records_summary.by_missing_field:
        print(f"Missing high-priority fields: {output.incomplete_records_summary.by_missing_field}")
    if vr.dataset_validation_errors:
        print(f"Dataset validation ERRORS ({len(vr.dataset_validation_errors)}): {vr.dataset_validation_errors}")
    else:
        print("Dataset validation: PASSED (0 integrity errors)")
    if output.errors:
        print(f"Non-fatal fetch/parse errors recorded: {len(output.errors)}")

    if args.sync_db:
        count = sync_scraped_to_db(output)
        print(f"Upserted {count} products into CredVaniAI_DB.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
