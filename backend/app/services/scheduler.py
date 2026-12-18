"""APScheduler-based 3-hour background loan sync scheduler with duplicate-job prevention."""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.database import SessionLocal
from app.services.loan_sync import (
    run_all_banks_sync,
    update_next_scheduled_run_at,
)

logger = logging.getLogger(__name__)

LOAN_SYNC_JOB_ID = "credvani_3h_bank_loan_sync"
STARTUP_SYNC_JOB_ID = "credvani_startup_bank_loan_sync"

_scheduler_lock = threading.Lock()
_scheduler: Optional[BackgroundScheduler] = None
_leader_lock_fd: Optional[Any] = None
_leader_lock_path: Optional[str] = None


def _acquire_leader_lock(lock_file: Optional[Path] = None) -> bool:
    """
    Ensure at most one OS worker process starts the background APScheduler when
    multiple Uvicorn/Gunicorn workers run concurrently.
    """
    global _leader_lock_fd, _leader_lock_path
    if _leader_lock_fd is not None:
        return True

    target = lock_file or Path(os.getenv("LOAN_SYNC_LOCK_FILE", "/tmp/credvani_loan_scheduler.lock"))
    try:
        import fcntl

        target.parent.mkdir(parents=True, exist_ok=True)
        fh = open(target, "a+", encoding="utf-8")
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        _leader_lock_fd = fh
        _leader_lock_path = str(target)
        return True
    except ImportError:
        # Non-POSIX OS (e.g. Windows): rely on in-process _scheduler_lock
        return True
    except BlockingIOError:
        logger.info("Another worker holds scheduler leader lock (%s); skipping duplicate scheduler.", target)
        return False
    except Exception as exc:
        logger.warning("Unable to acquire scheduler lock file %s (%s); continuing with in-process guard.", target, exc)
        return True


def _release_leader_lock() -> None:
    global _leader_lock_fd, _leader_lock_path
    if _leader_lock_fd is None:
        return
    try:
        import fcntl

        fcntl.flock(_leader_lock_fd.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        _leader_lock_fd.close()
    except Exception:
        pass
    _leader_lock_fd = None
    _leader_lock_path = None


def get_next_scheduled_run_at() -> Optional[datetime]:
    if _scheduler is None:
        return None
    job = _scheduler.get_job(LOAN_SYNC_JOB_ID)
    return job.next_run_time if job else None


def _execute_scheduled_sync(
    session_factory: Callable[[], Session] = SessionLocal,
    sync_fn: Callable[..., Dict[str, Any]] = run_all_banks_sync,
) -> Dict[str, Any]:
    next_run = get_next_scheduled_run_at()
    logger.info("Automated bank loan sync job started (next_run=%s).", next_run)
    try:
        return sync_fn(
            session_factory=session_factory,
            next_scheduled_run_at=next_run,
        )
    except Exception:
        logger.exception("Unhandled error inside automated bank loan sync job.")
        return {"skipped": False, "error": "unhandled_scheduler_exception", "results": {}}


def start_loan_sync_scheduler(
    *,
    interval_minutes: Optional[int] = None,
    run_on_startup: Optional[bool] = None,
    session_factory: Callable[[], Session] = SessionLocal,
    sync_fn: Callable[..., Dict[str, Any]] = run_all_banks_sync,
    use_process_lock: bool = True,
    lock_file: Optional[Path] = None,
) -> Optional[BackgroundScheduler]:
    """
    Start singleton APScheduler BackgroundScheduler running every 3 hours (180 minutes).
    Calling repeatedly will NOT create duplicate schedulers or duplicate jobs.
    """
    global _scheduler
    settings = get_settings()
    resolved_interval = interval_minutes if interval_minutes is not None else settings.LOAN_SYNC_INTERVAL_MINUTES
    resolved_run_on_startup = settings.LOAN_SYNC_RUN_ON_STARTUP if run_on_startup is None else run_on_startup

    with _scheduler_lock:
        if _scheduler is not None and _scheduler.running:
            job = _scheduler.get_job(LOAN_SYNC_JOB_ID)
            if job is None:
                _scheduler.add_job(
                    _execute_scheduled_sync,
                    trigger=IntervalTrigger(minutes=resolved_interval, timezone=timezone.utc),
                    id=LOAN_SYNC_JOB_ID,
                    name="CredVaniAI 3-Hour Bank Loan Scraper Sync",
                    replace_existing=True,
                    max_instances=1,
                    coalesce=True,
                    misfire_grace_time=3600,
                    kwargs={"session_factory": session_factory, "sync_fn": sync_fn},
                )
            return _scheduler

        if use_process_lock and not _acquire_leader_lock(lock_file=lock_file):
            return None

        scheduler = BackgroundScheduler(
            timezone=timezone.utc,
            executors={"default": ThreadPoolExecutor(max_workers=1)},
            job_defaults={
                "coalesce": True,
                "max_instances": 1,
                "misfire_grace_time": 3600,
            },
        )
        scheduler.add_job(
            _execute_scheduled_sync,
            trigger=IntervalTrigger(minutes=resolved_interval, timezone=timezone.utc),
            id=LOAN_SYNC_JOB_ID,
            name="CredVaniAI 3-Hour Bank Loan Scraper Sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
            kwargs={"session_factory": session_factory, "sync_fn": sync_fn},
        )

        if resolved_run_on_startup:
            scheduler.add_job(
                _execute_scheduled_sync,
                trigger="date",
                run_date=datetime.now(timezone.utc),
                id=STARTUP_SYNC_JOB_ID,
                name="CredVaniAI Startup Bank Loan Scraper Sync",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=3600,
                kwargs={"session_factory": session_factory, "sync_fn": sync_fn},
            )

        scheduler.start()
        _scheduler = scheduler

        next_run = get_next_scheduled_run_at()
        try:
            db = session_factory()
            try:
                update_next_scheduled_run_at(db, next_run)
            finally:
                db.close()
        except Exception as exc:
            logger.warning("Could not persist next_scheduled_run_at on startup: %s", exc)

        logger.info(
            "Loan sync APScheduler started (interval=%d min, job_id=%s, next_run=%s).",
            resolved_interval,
            LOAN_SYNC_JOB_ID,
            next_run,
        )
        return _scheduler


def stop_loan_sync_scheduler() -> None:
    global _scheduler
    with _scheduler_lock:
        if _scheduler is not None:
            try:
                if _scheduler.running:
                    _scheduler.shutdown(wait=False)
            except Exception as exc:
                logger.warning("Error shutting down loan sync scheduler: %s", exc)
            finally:
                _scheduler = None
        _release_leader_lock()


def get_scheduler_status() -> Dict[str, Any]:
    settings = get_settings()
    with _scheduler_lock:
        sched = _scheduler
        running = bool(sched is not None and sched.running)
        jobs = sched.get_jobs() if running and sched is not None else []
        primary_job = sched.get_job(LOAN_SYNC_JOB_ID) if running and sched is not None else None
        return {
            "enabled": settings.ENABLE_LOAN_SYNC_SCHEDULER,
            "running": running,
            "interval_minutes": settings.LOAN_SYNC_INTERVAL_MINUTES,
            "job_id": LOAN_SYNC_JOB_ID,
            "scheduled_jobs_count": len(jobs),
            "next_run_at": primary_job.next_run_time.isoformat() if primary_job and primary_job.next_run_time else None,
        }
