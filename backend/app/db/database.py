from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings

settings = get_settings()

Base = declarative_base()


def _is_sqlite_url(url: str) -> bool:
    return url.strip().lower().startswith("sqlite")


def ensure_database_exists() -> None:
    """
    Connect to SQL Server 'master' database via pyodbc and create CredVaniAI_DB if missing.
    Uses validated identifier because CREATE DATABASE does not accept bind parameters in T-SQL.
    No-op when running against SQLite (e.g. automated tests).
    """
    db_url = settings.sqlalchemy_database_url
    if _is_sqlite_url(db_url):
        return

    import pyodbc

    db_name = settings.validated_database_name
    master_conn_str = settings.build_odbc_string(database="master")
    with pyodbc.connect(master_conn_str, autocommit=True) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT database_id FROM sys.databases WHERE name = ?",
            (db_name,),
        )
        row = cursor.fetchone()
        if not row:
            cursor.execute(f"CREATE DATABASE [{db_name}];")


_db_url = settings.sqlalchemy_database_url
if _is_sqlite_url(_db_url):
    engine = create_engine(
        _db_url,
        connect_args={"check_same_thread": False},
        echo=False,
        future=True,
    )
else:
    engine = create_engine(
        _db_url,
        poolclass=QueuePool,
        pool_size=settings.MSSQL_POOL_SIZE,
        max_overflow=settings.MSSQL_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=1800,
        echo=False,
        future=True,
    )

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
