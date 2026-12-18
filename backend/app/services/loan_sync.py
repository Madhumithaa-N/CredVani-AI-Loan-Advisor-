"""Validation-gated background bank scraping, change detection, deduplication, and DB sync service."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.database import SessionLocal
from app.models.models import (
    BankSyncStatus,
    LoanCategory,
    LoanProduct,
    LoanProductHistory,
    LoanProductSyncRecord,
)
from app.scraper.config import (
    ALLOWED_HOSTS as CANARA_ALLOWED_HOSTS,
    CATEGORY_LABELS,
    CREDVANIAI_CATEGORIES,
)
from app.scraper.dedup import canonicalize_url as canara_canonicalize_url
from app.scraper.icici_config import (
    ICICI_ALLOWED_HOSTS,
    ICICI_ALLOWED_SUFFIXES,
    ICICI_BANK_NAME,
)
from app.scraper.icici_parser import icici_canonicalize_url
from app.scraper.icici_pipeline import run_icici_scrape
from app.scraper.models import LoanProductRecord, ScraperOutput
from app.scraper.pipeline import load_output_json, run_canara_scrape, save_output_json
from app.scraper.sbi_config import (
    SBI_ALLOWED_HOSTS,
    SBI_ALLOWED_SUFFIXES,
    SBI_BANK_NAME,
)
from app.scraper.sbi_parser import sbi_canonicalize_url
from app.scraper.sbi_pipeline import run_sbi_scrape
from app.scraper.validator import validate_loan_record, validate_scraper_output

logger = logging.getLogger(__name__)

_SYNC_EXECUTION_LOCK = threading.Lock()


class SyncValidationError(RuntimeError):
    """Raised when scraped dataset fails integrity/validation checks before persistence."""


@dataclass(frozen=True)
class BankScraperSpec:
    bank_code: str
    bank_name: str
    lender_aliases: Tuple[str, ...]
    snapshot_filename: str
    runner: Callable[..., ScraperOutput]
    allowed_hosts: Optional[FrozenSet[str]]
    allowed_suffixes: Optional[Tuple[str, ...]]
    canonicalize_fn: Callable[[str], str]


BANK_SCRAPER_REGISTRY: Dict[str, BankScraperSpec] = {
    "sbi": BankScraperSpec(
        bank_code="sbi",
        bank_name=SBI_BANK_NAME,
        lender_aliases=("State Bank of India", "State Bank of India (SBI)", "SBI"),
        snapshot_filename="sbi_loans.json",
        runner=run_sbi_scrape,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
        canonicalize_fn=sbi_canonicalize_url,
    ),
    "canarabank": BankScraperSpec(
        bank_code="canarabank",
        bank_name="Canara Bank",
        lender_aliases=("Canara Bank",),
        snapshot_filename="canarabank_loans.json",
        runner=run_canara_scrape,
        allowed_hosts=CANARA_ALLOWED_HOSTS,
        allowed_suffixes=None,
        canonicalize_fn=canara_canonicalize_url,
    ),
    "icici": BankScraperSpec(
        bank_code="icici",
        bank_name=ICICI_BANK_NAME,
        lender_aliases=("ICICI Bank", "ICICI"),
        snapshot_filename="icici_loans.json",
        runner=run_icici_scrape,
        allowed_hosts=ICICI_ALLOWED_HOSTS,
        allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
        canonicalize_fn=icici_canonicalize_url,
    ),
}


def get_scraper_data_dir() -> Path:
    configured = os.getenv("SCRAPER_DATA_DIR", "").strip()
    base = Path(configured).resolve() if configured else (Path(__file__).resolve().parent.parent.parent / "data").resolve()
    base.mkdir(parents=True, exist_ok=True)
    return base


def resolve_snapshot_path(spec: BankScraperSpec, data_dir: Optional[Path] = None) -> Path:
    root = (data_dir or get_scraper_data_dir()).resolve()
    candidate = (root / spec.snapshot_filename).resolve()
    # Path confinement guard
    candidate.relative_to(root)
    return candidate


def _ensure_loan_categories(db: Session) -> Dict[str, LoanCategory]:
    cat_map: Dict[str, LoanCategory] = {}
    for slug in CREDVANIAI_CATEGORIES:
        cat = db.query(LoanCategory).filter_by(category_slug=slug).first()
        if not cat:
            cat = LoanCategory(
                category_slug=slug,
                category_name=CATEGORY_LABELS.get(slug, slug.replace("_", " ").title()),
                description=f"Official {CATEGORY_LABELS.get(slug, slug)} offerings.",
                icon="Sprout" if slug == "agriculture" else "Landmark",
                status="active",
            )
            db.add(cat)
            db.flush()
        cat_map[slug] = cat
    return cat_map


def _is_valid_http_url(url: Optional[str]) -> bool:
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _normalize_float(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return round(num, digits)


def _clean_text_field(val: Optional[str], max_len: int) -> Optional[str]:
    if not val:
        return None
    cleaned = " ".join(str(val).split()).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def _extract_canonical_record_payload(
    spec: BankScraperSpec,
    item: LoanProductRecord,
    existing_loan: Optional[LoanProduct] = None,
) -> Optional[Dict[str, Any]]:
    """
    Validate and normalize a scraped LoanProductRecord for DB sync.
    Never overwrites valid existing fields with missing, null, or placeholder values.
    """
    loan_name = _clean_text_field(item.loan_name, 180)
    if not loan_name:
        return None
    if item.primary_category not in CREDVANIAI_CATEGORIES:
        return None

    primary_src = item.source_urls[0] if item.source_urls else None
    if not _is_valid_http_url(primary_src):
        return None
    canonical_url = spec.canonicalize_fn(primary_src)[:500]
    official_url = primary_src.strip()[:500]

    min_rate = _normalize_float(item.interest_rate.min_rate_pct, 4)
    max_rate = _normalize_float(item.interest_rate.max_rate_pct, 4)
    if min_rate is None or not (0.0 < min_rate <= 48.0):
        return None
    if max_rate is not None and (not (0.0 < max_rate <= 48.0) or max_rate < min_rate):
        max_rate = None

    max_amt = _normalize_float(item.loan_amount.max_amount_inr, 2)
    min_amt = _normalize_float(item.loan_amount.min_amount_inr, 2)
    if max_amt is None or max_amt <= 0:
        return None
    if min_amt is not None and (min_amt < 0 or min_amt > max_amt):
        min_amt = None

    # Preserve existing valid min_amount if incoming scrape did not disclose min_amount
    if min_amt is None:
        if existing_loan is not None and existing_loan.minimum_amount is not None:
            min_amt = round(float(existing_loan.minimum_amount), 2)
        else:
            min_amt = 0.0

    # Repayment tenure: preserve valid existing positive tenure when incoming scrape returns None
    max_tenure = item.repayment_tenure.max_months
    if max_tenure is None or not isinstance(max_tenure, int) or not (1 <= max_tenure <= 420):
        if existing_loan is not None and existing_loan.maximum_tenure and existing_loan.maximum_tenure > 0:
            max_tenure = int(existing_loan.maximum_tenure)
        else:
            max_tenure = 0

    # Processing fee: preserve existing non-placeholder fee if incoming scrape lacks one
    raw_fee = item.processing_fees or item.charges.processing_fees or item.charges.raw_text
    fee = _clean_text_field(raw_fee, 120)
    if not fee:
        if (
            existing_loan is not None
            and existing_loan.processing_fee
            and existing_loan.processing_fee.strip()
            and not existing_loan.processing_fee.lower().startswith("refer official")
        ):
            fee = existing_loan.processing_fee[:120]
        else:
            fee = "Refer official portal"

    # Eligibility criteria: preserve existing rich eligibility if incoming scrape is empty
    elig_parts = [str(x).strip() for x in (item.eligibility_criteria or []) if str(x).strip()]
    elig = "; ".join(elig_parts)[:2000] if elig_parts else None
    if not elig:
        if existing_loan is not None and existing_loan.eligibility_criteria:
            elig = existing_loan.eligibility_criteria[:2000]
        else:
            elig = f"Published on official {spec.bank_name} portal"

    eff_date = _clean_text_field(item.published_effective_date or item.interest_rate.effective_date, 64)
    benchmark = _clean_text_field(item.interest_rate.benchmark, 120)
    rate_type = _clean_text_field(item.interest_rate.rate_type, 64)

    hash_basis = {
        "bank_code": spec.bank_code,
        "loan_name": loan_name,
        "primary_category": item.primary_category,
        "interest_rate": min_rate,
        "interest_rate_max": max_rate,
        "rate_benchmark": benchmark,
        "rate_type": rate_type,
        "minimum_amount": min_amt,
        "maximum_amount": max_amt,
        "maximum_tenure": max_tenure,
        "processing_fee": fee,
        "eligibility_criteria": elig,
        "official_source_url": canonical_url,
        "published_effective_date": eff_date,
        "category_tags": sorted(set(item.category_tags or [item.primary_category])),
    }
    content_hash = hashlib.sha256(
        json.dumps(hash_basis, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    metadata_snapshot = {
        "product_id": item.product_id,
        "category_tags": list(item.category_tags or []),
        "rate_slabs": item.interest_rate.rate_slabs[:8] if item.interest_rate.rate_slabs else [],
        "spread_pct": item.interest_rate.spread_pct,
        "application_status": item.application_info.application_status,
        "official_application_url": item.application_info.official_application_url,
        "data_completeness_status": item.data_completeness_status,
    }

    return {
        "loan_name": loan_name,
        "primary_category": item.primary_category,
        "interest_rate": min_rate,
        "interest_rate_max": max_rate,
        "rate_benchmark": benchmark,
        "rate_type": rate_type,
        "minimum_amount": min_amt,
        "maximum_amount": max_amt,
        "maximum_tenure": max_tenure,
        "eligibility_criteria": elig,
        "processing_fee": fee,
        "official_source_url": official_url,
        "canonical_source_url": canonical_url,
        "published_effective_date": eff_date,
        "strict_db_sync_eligible": bool(item.strict_db_sync_eligible),
        "content_hash": content_hash,
        "raw_metadata_json": json.dumps(metadata_snapshot, ensure_ascii=False),
    }


def _find_existing_loan_and_sync(
    db: Session,
    spec: BankScraperSpec,
    item: LoanProductRecord,
    canonical_url: str,
) -> Tuple[Optional[LoanProduct], Optional[LoanProductSyncRecord]]:
    sync_rec = (
        db.query(LoanProductSyncRecord)
        .filter_by(bank_code=spec.bank_code, external_product_id=item.product_id[:120])
        .first()
    )
    if sync_rec and sync_rec.loan_product:
        return sync_rec.loan_product, sync_rec

    sync_by_url = (
        db.query(LoanProductSyncRecord)
        .filter_by(bank_code=spec.bank_code, canonical_source_url=canonical_url)
        .first()
    )
    if sync_by_url and sync_by_url.loan_product:
        return sync_by_url.loan_product, sync_by_url

    loan_name_clean = _clean_text_field(item.loan_name, 180)
    if loan_name_clean:
        candidates = (
            db.query(LoanProduct)
            .filter(
                LoanProduct.lender_name.in_(spec.lender_aliases),
                LoanProduct.loan_name == loan_name_clean,
            )
            .all()
        )
        for cand in candidates:
            if cand.sync_record is None:
                return cand, None

    return None, None


def _build_change_summary(
    existing_loan: LoanProduct,
    existing_sync: Optional[LoanProductSyncRecord],
    payload: Dict[str, Any],
) -> str:
    diffs: List[str] = []
    if round(float(existing_loan.interest_rate), 4) != round(float(payload["interest_rate"]), 4):
        diffs.append(f"interest_rate: {existing_loan.interest_rate} -> {payload['interest_rate']}")
    if round(float(existing_loan.minimum_amount), 2) != round(float(payload["minimum_amount"]), 2):
        diffs.append(f"minimum_amount: {float(existing_loan.minimum_amount)} -> {payload['minimum_amount']}")
    if round(float(existing_loan.maximum_amount), 2) != round(float(payload["maximum_amount"]), 2):
        diffs.append(f"maximum_amount: {float(existing_loan.maximum_amount)} -> {payload['maximum_amount']}")
    if int(existing_loan.maximum_tenure) != int(payload["maximum_tenure"]):
        diffs.append(f"maximum_tenure: {existing_loan.maximum_tenure} -> {payload['maximum_tenure']}")
    if (existing_loan.processing_fee or "") != payload["processing_fee"]:
        diffs.append("processing_fee updated")
    if (existing_loan.eligibility_criteria or "") != payload["eligibility_criteria"]:
        diffs.append("eligibility_criteria updated")
    if (existing_loan.official_source_url or "") != payload["official_source_url"]:
        diffs.append("official_source_url updated")
    prev_eff = existing_sync.published_effective_date if existing_sync else None
    if prev_eff != payload["published_effective_date"]:
        diffs.append(f"effective_date: {prev_eff} -> {payload['published_effective_date']}")
    if not diffs:
        diffs.append("metadata/category tags updated")
    return "; ".join(diffs)


def validate_output_for_sync(spec: BankScraperSpec, output: ScraperOutput) -> List[str]:
    errors = validate_scraper_output(
        output,
        allowed_hosts=spec.allowed_hosts,
        allowed_suffixes=spec.allowed_suffixes,
    )
    if not output.products:
        errors.append(f"Scraper produced 0 products for bank '{spec.bank_code}'.")
    return errors


def sync_validated_output_to_db(
    db: Session,
    spec: BankScraperSpec,
    output: ScraperOutput,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """
    Validate dataset integrity first, detect per-record changes, avoid duplicates,
    preserve history on modifications, and never overwrite valid DB rows with invalid/missing data.
    """
    errors = validate_output_for_sync(spec, output)
    if errors:
        raise SyncValidationError(f"Validation failed for {spec.bank_code}: {'; '.join(errors[:5])}")

    sync_ts = now or datetime.now(timezone.utc)
    cat_map = _ensure_loan_categories(db)

    stats = {
        "total_extracted": len(output.products),
        "inserted": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped_invalid": 0,
    }

    seen_hashes_or_ids: set[str] = set()

    for item in output.products:
        if item.product_id in seen_hashes_or_ids:
            stats["skipped_invalid"] += 1
            continue
        seen_hashes_or_ids.add(item.product_id)

        validate_loan_record(
            item,
            allowed_hosts=spec.allowed_hosts,
            allowed_suffixes=spec.allowed_suffixes,
        )
        primary_src = item.source_urls[0] if item.source_urls else ""
        canonical_url = spec.canonicalize_fn(primary_src)[:500] if _is_valid_http_url(primary_src) else ""

        existing_loan, existing_sync = (
            _find_existing_loan_and_sync(db, spec, item, canonical_url)
            if canonical_url
            else (None, None)
        )

        payload = _extract_canonical_record_payload(spec, item, existing_loan=existing_loan)
        if payload is None:
            stats["skipped_invalid"] += 1
            continue

        cat_obj = cat_map.get(payload["primary_category"])
        if not cat_obj:
            stats["skipped_invalid"] += 1
            continue

        if existing_loan is not None and existing_sync is not None:
            if existing_sync.content_hash == payload["content_hash"]:
                existing_sync.last_seen_at = sync_ts
                stats["unchanged"] += 1
                continue

            change_summary = _build_change_summary(existing_loan, existing_sync, payload)
            db.add(
                LoanProductHistory(
                    loan_id=existing_loan.loan_id,
                    bank_code=spec.bank_code,
                    external_product_id=item.product_id[:120],
                    previous_interest_rate=existing_loan.interest_rate,
                    new_interest_rate=payload["interest_rate"],
                    previous_min_amount=existing_loan.minimum_amount,
                    new_min_amount=Decimal(str(payload["minimum_amount"])),
                    previous_max_amount=existing_loan.maximum_amount,
                    new_max_amount=Decimal(str(payload["maximum_amount"])),
                    previous_tenure=existing_loan.maximum_tenure,
                    new_tenure=payload["maximum_tenure"],
                    previous_processing_fee=existing_loan.processing_fee,
                    new_processing_fee=payload["processing_fee"],
                    previous_effective_date=existing_sync.published_effective_date,
                    new_effective_date=payload["published_effective_date"],
                    change_summary=change_summary,
                    changed_at=sync_ts,
                )
            )

            existing_loan.category_id = cat_obj.category_id
            existing_loan.lender_name = spec.bank_name[:150]
            existing_loan.loan_name = payload["loan_name"]
            existing_loan.interest_rate = payload["interest_rate"]
            existing_loan.minimum_amount = Decimal(str(payload["minimum_amount"]))
            existing_loan.maximum_amount = Decimal(str(payload["maximum_amount"]))
            existing_loan.maximum_tenure = payload["maximum_tenure"]
            existing_loan.eligibility_criteria = payload["eligibility_criteria"]
            existing_loan.processing_fee = payload["processing_fee"]
            existing_loan.official_source_url = payload["official_source_url"]
            existing_loan.last_verified_at = sync_ts

            existing_sync.external_product_id = item.product_id[:120]
            existing_sync.canonical_source_url = payload["canonical_source_url"]
            existing_sync.content_hash = payload["content_hash"]
            existing_sync.interest_rate_max = payload["interest_rate_max"]
            existing_sync.rate_benchmark = payload["rate_benchmark"]
            existing_sync.rate_type = payload["rate_type"]
            existing_sync.published_effective_date = payload["published_effective_date"]
            existing_sync.strict_db_sync_eligible = payload["strict_db_sync_eligible"]
            existing_sync.raw_metadata_json = payload["raw_metadata_json"]
            existing_sync.last_seen_at = sync_ts
            existing_sync.last_updated_at = sync_ts
            stats["updated"] += 1

        elif existing_loan is not None and existing_sync is None:
            # Attach sync tracking to a previously seeded/untracked row without creating duplicates
            existing_loan.category_id = cat_obj.category_id
            existing_loan.lender_name = spec.bank_name[:150]
            existing_loan.loan_name = payload["loan_name"]
            existing_loan.interest_rate = payload["interest_rate"]
            existing_loan.minimum_amount = Decimal(str(payload["minimum_amount"]))
            existing_loan.maximum_amount = Decimal(str(payload["maximum_amount"]))
            existing_loan.maximum_tenure = payload["maximum_tenure"]
            existing_loan.eligibility_criteria = payload["eligibility_criteria"]
            existing_loan.processing_fee = payload["processing_fee"]
            existing_loan.official_source_url = payload["official_source_url"]
            existing_loan.last_verified_at = sync_ts

            db.add(
                LoanProductSyncRecord(
                    loan_id=existing_loan.loan_id,
                    bank_code=spec.bank_code,
                    external_product_id=item.product_id[:120],
                    canonical_source_url=payload["canonical_source_url"],
                    content_hash=payload["content_hash"],
                    interest_rate_max=payload["interest_rate_max"],
                    rate_benchmark=payload["rate_benchmark"],
                    rate_type=payload["rate_type"],
                    published_effective_date=payload["published_effective_date"],
                    strict_db_sync_eligible=payload["strict_db_sync_eligible"],
                    raw_metadata_json=payload["raw_metadata_json"],
                    last_seen_at=sync_ts,
                    last_updated_at=sync_ts,
                )
            )
            stats["updated"] += 1

        else:
            new_loan = LoanProduct(
                category_id=cat_obj.category_id,
                lender_name=spec.bank_name[:150],
                loan_name=payload["loan_name"],
                interest_rate=payload["interest_rate"],
                minimum_amount=Decimal(str(payload["minimum_amount"])),
                maximum_amount=Decimal(str(payload["maximum_amount"])),
                maximum_tenure=payload["maximum_tenure"],
                eligibility_criteria=payload["eligibility_criteria"],
                processing_fee=payload["processing_fee"],
                official_source_url=payload["official_source_url"],
                last_verified_at=sync_ts,
            )
            db.add(new_loan)
            db.flush()

            db.add(
                LoanProductSyncRecord(
                    loan_id=new_loan.loan_id,
                    bank_code=spec.bank_code,
                    external_product_id=item.product_id[:120],
                    canonical_source_url=payload["canonical_source_url"],
                    content_hash=payload["content_hash"],
                    interest_rate_max=payload["interest_rate_max"],
                    rate_benchmark=payload["rate_benchmark"],
                    rate_type=payload["rate_type"],
                    published_effective_date=payload["published_effective_date"],
                    strict_db_sync_eligible=payload["strict_db_sync_eligible"],
                    raw_metadata_json=payload["raw_metadata_json"],
                    last_seen_at=sync_ts,
                    last_updated_at=sync_ts,
                )
            )
            stats["inserted"] += 1

    db.commit()
    return stats


def _get_or_create_bank_status(db: Session, spec: BankScraperSpec) -> BankSyncStatus:
    row = db.query(BankSyncStatus).filter_by(bank_code=spec.bank_code).first()
    if not row:
        row = BankSyncStatus(
            bank_code=spec.bank_code,
            bank_name=spec.bank_name[:150],
            status="idle",
        )
        db.add(row)
        db.flush()
    return row


def sync_bank_with_retries(
    bank_code: str,
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    data_dir: Optional[Path] = None,
    max_retries: Optional[int] = None,
    backoff_seconds: Optional[float] = None,
    next_scheduled_run_at: Optional[datetime] = None,
    persist_json: bool = True,
) -> Dict[str, Any]:
    """
    Execute a single bank's live scraping pipeline with retries, strict validation gating,
    atomic snapshot saving, DB synchronization, and persistent BankSyncStatus tracking.
    """
    if bank_code not in BANK_SCRAPER_REGISTRY:
        raise ValueError(f"Unknown bank_code: {bank_code}")

    spec = BANK_SCRAPER_REGISTRY[bank_code]
    settings = get_settings()
    retries = settings.LOAN_SYNC_MAX_RETRIES if max_retries is None else max_retries
    backoff = settings.LOAN_SYNC_RETRY_BACKOFF_SECONDS if backoff_seconds is None else backoff_seconds
    snapshot_path = resolve_snapshot_path(spec, data_dir=data_dir)

    attempt_ts = datetime.now(timezone.utc)
    db = session_factory()
    try:
        status_row = _get_or_create_bank_status(db, spec)
        status_row.status = "running"
        status_row.last_attempted_at = attempt_ts
        if next_scheduled_run_at is not None:
            status_row.next_scheduled_run_at = next_scheduled_run_at
        db.commit()
    finally:
        db.close()

    last_error: Optional[str] = None
    attempts_used = 0

    for attempt in range(retries + 1):
        attempts_used = attempt + 1
        try:
            logger.info(
                "Starting loan scrape for %s (attempt %d/%d)",
                spec.bank_name,
                attempts_used,
                retries + 1,
            )
            # Run without writing to disk first so failed/invalid scrapes never clobber valid JSON
            output = spec.runner(output_path=None)
            validation_errors = validate_output_for_sync(spec, output)
            if validation_errors:
                raise SyncValidationError(
                    f"Dataset validation rejected ({len(validation_errors)} error(s)): "
                    + "; ".join(validation_errors[:4])
                )

            if persist_json:
                save_output_json(output, snapshot_path)

            success_ts = datetime.now(timezone.utc)
            db = session_factory()
            try:
                stats = sync_validated_output_to_db(db, spec, output, now=success_ts)
                status_row = _get_or_create_bank_status(db, spec)
                status_row.status = "success"
                status_row.last_attempted_at = attempt_ts
                status_row.last_success_at = success_ts
                status_row.total_extracted = stats["total_extracted"]
                status_row.inserted_count = stats["inserted"]
                status_row.updated_count = stats["updated"]
                status_row.unchanged_count = stats["unchanged"]
                status_row.skipped_invalid_count = stats["skipped_invalid"]
                status_row.retry_count = attempt
                status_row.error_message = None
                status_row.sources_json = json.dumps(
                    {
                        "base_url": output.base_url,
                        "rate_sources": output.rate_sources[:20],
                        "snapshot_path": spec.snapshot_filename,
                        "generated_at": output.generated_at,
                    },
                    ensure_ascii=False,
                )
                if next_scheduled_run_at is not None:
                    status_row.next_scheduled_run_at = next_scheduled_run_at
                db.commit()
            finally:
                db.close()

            logger.info(
                "Completed sync for %s: extracted=%d inserted=%d updated=%d unchanged=%d skipped=%d",
                spec.bank_name,
                stats["total_extracted"],
                stats["inserted"],
                stats["updated"],
                stats["unchanged"],
                stats["skipped_invalid"],
            )
            return {
                "bank_code": spec.bank_code,
                "bank_name": spec.bank_name,
                "status": "success",
                "retries_used": attempt,
                **stats,
            }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            logger.exception(
                "Loan sync attempt %d/%d failed for %s: %s",
                attempts_used,
                retries + 1,
                spec.bank_name,
                last_error,
            )
            if attempt < retries and backoff > 0:
                sleep_for = backoff * (2**attempt)
                time.sleep(sleep_for)

    db = session_factory()
    try:
        status_row = _get_or_create_bank_status(db, spec)
        status_row.status = "failed"
        status_row.last_attempted_at = attempt_ts
        status_row.retry_count = retries
        status_row.error_message = (last_error or "Unknown scraping error")[:1800]
        if next_scheduled_run_at is not None:
            status_row.next_scheduled_run_at = next_scheduled_run_at
        db.commit()
    finally:
        db.close()

    return {
        "bank_code": spec.bank_code,
        "bank_name": spec.bank_name,
        "status": "failed",
        "retries_used": attempts_used - 1,
        "error": last_error,
    }


def run_all_banks_sync(
    *,
    session_factory: Callable[[], Session] = SessionLocal,
    bank_codes: Optional[Sequence[str]] = None,
    data_dir: Optional[Path] = None,
    max_retries: Optional[int] = None,
    backoff_seconds: Optional[float] = None,
    next_scheduled_run_at: Optional[datetime] = None,
    persist_json: bool = True,
) -> Dict[str, Any]:
    """
    Execute all configured bank scrapers sequentially inside an execution lock so
    overlapping triggers cannot run duplicate concurrent sync jobs.
    """
    if not _SYNC_EXECUTION_LOCK.acquire(blocking=False):
        logger.warning("Skipping bank loan sync trigger because a sync cycle is already running.")
        return {"skipped": True, "reason": "sync_already_in_progress", "results": {}}

    try:
        targets = list(bank_codes) if bank_codes is not None else list(BANK_SCRAPER_REGISTRY.keys())
        results: Dict[str, Any] = {}
        for code in targets:
            results[code] = sync_bank_with_retries(
                code,
                session_factory=session_factory,
                data_dir=data_dir,
                max_retries=max_retries,
                backoff_seconds=backoff_seconds,
                next_scheduled_run_at=next_scheduled_run_at,
                persist_json=persist_json,
            )
        return {"skipped": False, "results": results}
    finally:
        _SYNC_EXECUTION_LOCK.release()


def hydrate_db_from_existing_snapshots(
    db: Session,
    *,
    bank_codes: Optional[Sequence[str]] = None,
    data_dir: Optional[Path] = None,
    next_scheduled_run_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Fast offline hydration of CredVaniAI_DB from pre-validated *_loans.json snapshots
    without performing any network calls. Safe to run on application startup.
    """
    targets = list(bank_codes) if bank_codes is not None else list(BANK_SCRAPER_REGISTRY.keys())
    summary: Dict[str, Any] = {}
    for code in targets:
        if code not in BANK_SCRAPER_REGISTRY:
            continue
        spec = BANK_SCRAPER_REGISTRY[code]
        snap_path = resolve_snapshot_path(spec, data_dir=data_dir)
        status_row = _get_or_create_bank_status(db, spec)
        if next_scheduled_run_at is not None:
            status_row.next_scheduled_run_at = next_scheduled_run_at
        if not snap_path.exists():
            db.commit()
            summary[code] = {"status": "snapshot_missing"}
            continue
        try:
            output = load_output_json(snap_path)
            now = datetime.now(timezone.utc)
            stats = sync_validated_output_to_db(db, spec, output, now=now)
            status_row = _get_or_create_bank_status(db, spec)
            if status_row.status == "idle":
                status_row.status = "success"
            if status_row.last_success_at is None:
                status_row.last_success_at = now
            status_row.total_extracted = stats["total_extracted"]
            status_row.inserted_count = stats["inserted"]
            status_row.updated_count = stats["updated"]
            status_row.unchanged_count = stats["unchanged"]
            status_row.skipped_invalid_count = stats["skipped_invalid"]
            status_row.sources_json = json.dumps(
                {
                    "base_url": output.base_url,
                    "rate_sources": output.rate_sources[:20],
                    "snapshot_path": spec.snapshot_filename,
                    "generated_at": output.generated_at,
                },
                ensure_ascii=False,
            )
            db.commit()
            summary[code] = {"status": "hydrated", **stats}
        except Exception as exc:
            db.rollback()
            logger.warning("Failed to hydrate snapshot for %s: %s", code, exc)
            summary[code] = {"status": "error", "error": str(exc)}
    return summary


def update_next_scheduled_run_at(db: Session, next_run_at: Optional[datetime]) -> None:
    if next_run_at is None:
        return
    for spec in BANK_SCRAPER_REGISTRY.values():
        row = _get_or_create_bank_status(db, spec)
        row.next_scheduled_run_at = next_run_at
    db.commit()
