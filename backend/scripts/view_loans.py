"""Schema-aligned CLI viewer for CredVaniAI scraped bank loan datasets (SBI & Canara Bank)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.models import ScraperOutput


def format_product_summary(output: ScraperOutput, category: Optional[str] = None, search: Optional[str] = None) -> str:
    lines = [
        f"Bank: {output.bank} ({output.total_unique_products} unique products)",
        f"Global Rate Benchmarks: {output.rate_benchmarks}",
    ]
    cat_q = (category or "").strip().lower()
    search_q = (search or "").strip().lower()

    matched = 0
    for prod in output.products:
        cats_low = [c.lower() for c in ([prod.primary_category] + list(prod.category_tags))]
        if cat_q and cat_q not in cats_low:
            continue
        if search_q and search_q not in prod.loan_name.lower() and search_q not in " ".join(cats_low):
            continue
        matched += 1
        ir = prod.interest_rate
        lines.extend(
            [
                "",
                f"Loan: {prod.loan_name}",
                f"Primary Category: {prod.primary_category}",
                f"Category Tags: {prod.category_tags}",
                f"Interest Rate: {ir.model_dump()}",
                f"Product Benchmark: {ir.benchmark}",
                f"Global Benchmarks: {output.rate_benchmarks}",
            ]
        )
    if matched == 0:
        lines.append("\nNo matching products found.")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect scraped CredVaniAI loan JSON using ScraperOutput schema.")
    parser.add_argument(
        "--file",
        type=Path,
        default=BACKEND_ROOT / "data" / "sbi_loans.json",
        help="Path to scraped JSON file (default: backend/data/sbi_loans.json)",
    )
    parser.add_argument("--category", type=str, default=None, help="Filter by category slug (e.g. home, personal).")
    parser.add_argument("--search", type=str, default=None, help="Optional substring filter on loan_name or categories.")
    args = parser.parse_args()

    payload = json.loads(args.file.read_text(encoding="utf-8"))
    output = ScraperOutput.model_validate(payload)
    print(format_product_summary(output, category=args.category, search=args.search))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
