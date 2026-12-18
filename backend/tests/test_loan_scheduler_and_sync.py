"""Automated tests for 3-hour APScheduler loan sync, validation gating, change detection, retries, and chatbot isolation."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

# Ensure API module imports work cleanly on Linux without MSSQL ODBC installed
os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/credvani_scheduler_suite.db")
os.environ.setdefault("ENABLE_LOAN_SYNC_SCHEDULER", "false")
os.environ.setdefault("LOAN_SYNC_HYDRATE_JSON_ON_STARTUP", "false")

from app.db.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.models import (  # noqa: E402
    BankSyncStatus,
    LoanProduct,
    LoanProductHistory,
    LoanProductSyncRecord,
)
from app.scraper.models import (  # noqa: E402
    InterestRateInfo,
    LoanAmountRange,
    LoanProductRecord,
    RepaymentTenure,
    ScraperOutput,
)
from app.scraper.pipeline import _assemble_scraper_output, load_output_json  # noqa: E402
from app.services.loan_sync import (  # noqa: E402
    BANK_SCRAPER_REGISTRY,
    BankScraperSpec,
    hydrate_db_from_existing_snapshots,
    run_all_banks_sync,
    sync_bank_with_retries,
    sync_validated_output_to_db,
)
from app.services.scheduler import (  # noqa: E402
    LOAN_SYNC_JOB_ID,
    get_scheduler_status,
    start_loan_sync_scheduler,
    stop_loan_sync_scheduler,
)
from app.services.seed import seed_initial_data  # noqa: E402


def _make_sample_output(
    *,
    bank_slug: str = "sbi",
    bank_name: str = "State Bank of India",
    base_url: str = "https://sbi.bank.in",
    rate_min: float = 8.40,
    rate_max: float = 9.15,
    min_amt: float | None = 300000.0,
    max_amt: float | None = 50000000.0,
    max_months: int | None = 360,
    fee: str | None = "0.35% of loan amount (Min Rs. 2,000, Max Rs. 10,000)",
    eligibility: list[str] | None = None,
    effective_date: str | None = "2026-12-01",
    url: str = "https://sbi.bank.in/web/personal-banking/loans/home-loans/sbi-home-loan",
) -> ScraperOutput:
    rec = LoanProductRecord(
        product_id=f"{bank_slug}-regular-home-loan",
        bank=bank_slug,
        bank_name=bank_name,
        loan_name="SBI Regular Home Loan",
        primary_category="home",
        category_tags=["home"],
        description="Official repo-linked home loan scheme.",
        eligibility_criteria=eligibility if eligibility is not None else ["Resident Indian, Age 18-70, CIBIL 700+"],
        loan_amount=LoanAmountRange(min_amount_inr=min_amt, max_amount_inr=max_amt),
        interest_rate=InterestRateInfo(
            min_rate_pct=rate_min,
            max_rate_pct=rate_max,
            rate_type="Floating",
            benchmark="EBLR",
            effective_date=effective_date,
        ),
        repayment_tenure=RepaymentTenure(min_months=12, max_months=max_months),
        processing_fees=fee,
        source_urls=[url],
        published_effective_date=effective_date,
    )
    rec.compute_missing_fields()
    return _assemble_scraper_output(
        verified_at=datetime.now(timezone.utc).isoformat(),
        deduped=[rec],
        duplicates_merged=0,
        attempted_urls_by_cat={"home": [url]},
        accessible_urls_by_cat={"home": [url]},
        inaccessible_urls_by_cat={},
        errors=[],
        rate_benchmarks={"effective_date": effective_date},
        rate_sources=[url],
        all_conflicts=[],
        bank_label=bank_name,
        base_url=base_url,
    )


@pytest.fixture()
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "sync_test.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    SessionTesting = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionTesting()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    yield SessionTesting, tmp_path
    engine.dispose()


def test_registry_covers_all_integrated_banks():
    assert {"sbi", "canarabank", "icici"}.issubset(set(BANK_SCRAPER_REGISTRY.keys()))


def test_apscheduler_3_hour_interval_and_no_duplicate_jobs(isolated_db):
    SessionTesting, tmp_path = isolated_db
    lock_path = tmp_path / "sched.lock"
    stop_loan_sync_scheduler()
    try:
        sched1 = start_loan_sync_scheduler(
            interval_minutes=180,
            run_on_startup=False,
            session_factory=SessionTesting,
            use_process_lock=True,
            lock_file=lock_path,
        )
        assert sched1 is not None
        assert sched1.running

        # Repeated calls must reuse the exact same scheduler & job without duplicates
        sched2 = start_loan_sync_scheduler(
            interval_minutes=180,
            run_on_startup=False,
            session_factory=SessionTesting,
            use_process_lock=True,
            lock_file=lock_path,
        )
        assert sched2 is sched1
        jobs = sched1.get_jobs()
        assert len(jobs) == 1
        assert jobs[0].id == LOAN_SYNC_JOB_ID
        assert jobs[0].trigger.interval.total_seconds() == 180 * 60

        status = get_scheduler_status()
        assert status["running"] is True
        assert status["interval_minutes"] == 180
        assert status["scheduled_jobs_count"] == 1
        assert status["next_run_at"] is not None
    finally:
        stop_loan_sync_scheduler()


def test_change_detection_duplicate_prevention_and_history(isolated_db):
    SessionTesting, _ = isolated_db
    spec = BANK_SCRAPER_REGISTRY["sbi"]

    # Initial sync -> insert
    out1 = _make_sample_output(rate_min=8.40, rate_max=9.15)
    db = SessionTesting()
    try:
        stats1 = sync_validated_output_to_db(db, spec, out1)
        assert stats1["inserted"] == 1
        assert stats1["updated"] == 0
        assert stats1["unchanged"] == 0
    finally:
        db.close()

    # Second sync with identical data -> unchanged, zero duplicates, zero history rows
    out2 = _make_sample_output(rate_min=8.40, rate_max=9.15)
    db = SessionTesting()
    try:
        stats2 = sync_validated_output_to_db(db, spec, out2)
        assert stats2["inserted"] == 0
        assert stats2["updated"] == 0
        assert stats2["unchanged"] == 1
        assert db.query(LoanProductSyncRecord).filter_by(bank_code="sbi").count() == 1
        assert db.query(LoanProductHistory).filter_by(bank_code="sbi").count() == 0
    finally:
        db.close()

    # Third sync with updated interest rate & amount -> updates in-place + saves audit history
    out3 = _make_sample_output(rate_min=8.15, rate_max=8.95, max_amt=75000000.0, effective_date="2026-12-18")
    db = SessionTesting()
    try:
        stats3 = sync_validated_output_to_db(db, spec, out3)
        assert stats3["inserted"] == 0
        assert stats3["updated"] == 1
        assert db.query(LoanProductSyncRecord).filter_by(bank_code="sbi").count() == 1

        sync_rec = db.query(LoanProductSyncRecord).filter_by(bank_code="sbi").first()
        assert sync_rec is not None
        assert sync_rec.loan_product.interest_rate == pytest.approx(8.15)
        assert float(sync_rec.loan_product.maximum_amount) == pytest.approx(75000000.0)

        histories = db.query(LoanProductHistory).filter_by(loan_id=sync_rec.loan_id).all()
        assert len(histories) == 1
        assert histories[0].previous_interest_rate == pytest.approx(8.40)
        assert histories[0].new_interest_rate == pytest.approx(8.15)
        assert "interest_rate: 8.4 -> 8.15" in histories[0].change_summary
    finally:
        db.close()


def test_validation_gate_protects_valid_data_from_bad_and_incomplete_scrapes(isolated_db):
    SessionTesting, tmp_path = isolated_db
    spec = BANK_SCRAPER_REGISTRY["sbi"]

    # Seed valid DB record + valid JSON snapshot
    valid_out = _make_sample_output(
        rate_min=8.40,
        min_amt=300000.0,
        max_amt=50000000.0,
        max_months=360,
        fee="0.35% Max Rs 10000",
        eligibility=["CIBIL 700+, Salaried or Business"],
    )
    snap_path = tmp_path / spec.snapshot_filename
    snap_path.write_text(valid_out.model_dump_json(indent=2), encoding="utf-8")

    db = SessionTesting()
    try:
        sync_validated_output_to_db(db, spec, valid_out)
    finally:
        db.close()

    # 1. Partial scrape missing optional subfields (min_amt=None, max_months=None, fee=None, eligibility=[])
    #    must preserve existing valid DB values rather than regressing them!
    partial_out = _make_sample_output(
        rate_min=8.25,
        min_amt=None,
        max_amt=50000000.0,
        max_months=None,
        fee=None,
        eligibility=[],
    )
    db = SessionTesting()
    try:
        sync_validated_output_to_db(db, spec, partial_out)
        sync_rec = db.query(LoanProductSyncRecord).filter_by(bank_code="sbi").first()
        assert sync_rec is not None
        loan = sync_rec.loan_product
        assert loan.interest_rate == pytest.approx(8.25)
        assert float(loan.minimum_amount) == pytest.approx(300000.0)
        assert loan.maximum_tenure == 360
        assert loan.processing_fee == "0.35% Max Rs 10000"
        assert "CIBIL 700+" in loan.eligibility_criteria
    finally:
        db.close()

    # 2. Failed/empty scrape across retries must NOT touch DB or clobber JSON snapshot
    def _empty_runner(**_kwargs):
        return _assemble_scraper_output(
            verified_at=datetime.now(timezone.utc).isoformat(),
            deduped=[],
            duplicates_merged=0,
            attempted_urls_by_cat={},
            accessible_urls_by_cat={},
            inaccessible_urls_by_cat={},
            errors=[],
            rate_benchmarks={},
            rate_sources=[],
            all_conflicts=[],
            bank_label="State Bank of India",
            base_url="https://sbi.bank.in",
        )

    broken_spec = BankScraperSpec(
        bank_code="sbi",
        bank_name=spec.bank_name,
        lender_aliases=spec.lender_aliases,
        snapshot_filename=spec.snapshot_filename,
        runner=_empty_runner,
        allowed_hosts=spec.allowed_hosts,
        allowed_suffixes=spec.allowed_suffixes,
        canonicalize_fn=spec.canonicalize_fn,
    )
    with patch.dict(BANK_SCRAPER_REGISTRY, {"sbi": broken_spec}):
        res = sync_bank_with_retries(
            "sbi",
            session_factory=SessionTesting,
            data_dir=tmp_path,
            max_retries=1,
            backoff_seconds=0.0,
        )
    assert res["status"] == "failed"

    # Original valid JSON & DB record remain intact
    reloaded = load_output_json(snap_path)
    assert len(reloaded.products) == 1
    db = SessionTesting()
    try:
        st = db.query(BankSyncStatus).filter_by(bank_code="sbi").first()
        assert st is not None
        assert st.status == "failed"
        assert st.retry_count == 1
        assert st.error_message is not None
        sync_rec = db.query(LoanProductSyncRecord).filter_by(bank_code="sbi").first()
        assert sync_rec.loan_product.interest_rate == pytest.approx(8.25)
    finally:
        db.close()


def test_retries_recover_and_isolate_single_bank_failure(isolated_db):
    SessionTesting, tmp_path = isolated_db
    attempts = {"sbi": 0}

    def _flaky_sbi(**_kwargs):
        attempts["sbi"] += 1
        if attempts["sbi"] < 2:
            raise ConnectionError("Temporary bank portal timeout")
        return _make_sample_output(bank_slug="sbi", rate_min=8.35)

    def _failing_canara(**_kwargs):
        raise RuntimeError("WAF unavailable")

    def _healthy_icici(**_kwargs):
        return _make_sample_output(
            bank_slug="icici",
            bank_name="ICICI Bank",
            base_url="https://www.icicibank.com",
            rate_min=8.75,
            url="https://www.icicibank.com/personal-banking/loans/home-loan",
        )

    patched = {
        "sbi": BankScraperSpec(
            **{**BANK_SCRAPER_REGISTRY["sbi"].__dict__, "runner": _flaky_sbi}
        ),
        "canarabank": BankScraperSpec(
            **{**BANK_SCRAPER_REGISTRY["canarabank"].__dict__, "runner": _failing_canara}
        ),
        "icici": BankScraperSpec(
            **{**BANK_SCRAPER_REGISTRY["icici"].__dict__, "runner": _healthy_icici}
        ),
    }

    with patch.dict(BANK_SCRAPER_REGISTRY, patched):
        run_res = run_all_banks_sync(
            session_factory=SessionTesting,
            data_dir=tmp_path,
            max_retries=2,
            backoff_seconds=0.0,
        )

    assert run_res["skipped"] is False
    assert run_res["results"]["sbi"]["status"] == "success"
    assert run_res["results"]["sbi"]["retries_used"] == 1
    assert run_res["results"]["canarabank"]["status"] == "failed"
    assert run_res["results"]["icici"]["status"] == "success"

    db = SessionTesting()
    try:
        sbi_st = db.query(BankSyncStatus).filter_by(bank_code="sbi").first()
        can_st = db.query(BankSyncStatus).filter_by(bank_code="canarabank").first()
        ici_st = db.query(BankSyncStatus).filter_by(bank_code="icici").first()
        assert sbi_st.last_success_at is not None
        assert can_st.status == "failed"
        assert "WAF unavailable" in (can_st.error_message or "")
        assert ici_st.status == "success"
    finally:
        db.close()


def test_real_scraped_snapshots_hydrate_cleanly_to_db(isolated_db):
    SessionTesting, _ = isolated_db
    db = SessionTesting()
    try:
        summary = hydrate_db_from_existing_snapshots(db)
        for code in ("sbi", "canarabank", "icici"):
            assert summary[code]["status"] == "hydrated"
            assert summary[code]["inserted"] + summary[code]["updated"] + summary[code]["unchanged"] > 0

        statuses = db.query(BankSyncStatus).all()
        assert {s.bank_code for s in statuses} == {"sbi", "canarabank", "icici"}
        assert db.query(LoanProductSyncRecord).count() >= 100
    finally:
        db.close()


def test_chatbot_uses_preupdated_db_only_never_triggers_scraping(isolated_db):
    SessionTesting, _ = isolated_db
    db = SessionTesting()
    try:
        sync_validated_output_to_db(
            db,
            BANK_SCRAPER_REGISTRY["sbi"],
            _make_sample_output(rate_min=8.05, rate_max=8.85, effective_date="2026-12-18"),
        )
    finally:
        db.close()

    def _override_get_db():
        s = SessionTesting()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _override_get_db
    captured = {}

    class _FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["system_instruction"] = config.system_instruction
            return SimpleNamespace(text="SBI Home Loan ROI starts at 8.05% p.a.")

    class _FakeClient:
        def __init__(self, api_key):
            self.models = _FakeModels()

    try:
        with (
            patch("app.routers.chat.settings.GEMINI_API_KEY", "test-key"),
            patch("app.routers.chat.genai.Client", _FakeClient),
            patch("app.services.loan_sync.run_sbi_scrape", side_effect=AssertionError("Scraper must NOT run on chat")),
            patch("app.services.loan_sync.run_canara_scrape", side_effect=AssertionError("Scraper must NOT run on chat")),
            patch("app.services.loan_sync.run_icici_scrape", side_effect=AssertionError("Scraper must NOT run on chat")),
        ):
            with TestClient(app) as client:
                chat_res = client.post(
                    "/chat/message",
                    json={"message": "What is the current SBI home loan interest rate?", "language": "en"},
                )
                assert chat_res.status_code == 200
                assert "8.05%" in chat_res.json()["reply"]
                assert "SBI Regular Home Loan" in captured["system_instruction"]
                assert "8.05%" in captured["system_instruction"]

                status_res = client.get("/loans/sync-status")
                assert status_res.status_code == 200
                assert status_res.json()["scheduler"]["interval_minutes"] == 180
    finally:
        app.dependency_overrides.clear()
