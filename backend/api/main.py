"""Standalone FastAPI entrypoint mounting CredVaniAI's RAG router.

To integrate into an existing FastAPI app without replacing existing routes:
    from backend.api.rag_router import router as rag_router
    app.include_router(rag_router)
"""

from __future__ import annotations

import logging
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.rag_router import router as rag_router
from backend.rag.config import get_settings
from backend.rag.logging_utils import configure_rag_logging


def create_app() -> FastAPI:
    settings = get_settings()
    configure_rag_logging(settings.log_level)
    logger = logging.getLogger("credvani.rag.server")

    app = FastAPI(
        title="CredVaniAI RAG Advisory API",
        version="1.0.0",
        description=(
            "Retrieval-Augmented Generation service over 8 Indian banks using LangChain, "
            "Google Gemini Embeddings, Pinecone vector search, Gemini LLM, and MSSQL (CredVaniAI_DB)."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "X-API-Key"],
    )

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        logger.info("%s %s -> %d (%dms)", request.method, request.url.path, response.status_code, elapsed_ms)
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled exception: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"detail": {"code": "INTERNAL_ERROR", "message": "Unexpected server error."}},
        )

    @app.get("/api/health", tags=["Health"])
    def health() -> dict:
        return {"status": "ok", "service": "credvani-rag-fastapi", "targetDatabase": settings.mssql_database}

    app.include_router(rag_router)
    return app


app = create_app()
