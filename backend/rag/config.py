"""Environment-based configuration for the CredVaniAI RAG pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

# Best-effort .env loading when python-dotenv is installed
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "backend" / "data"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, minimum: int = 1, maximum: Optional[int] = None) -> int:
    raw = os.getenv(name)
    if not raw or not raw.strip():
        return default
    try:
        val = int(raw.strip())
    except ValueError:
        return default
    val = max(minimum, val)
    if maximum is not None:
        val = min(maximum, val)
    return val


def _env_float(name: str, default: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    raw = os.getenv(name)
    if not raw or not raw.strip():
        return default
    try:
        val = float(raw.strip())
    except ValueError:
        return default
    return max(minimum, min(maximum, val))


def _env_csv(name: str, default: List[str]) -> List[str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return list(default)
    return [part.strip() for part in raw.split(",") if part.strip()]


@dataclass(frozen=True)
class RagSettings:
    """Immutable settings loaded exclusively from environment variables."""

    environment: str = "development"
    log_level: str = "INFO"

    # Gemini (LLM + Embedding) — never hardcode keys
    gemini_api_key: str = field(default="", repr=False)
    gemini_embedding_model: str = "gemini-embedding-2"
    gemini_embedding_dimension: int = 768
    gemini_embed_rpm_limit: int = 85  # Set 0 on paid tier to disable pacing (free tier limit is 100/min)
    gemini_llm_model: str = "gemini-helium"
    gemini_fallback_llm_model: str = "gemini-3.5-flash-lite"
    llm_max_retries: int = 3
    embed_max_retries: int = 8
    llm_timeout_seconds: float = 45.0

    # Pinecone vector database — never hardcode keys
    pinecone_api_key: str = field(default="", repr=False)
    pinecone_index_name: str = "credvani-loans"
    pinecone_namespace: str = "bank-loans-v1"
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_batch_size: int = 64

    # Microsoft SQL Server (CredVaniAI_DB) — optional structured enrichment
    mssql_connection_string: str = field(default="", repr=False)
    mssql_server: str = ""
    mssql_database: str = "CredVaniAI_DB"
    mssql_username: str = ""
    mssql_password: str = field(default="", repr=False)
    mssql_driver: str = "ODBC Driver 18 for SQL Server"
    mssql_encrypt: bool = True
    mssql_trust_server_cert: bool = False
    mssql_loans_table: str = "dbo.LoanProducts"
    mssql_categories_table: str = "dbo.LoanCategories"

    # Data sources & chunking
    data_dir: Path = DEFAULT_DATA_DIR
    pdf_dir: Optional[Path] = None
    html_dir: Optional[Path] = None
    allow_remote_pdf_fetch: bool = False
    remote_fetch_timeout_seconds: float = 15.0
    max_remote_pdf_bytes: int = 8 * 1024 * 1024
    chunk_size: int = 900
    chunk_overlap: int = 150

    # Retrieval & grounding
    default_top_k: int = 6
    max_top_k: int = 20
    min_similarity_score: float = 0.30
    enable_mssql_enrichment: bool = True

    # API security
    rag_admin_api_key: str = field(default="", repr=False)
    cors_allowed_origins: List[str] = field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
    )

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def has_gemini_key(self) -> bool:
        return bool(self.gemini_api_key.strip())

    @property
    def has_pinecone_key(self) -> bool:
        return bool(self.pinecone_api_key.strip())

    @property
    def has_mssql_config(self) -> bool:
        return bool(
            self.mssql_connection_string.strip()
            or (self.mssql_server.strip() and self.mssql_database.strip())
        )

    @property
    def has_admin_api_key(self) -> bool:
        return bool(self.rag_admin_api_key.strip())

    def safe_status(self) -> dict:
        """Return readiness summary without exposing any secret values."""
        return {
            "environment": self.environment,
            "gemini_configured": self.has_gemini_key,
            "gemini_embedding_model": self.gemini_embedding_model,
            "gemini_embedding_dimension": self.gemini_embedding_dimension,
            "gemini_embed_rpm_limit": self.gemini_embed_rpm_limit,
            "gemini_llm_model": self.gemini_llm_model,
            "pinecone_configured": self.has_pinecone_key,
            "pinecone_index_name": self.pinecone_index_name,
            "pinecone_namespace": self.pinecone_namespace,
            "mssql_configured": self.has_mssql_config,
            "mssql_database": self.mssql_database if self.has_mssql_config else None,
            "data_dir_exists": self.data_dir.exists(),
            "pdf_dir_configured": bool(self.pdf_dir and self.pdf_dir.exists()),
            "html_dir_configured": bool(self.html_dir and self.html_dir.exists()),
            "allow_remote_pdf_fetch": self.allow_remote_pdf_fetch,
            "admin_api_key_configured": self.has_admin_api_key,
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "min_similarity_score": self.min_similarity_score,
        }


def load_settings_from_env() -> RagSettings:
    """Build RagSettings fresh from os.environ."""
    data_dir_raw = os.getenv("RAG_DATA_DIR", "").strip()
    data_dir = Path(data_dir_raw).resolve() if data_dir_raw else DEFAULT_DATA_DIR.resolve()

    pdf_dir_raw = os.getenv("RAG_PDF_DIR", "").strip()
    pdf_dir = Path(pdf_dir_raw).resolve() if pdf_dir_raw else None

    html_dir_raw = os.getenv("RAG_HTML_DIR", "").strip()
    html_dir = Path(html_dir_raw).resolve() if html_dir_raw else None

    chunk_size = _env_int("RAG_CHUNK_SIZE", 900, minimum=200, maximum=4000)
    chunk_overlap = _env_int("RAG_CHUNK_OVERLAP", 150, minimum=0, maximum=min(800, chunk_size // 2))

    # Support either GEMINI_API_KEY or GOOGLE_API_KEY for LangChain/Google SDK parity
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()

    return RagSettings(
        environment=os.getenv("ENVIRONMENT", os.getenv("NODE_ENV", "development")).strip() or "development",
        log_level=os.getenv("RAG_LOG_LEVEL", "INFO").strip().upper() or "INFO",
        gemini_api_key=gemini_key,
        gemini_embedding_model=os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2").strip() or "gemini-embedding-2",
        gemini_embedding_dimension=_env_int("GEMINI_EMBEDDING_DIMENSION", 768, minimum=128, maximum=3072),
        gemini_embed_rpm_limit=_env_int("GEMINI_EMBED_RPM_LIMIT", 85, minimum=0, maximum=10000),
        gemini_llm_model=os.getenv("GEMINI_LLM_MODEL", "gemini-helium").strip() or "gemini-helium",
        gemini_fallback_llm_model=os.getenv("GEMINI_FALLBACK_LLM_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
        llm_max_retries=_env_int("RAG_LLM_MAX_RETRIES", 3, minimum=1, maximum=6),
        embed_max_retries=_env_int("RAG_EMBED_MAX_RETRIES", 8, minimum=1, maximum=20),
        llm_timeout_seconds=_env_float("RAG_LLM_TIMEOUT_SECONDS", 45.0, minimum=5.0, maximum=180.0),
        pinecone_api_key=os.getenv("PINECONE_API_KEY", "").strip(),
        pinecone_index_name=os.getenv("PINECONE_INDEX_NAME", "credvani-loans").strip() or "credvani-loans",
        pinecone_namespace=os.getenv("PINECONE_NAMESPACE", "bank-loans-v1").strip() or "bank-loans-v1",
        pinecone_cloud=os.getenv("PINECONE_CLOUD", "aws").strip() or "aws",
        pinecone_region=os.getenv("PINECONE_REGION", "us-east-1").strip() or "us-east-1",
        pinecone_batch_size=_env_int("PINECONE_BATCH_SIZE", 64, minimum=1, maximum=200),
        mssql_connection_string=os.getenv("MSSQL_CONNECTION_STRING", "").strip(),
        mssql_server=os.getenv("MSSQL_SERVER", "").strip(),
        mssql_database=os.getenv("MSSQL_DATABASE", "CredVaniAI_DB").strip() or "CredVaniAI_DB",
        mssql_username=os.getenv("MSSQL_USERNAME", "").strip(),
        mssql_password=os.getenv("MSSQL_PASSWORD", "").strip(),
        mssql_driver=os.getenv("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server").strip() or "ODBC Driver 18 for SQL Server",
        mssql_encrypt=_env_bool("MSSQL_ENCRYPT", True),
        mssql_trust_server_cert=_env_bool("MSSQL_TRUST_SERVER_CERTIFICATE", False),
        mssql_loans_table=os.getenv("MSSQL_LOANS_TABLE", "dbo.LoanProducts").strip() or "dbo.LoanProducts",
        mssql_categories_table=os.getenv("MSSQL_CATEGORIES_TABLE", "dbo.LoanCategories").strip() or "dbo.LoanCategories",
        data_dir=data_dir,
        pdf_dir=pdf_dir,
        html_dir=html_dir,
        allow_remote_pdf_fetch=_env_bool("RAG_ALLOW_REMOTE_PDF_FETCH", False),
        remote_fetch_timeout_seconds=_env_float("RAG_REMOTE_FETCH_TIMEOUT_SECONDS", 15.0, minimum=2.0, maximum=60.0),
        max_remote_pdf_bytes=_env_int("RAG_MAX_REMOTE_PDF_BYTES", 8 * 1024 * 1024, minimum=64 * 1024, maximum=50 * 1024 * 1024),
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        default_top_k=_env_int("RAG_DEFAULT_TOP_K", 6, minimum=1, maximum=20),
        max_top_k=_env_int("RAG_MAX_TOP_K", 20, minimum=1, maximum=50),
        min_similarity_score=_env_float("RAG_MIN_SCORE", 0.30, minimum=0.0, maximum=1.0),
        enable_mssql_enrichment=_env_bool("RAG_ENABLE_MSSQL_ENRICHMENT", True),
        rag_admin_api_key=os.getenv("RAG_ADMIN_API_KEY", "").strip(),
        cors_allowed_origins=_env_csv(
            "CORS_ALLOWED_ORIGINS",
            ["http://localhost:3000", "http://127.0.0.1:3000"],
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> RagSettings:
    return load_settings_from_env()
