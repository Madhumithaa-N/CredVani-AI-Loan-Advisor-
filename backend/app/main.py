from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.db.database import Base, SessionLocal, engine, ensure_database_exists
from app.routers import auth, chat, languages, loans, users
from app.services.loan_sync import hydrate_db_from_existing_snapshots
from app.services.scheduler import (
    get_next_scheduled_run_at,
    start_loan_sync_scheduler,
    stop_loan_sync_scheduler,
)
from app.services.seed import seed_initial_data

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_database_exists()
    Base.metadata.create_all(bind=engine)
    if settings.ENABLE_LOAN_SYNC_SCHEDULER:
        start_loan_sync_scheduler(
            interval_minutes=settings.LOAN_SYNC_INTERVAL_MINUTES,
            run_on_startup=settings.LOAN_SYNC_RUN_ON_STARTUP,
        )
    db = SessionLocal()
    try:
        seed_initial_data(db)
        if settings.LOAN_SYNC_HYDRATE_JSON_ON_STARTUP:
            hydrate_db_from_existing_snapshots(
                db,
                next_scheduled_run_at=get_next_scheduled_run_at(),
            )
    finally:
        db.close()
    try:
        yield
    finally:
        stop_loan_sync_scheduler()


app = FastAPI(
    title=settings.APP_NAME,
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(languages.router)
app.include_router(loans.router)
app.include_router(chat.router)


@app.get("/health")
def health_check():
    return {"status": "ok", "database": settings.MSSQL_DATABASE}
