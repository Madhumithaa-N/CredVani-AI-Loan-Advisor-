"""CLI entry point for the official Union Bank of India loan data extraction module."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.union_bank_pipeline import run_union_bank_scrape  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape official Union Bank of India loan products into CredVaniAI JSON schema.")
    parser.add_argument("--output", type=Path, default=BACKEND_ROOT / "data" / "union_bank_of_india.json")
    parser.add_argument("--error-log", type=Path, default=BACKEND_ROOT / "data" / "union_bank_scrape_errors.json")
    parser.add_argument("--categories", nargs="+", default=None, help="Optional list of category keys to restrict scraping.")
    parser.add_argument("--sitemap", action="store_true", help="Also discover loan URLs from sitemap.xml.")
    parser.add_argument("--navigation", action="store_true", help="Also discover loan URLs from /en/home and category hubs + pagination.")
    parser.add_argument("--subpages", action="store_true", help="Fetch per-product interest/fees/eligibility subpages.")
    parser.add_argument("--pdfs", action="store_true", help="Also parse linked product PDFs.")
    parser.add_argument("--timeout", type=int, default=15)
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--delay", type=float, default=0.35)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    output, errors = run_union_bank_scrape(
        output_path=args.output,
        error_log_path=args.error_log,
        categories=args.categories,
        discover_from_sitemap=args.sitemap,
        discover_from_navigation=args.navigation,
        fetch_subpages=args.subpages,
        fetch_product_pdfs=args.pdfs,
        timeout=args.timeout,
        retries=args.retries,
        delay=args.delay,
    )

    vr = output.validation_report
    print(f"Scraped {vr.total_unique_products} unique Union Bank of India products ({vr.total_category_product_tags} category-tagged memberships) -> {args.output}")
    print(f"URLs (unique): attempted={vr.unique_attempted_urls_count}, accessible={vr.unique_accessible_urls_count}, inaccessible={vr.unique_inaccessible_urls_count}")
    print("Category-wise report:")
    for key, entry in output.category_report.items():
        print(
            f"  - {key:12s} ({entry.label}): tagged={entry.products_tagged_in_category}, "
            f"primary={entry.primary_category_count}, status={entry.status}, "
            f"search={entry.search_status}, urls(acc/inacc/att)={entry.accessible_urls_count}/{entry.inaccessible_urls_count}/{entry.attempted_urls_count}"
        )
    if output.not_listed_categories:
        print(f"Categories not listed on official Union Bank of India pages: {output.not_listed_categories}")
    print(
        f"Record completeness: complete={vr.total_verified_complete}, partial={vr.total_partial}, "
        f"incomplete={vr.total_incomplete} | duplicates_merged={vr.duplicate_records_merged}, "
        f"rate_conflicts={len(vr.conflicting_interest_rates)}"
    )
    if vr.dataset_validation_errors:
        print(f"Dataset validation: FAILED ({len(vr.dataset_validation_errors)} errors)")
        for err in vr.dataset_validation_errors[:10]:
            print(f"  ! {err}")
    else:
        print("Dataset validation: PASSED (0 integrity errors)")
    print(f"Errors logged separately ({len(errors)}) -> {args.error_log}")
    return 0 if not vr.dataset_validation_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
