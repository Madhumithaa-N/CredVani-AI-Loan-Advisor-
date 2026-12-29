"""CredVaniAI Retrieval-Augmented Generation (RAG) package with lazy top-level exports."""

from __future__ import annotations

from typing import Any

from .banks import BANK_REGISTRY, LOAN_CATEGORIES, BankSpec
from .config import RagSettings, get_settings

__all__ = [
    "BANK_REGISTRY",
    "LOAN_CATEGORIES",
    "BankSpec",
    "CitationSource",
    "CredVaniRagPipeline",
    "IndexRequest",
    "IndexResponse",
    "IngestionResult",
    "PineconeRagStore",
    "QueryRequest",
    "QueryResponse",
    "RagChunk",
    "RagDocument",
    "RagSettings",
    "RetrieveRequest",
    "RetrieveResponse",
    "RetrievedChunk",
    "get_settings",
    "ingest_all_sources",
]

_LAZY_EXPORTS = {
    "IngestionResult": (".ingest", "IngestionResult"),
    "ingest_all_sources": (".ingest", "ingest_all_sources"),
    "CitationSource": (".models", "CitationSource"),
    "IndexRequest": (".models", "IndexRequest"),
    "IndexResponse": (".models", "IndexResponse"),
    "QueryRequest": (".models", "QueryRequest"),
    "QueryResponse": (".models", "QueryResponse"),
    "RagChunk": (".models", "RagChunk"),
    "RagDocument": (".models", "RagDocument"),
    "RetrieveRequest": (".models", "RetrieveRequest"),
    "RetrieveResponse": (".models", "RetrieveResponse"),
    "RetrievedChunk": (".models", "RetrievedChunk"),
    "CredVaniRagPipeline": (".pipeline", "CredVaniRagPipeline"),
    "PineconeRagStore": (".vectorstore", "PineconeRagStore"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    from importlib import import_module

    module = import_module(module_name, __name__)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value
