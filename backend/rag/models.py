"""Data and API schemas for the CredVaniAI RAG pipeline."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .banks import LOAN_CATEGORIES, resolve_bank_code, resolve_category_slug

SourceType = Literal["json", "pdf", "html", "markdown", "mssql", "coverage_report"]
GroundingStatus = Literal["grounded", "partial", "insufficient_context"]


class RagDocument(BaseModel):
    """Canonical cleaned document prior to chunking."""

    model_config = ConfigDict(extra="ignore")

    doc_id: str
    content: str
    bank_code: str
    bank_name: str
    product_id: Optional[str] = None
    loan_name: Optional[str] = None
    primary_category: Optional[str] = None
    category_tags: List[str] = Field(default_factory=list)
    source_type: SourceType = "json"
    section: str = "overview"
    source_url: Optional[str] = None
    source_pdfs: List[str] = Field(default_factory=list)
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    min_amount_inr: Optional[float] = None
    max_amount_inr: Optional[float] = None
    max_months: Optional[int] = None
    data_completeness_status: Optional[str] = None
    strict_db_sync_eligible: Optional[bool] = None
    missing_fields: List[str] = Field(default_factory=list)
    lending_partner: Optional[str] = None
    effective_date: Optional[str] = None
    verified_at: Optional[str] = None
    metadata_extra: Dict[str, Any] = Field(default_factory=dict)


class RagChunk(BaseModel):
    """Chunk ready for embedding and Pinecone upsert with flat metadata."""

    chunk_id: str
    content: str
    content_hash: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RetrievedChunk(BaseModel):
    """Semantic search match returned by retrieval endpoints."""

    chunk_id: str
    score: float
    content: str
    bank_code: str
    bank_name: str
    loan_name: Optional[str] = None
    primary_category: Optional[str] = None
    category_tags: List[str] = Field(default_factory=list)
    source_type: str = "json"
    section: str = "overview"
    source_url: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)
    strict_db_sync_eligible: Optional[bool] = None
    verified_at: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CitationSource(BaseModel):
    """Verified citation derived strictly from retrieved context chunks."""

    source_id: str
    bank_code: str
    bank_name: str
    loan_name: Optional[str] = None
    primary_category: Optional[str] = None
    source_type: str
    source_url: Optional[str] = None
    score: float
    data_completeness_status: Optional[str] = None
    missing_fields: List[str] = Field(default_factory=list)


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=2000)
    bank_codes: Optional[List[str]] = None
    categories: Optional[List[str]] = None
    source_types: Optional[List[SourceType]] = None
    strict_db_sync_only: bool = False
    top_k: int = Field(default=6, ge=1, le=20)
    min_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    namespace: Optional[str] = Field(default=None, max_length=128)

    @field_validator("bank_codes")
    @classmethod
    def normalize_banks(cls, values: Optional[List[str]]) -> Optional[List[str]]:
        if not values:
            return None
        resolved = []
        for val in values:
            code = resolve_bank_code(val)
            if code is None:
                raise ValueError(f"Unsupported bank identifier: {val!r}")
            if code not in resolved:
                resolved.append(code)
        return resolved or None

    @field_validator("categories")
    @classmethod
    def normalize_categories(cls, values: Optional[List[str]]) -> Optional[List[str]]:
        if not values:
            return None
        resolved = []
        for val in values:
            slug = resolve_category_slug(val)
            if slug is None or slug not in LOAN_CATEGORIES:
                raise ValueError(f"Unsupported loan category: {val!r}")
            if slug not in resolved:
                resolved.append(slug)
        return resolved or None


class RetrieveResponse(BaseModel):
    query: str
    filters_applied: Dict[str, Any] = Field(default_factory=dict)
    total_results: int
    results: List[RetrievedChunk] = Field(default_factory=list)
    coverage_warnings: List[str] = Field(default_factory=list)


class QueryRequest(RetrieveRequest):
    language: str = Field(default="en", min_length=2, max_length=5)
    include_mssql_context: bool = True
    conversation_history: Optional[List[Dict[str, str]]] = Field(default=None, max_length=10)


class QueryResponse(BaseModel):
    query: str
    language: str
    answer: str
    grounding_status: GroundingStatus
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: List[CitationSource] = Field(default_factory=list)
    banks_referenced: List[str] = Field(default_factory=list)
    missing_information_notes: List[str] = Field(default_factory=list)
    mssql_records_used: int = 0
    retrieved_chunks_count: int = 0
    model_used: Optional[str] = None
    embedding_model_used: Optional[str] = None
    disclaimer: str = (
        "Indicative information sourced from verified bank snapshots. "
        "Confirm final interest rates, fees, and eligibility on the lender's official portal before applying."
    )


class IndexRequest(BaseModel):
    bank_codes: Optional[List[str]] = None
    include_markdown_reports: bool = True
    include_local_pdfs: bool = True
    include_local_html: bool = True
    include_remote_pdfs: bool = False
    include_mssql: bool = False
    clear_namespace_first: bool = False
    skip_existing: bool = True
    dry_run: bool = False
    namespace: Optional[str] = Field(default=None, max_length=128)
    max_remote_pdfs_per_bank: int = Field(default=5, ge=0, le=25)

    @field_validator("bank_codes")
    @classmethod
    def normalize_banks(cls, values: Optional[List[str]]) -> Optional[List[str]]:
        if not values:
            return None
        resolved = []
        for val in values:
            code = resolve_bank_code(val)
            if code is None:
                raise ValueError(f"Unsupported bank identifier: {val!r}")
            if code not in resolved:
                resolved.append(code)
        return resolved or None


class IndexResponse(BaseModel):
    status: Literal["completed", "dry_run", "partial"]
    dry_run: bool
    namespace: str
    documents_loaded: int
    chunks_created: int
    vectors_upserted: int
    vectors_skipped: int = 0
    banks_indexed: Dict[str, int] = Field(default_factory=dict)
    source_type_counts: Dict[str, int] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)
    duration_ms: int


class DeleteVectorsRequest(BaseModel):
    namespace: Optional[str] = Field(default=None, max_length=128)
    bank_codes: Optional[List[str]] = None
    delete_all: bool = False

    @field_validator("bank_codes")
    @classmethod
    def normalize_banks(cls, values: Optional[List[str]]) -> Optional[List[str]]:
        if not values:
            return None
        resolved = []
        for val in values:
            code = resolve_bank_code(val)
            if code is None:
                raise ValueError(f"Unsupported bank identifier: {val!r}")
            if code not in resolved:
                resolved.append(code)
        return resolved or None
