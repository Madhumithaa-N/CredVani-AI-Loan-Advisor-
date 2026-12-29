"""Read-only parameterized Microsoft SQL Server (CredVaniAI_DB) loader for hybrid RAG."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Sequence

from .banks import LOAN_CATEGORIES, resolve_bank_code, resolve_category_slug
from .config import RagSettings
from .models import RagDocument
from .preprocessors import clean_text, format_inr, sanitize_url

logger = logging.getLogger("credvani.rag.mssql")

_SQL_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")


def validate_sql_table_name(table_name: str) -> str:
    """Reject unsafe SQL identifiers to prevent SQL injection on configurable table names."""
    cleaned = table_name.strip()
    if not _SQL_IDENTIFIER_RE.match(cleaned):
        raise ValueError(f"Unsafe SQL table identifier: {table_name!r}")
    parts = cleaned.split(".")
    return ".".join(f"[{p}]" for p in parts)


def build_odbc_connection_string(settings: RagSettings) -> Optional[str]:
    """Construct an ODBC connection string from environment settings."""
    if settings.mssql_connection_string.strip():
        return settings.mssql_connection_string.strip()
    if not (settings.mssql_server.strip() and settings.mssql_database.strip()):
        return None
    parts = [
        f"DRIVER={{{settings.mssql_driver}}}",
        f"SERVER={settings.mssql_server}",
        f"DATABASE={settings.mssql_database}",
        f"Encrypt={'yes' if settings.mssql_encrypt else 'no'}",
        f"TrustServerCertificate={'yes' if settings.mssql_trust_server_cert else 'no'}",
    ]
    if settings.mssql_username:
        parts.append(f"UID={settings.mssql_username}")
    if settings.mssql_password:
        parts.append(f"PWD={settings.mssql_password}")
    return ";".join(parts)


class MssqlLoanRepository:
    """Read-only repository querying existing CredVaniAI_DB structured loan records."""

    def __init__(self, settings: RagSettings) -> None:
        self.settings = settings
        self._conn_str = build_odbc_connection_string(settings)

    @property
    def is_configured(self) -> bool:
        return bool(self._conn_str)

    def _connect(self):
        if not self._conn_str:
            raise RuntimeError("MSSQL connection is not configured.")
        try:
            import pyodbc
        except ImportError as exc:
            raise RuntimeError(
                "pyodbc is not installed. Install backend/requirements.txt to enable MSSQL integration."
            ) from exc
        return pyodbc.connect(self._conn_str, timeout=10, readonly=True)

    def fetch_structured_loans(
        self,
        bank_codes: Optional[Sequence[str]] = None,
        categories: Optional[Sequence[str]] = None,
        limit: int = 500,
    ) -> List[Dict[str, Any]]:
        """Run a parameterized read-only query against dbo.LoanProducts joined with dbo.LoanCategories."""
        if not self.is_configured:
            return []

        safe_limit = max(1, min(int(limit), 2000))
        loans_tbl = validate_sql_table_name(self.settings.mssql_loans_table)
        cats_tbl = validate_sql_table_name(self.settings.mssql_categories_table)

        where_clauses: List[str] = []
        params: List[Any] = [safe_limit]

        if categories:
            valid_cats = [c for c in categories if c in LOAN_CATEGORIES]
            if valid_cats:
                placeholders = ", ".join("?" for _ in valid_cats)
                where_clauses.append(f"c.category_slug IN ({placeholders})")
                params.extend(valid_cats)

        if bank_codes:
            like_clauses = []
            for code in bank_codes:
                like_clauses.append("LOWER(l.lender_name) LIKE ?")
                params.append(f"%{code.lower()}%")
            if like_clauses:
                where_clauses.append("(" + " OR ".join(like_clauses) + ")")

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        sql = f"""
            SELECT TOP (?)
                l.loan_id,
                l.category_id,
                c.category_slug,
                l.lender_name,
                l.loan_name,
                l.interest_rate,
                l.minimum_amount,
                l.maximum_amount,
                l.maximum_tenure,
                l.eligibility_criteria,
                l.processing_fee,
                l.official_source_url,
                l.last_verified_at
            FROM {loans_tbl} AS l
            LEFT JOIN {cats_tbl} AS c ON l.category_id = c.category_id
            {where_sql}
            ORDER BY l.interest_rate ASC, l.loan_id ASC
        """

        try:
            with self._connect() as conn:
                cursor = conn.cursor()
                cursor.execute(sql, params)
                cols = [col[0] for col in cursor.description]
                return [dict(zip(cols, row)) for row in cursor.fetchall()]
        except Exception as exc:
            logger.warning("MSSQL structured lookup failed (continuing with vector context): %s", exc)
            return []

    def load_as_rag_documents(
        self,
        bank_codes: Optional[Sequence[str]] = None,
        categories: Optional[Sequence[str]] = None,
        limit: int = 1000,
    ) -> List[RagDocument]:
        """Convert structured MSSQL loan rows into RagDocuments for unified indexing."""
        rows = self.fetch_structured_loans(bank_codes=bank_codes, categories=categories, limit=limit)
        docs: List[RagDocument] = []
        for row in rows:
            lender_name = clean_text(row.get("lender_name"))
            loan_name = clean_text(row.get("loan_name"))
            if not lender_name or not loan_name:
                continue
            bank_code = resolve_bank_code(lender_name) or "other"
            cat_slug = resolve_category_slug(row.get("category_slug"))
            rate = float(row["interest_rate"]) if isinstance(row.get("interest_rate"), (int, float)) else None
            min_amt = float(row["minimum_amount"]) if isinstance(row.get("minimum_amount"), (int, float)) else None
            max_amt = float(row["maximum_amount"]) if isinstance(row.get("maximum_amount"), (int, float)) else None
            max_tenure = int(row["maximum_tenure"]) if isinstance(row.get("maximum_tenure"), (int, float)) else None
            src_url = sanitize_url(row.get("official_source_url"))
            elig = clean_text(row.get("eligibility_criteria"))
            fee = clean_text(row.get("processing_fee"))
            verified = str(row.get("last_verified_at")) if row.get("last_verified_at") else None

            lines = [
                f"Bank: {lender_name} (MSSQL Verified Record)",
                f"Loan Product: {loan_name}",
                f"Category: {LOAN_CATEGORIES.get(cat_slug, cat_slug or 'unspecified')}",
                f"Interest Rate: {rate:.2f}% p.a." if rate is not None else "Interest Rate: Not disclosed",
                f"Loan Amount: {format_inr(min_amt) or 'N/A'} to {format_inr(max_amt) or 'N/A'}",
                f"Maximum Tenure: {max_tenure} months" if max_tenure else "Maximum Tenure: Not disclosed",
                f"Processing Fee: {fee or 'Not disclosed'}",
                f"Eligibility: {elig or 'Not disclosed'}",
            ]
            if src_url:
                lines.append(f"Official Source URL: {src_url}")
            if verified:
                lines.append(f"Last Verified: {verified}")

            docs.append(
                RagDocument(
                    doc_id=f"{bank_code}:mssql:loan-{row.get('loan_id')}",
                    content="\n".join(lines),
                    bank_code=bank_code,
                    bank_name=lender_name,
                    product_id=f"mssql-{row.get('loan_id')}",
                    loan_name=loan_name,
                    primary_category=cat_slug,
                    category_tags=[cat_slug] if cat_slug else [],
                    source_type="mssql",
                    section="structured_db_record",
                    source_url=src_url,
                    min_rate_pct=rate,
                    max_rate_pct=rate,
                    min_amount_inr=min_amt,
                    max_amount_inr=max_amt,
                    max_months=max_tenure,
                    data_completeness_status="complete",
                    strict_db_sync_eligible=True,
                    verified_at=verified,
                )
            )
        return docs

    def ping(self) -> bool:
        """Lightweight read-only connectivity check."""
        if not self.is_configured:
            return False
        try:
            with self._connect() as conn:
                conn.cursor().execute("SELECT 1")
            return True
        except Exception as exc:
            logger.warning("MSSQL ping failed: %s", exc)
            return False
