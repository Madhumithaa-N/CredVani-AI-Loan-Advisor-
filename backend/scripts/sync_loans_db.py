"""Manual/CLI runner to validate & synchronize bank loan datasets or trigger a live sync."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.database import Base, SessionLocal, engine, ensure_database_exists
from app.services.loan_sync import (
    BANK_SCRAPER_REGISTRY,
    hydrate_db_from_existing_snapshots,
    run_all_banks_sync,
)
from app.services.seed import seed_initial_data


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and sync CredVaniAI bank loan data to database.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run live bank scrapers before validating and updating DB (default: offline snapshot hydration).",
    )
    parser.add_argument(
        "--bank",
        type=str,
        default="all",
        help=f"Target bank code ({', '.join(BANK_SCRAPER_REGISTRY.keys())} or 'all').",
    )
    args = parser.parse_args()

    if args.bank != "all" and args.bank not in BANK_SCRAPER_REGISTRY:
        raise SystemExit(f"Invalid --bank '{args.bank}'. Expected one of: all, {', '.join(BANK_SCRAPER_REGISTRY.keys())}")

    ensure_database_exists()
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()

    bank_codes = None if args.bank == "all" else [args.bank]

    if args.live:
        result = run_all_banks_sync(bank_codes=bank_codes)
    else:
        db = SessionLocal()
        try:
            result = hydrate_db_from_existing_snapshots(db, bank_codes=bank_codes)
        finally:
            db.close()

    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
