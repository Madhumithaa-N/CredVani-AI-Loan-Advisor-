"""FastAPI router exposing indexing, semantic retrieval, grounded RAG querying, and health APIs."""

from __future__ import annotations

import hmac
import logging
from functools import lru_cache
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status

from backend.rag.config import RagSettings, get_settings
from backend.rag.models import (
    DeleteVectorsRequest,
    IndexRequest,
    IndexResponse,
    QueryRequest,
    QueryResponse,
    RetrieveRequest,
    RetrieveResponse,
)
from backend.rag.pipeline import CredVaniRagPipeline

logger = logging.getLogger("credvani.rag.api")

router = APIRouter(prefix="/api/rag", tags=["CredVaniAI RAG"])


@lru_cache(maxsize=1)
def get_rag_pipeline() -> CredVaniRagPipeline:
    settings = get_settings()
    return CredVaniRagPipeline(settings=settings)


def verify_admin_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    settings: RagSettings = Depends(get_settings),
) -> None:
    """Protect mutating indexing/deletion endpoints using constant-time API key verification."""
    if not settings.has_admin_api_key:
        if settings.is_production:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "code": "ADMIN_KEY_NOT_CONFIGURED",
                    "message": "RAG_ADMIN_API_KEY must be configured for mutating endpoints in production.",
                },
            )
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.rag_admin_api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "INVALID_ADMIN_KEY", "message": "Valid X-API-Key header is required."},
        )


def _map_runtime_error(exc: Exception) -> HTTPException:
    msg = str(exc)
    low = msg.lower()
    if "not configured" in low or "api_key" in low or "not installed" in low:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "RAG_DEPENDENCY_UNAVAILABLE", "message": msg},
        )
    if "429" in low or "resource_exhausted" in low:
        return HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={"code": "UPSTREAM_RATE_LIMITED", "message": "AI or vector service rate limit reached."},
        )
    if "403" in low or "permission_denied" in low or "unauthorized" in low:
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": "UPSTREAM_AUTH_ERROR", "message": "Upstream service authentication failed."},
        )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail={"code": "RAG_PROCESSING_ERROR", "message": "RAG operation failed. Check server logs."},
    )


@router.get("/health")
def rag_health(settings: RagSettings = Depends(get_settings)) -> dict:
    """Readiness check exposing only non-secret configuration flags."""
    return {"status": "ok", **settings.safe_status()}


@router.get("/stats")
def rag_stats(pipeline: CredVaniRagPipeline = Depends(get_rag_pipeline)) -> dict:
    """Inspect local 8-bank corpus coverage, Pinecone index stats, and MSSQL readiness."""
    try:
        return pipeline.get_corpus_summary()
    except Exception as exc:
        logger.exception("Failed to build RAG stats")
        raise _map_runtime_error(exc) from exc


@router.post("/index", response_model=IndexResponse)
def index_documents(
    payload: IndexRequest,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
    settings: RagSettings = Depends(get_settings),
    pipeline: CredVaniRagPipeline = Depends(get_rag_pipeline),
) -> IndexResponse:
    """Ingest, clean, chunk, and (unless dry_run=True) embed + upsert documents into Pinecone."""
    if not payload.dry_run:
        verify_admin_api_key(x_api_key=x_api_key, settings=settings)
    try:
        return pipeline.index(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_INDEX_REQUEST", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.exception("RAG indexing failed")
        raise _map_runtime_error(exc) from exc


@router.post("/retrieve", response_model=RetrieveResponse)
def retrieve_chunks(
    payload: RetrieveRequest,
    pipeline: CredVaniRagPipeline = Depends(get_rag_pipeline),
) -> RetrieveResponse:
    """Semantic search across indexed bank chunks with bank and loan-category metadata filters."""
    try:
        return pipeline.retrieve(payload)
    except Exception as exc:
        logger.exception("RAG retrieval failed")
        raise _map_runtime_error(exc) from exc


@router.post("/query", response_model=QueryResponse)
def query_rag(
    payload: QueryRequest,
    pipeline: CredVaniRagPipeline = Depends(get_rag_pipeline),
) -> QueryResponse:
    """Run grounded RAG Q&A returning cited sources, bank names, and missing-information notes."""
    try:
        return pipeline.query(payload)
    except Exception as exc:
        logger.exception("RAG query failed")
        raise _map_runtime_error(exc) from exc


@router.delete("/vectors", dependencies=[Depends(verify_admin_api_key)])
def delete_vectors(
    payload: DeleteVectorsRequest,
    pipeline: CredVaniRagPipeline = Depends(get_rag_pipeline),
) -> dict:
    """Delete vectors by bank_code or wipe an entire Pinecone namespace (admin key protected)."""
    try:
        return pipeline.vector_store.delete_vectors(
            namespace=payload.namespace,
            bank_codes=payload.bank_codes,
            delete_all=payload.delete_all,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_DELETE_REQUEST", "message": str(exc)},
        ) from exc
    except Exception as exc:
        logger.exception("Pinecone delete failed")
        raise _map_runtime_error(exc) from exc
