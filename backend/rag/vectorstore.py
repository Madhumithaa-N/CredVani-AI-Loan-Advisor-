"""LangChain + Google Gemini Embeddings + Pinecone vector store layer."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, TypeVar

from .config import RagSettings
from .models import RagChunk, RetrievedChunk

logger = logging.getLogger("credvani.rag.vectorstore")

T = TypeVar("T")


def retry_with_backoff(
    fn: Callable[[], T],
    max_retries: int = 3,
    base_delay: float = 0.75,
    operation_name: str = "external_call",
) -> T:
    """Retry transient failures with exponential backoff."""
    last_exc: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            msg = str(exc).lower()
            is_retryable = any(
                token in msg
                for token in ("429", "503", "502", "504", "timeout", "unavailable", "rate limit", "resource_exhausted")
            )
            if attempt >= max_retries or not is_retryable:
                raise
            delay = base_delay * (2 ** (attempt - 1))
            logger.warning("%s failed (attempt %d/%d): %s; retrying in %.2fs", operation_name, attempt, max_retries, exc, delay)
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def build_pinecone_filter(
    bank_codes: Optional[Sequence[str]] = None,
    categories: Optional[Sequence[str]] = None,
    source_types: Optional[Sequence[str]] = None,
    strict_db_sync_only: bool = False,
) -> Optional[Dict[str, Any]]:
    """Build a valid Pinecone metadata filter supporting bank and loan category filtering."""
    clauses: List[Dict[str, Any]] = []

    if bank_codes:
        clean_banks = sorted({b.strip().lower() for b in bank_codes if b and b.strip()})
        if len(clean_banks) == 1:
            clauses.append({"bank_code": {"$eq": clean_banks[0]}})
        elif len(clean_banks) > 1:
            clauses.append({"bank_code": {"$in": clean_banks}})

    if categories:
        clean_cats = sorted({c.strip().lower() for c in categories if c and c.strip()})
        if clean_cats:
            clauses.append(
                {
                    "$or": [
                        {"primary_category": {"$in": clean_cats}},
                        {"category_tags": {"$in": clean_cats}},
                    ]
                }
            )

    if source_types:
        clean_types = sorted({t.strip().lower() for t in source_types if t and t.strip()})
        if len(clean_types) == 1:
            clauses.append({"source_type": {"$eq": clean_types[0]}})
        elif len(clean_types) > 1:
            clauses.append({"source_type": {"$in": clean_types}})

    if strict_db_sync_only:
        clauses.append({"strict_db_sync_eligible": {"$eq": True}})

    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def _match_to_retrieved_chunk(match: Dict[str, Any]) -> RetrievedChunk:
    meta = dict(match.get("metadata") or {})
    text = str(meta.get("text") or "").strip()
    tags = meta.get("category_tags")
    missing = meta.get("missing_fields")
    return RetrievedChunk(
        chunk_id=str(match.get("id") or ""),
        score=round(float(match.get("score") or 0.0), 4),
        content=text,
        bank_code=str(meta.get("bank_code") or "unknown"),
        bank_name=str(meta.get("bank_name") or "Unknown Bank"),
        loan_name=meta.get("loan_name"),
        primary_category=meta.get("primary_category"),
        category_tags=list(tags) if isinstance(tags, list) else [],
        source_type=str(meta.get("source_type") or "json"),
        section=str(meta.get("section") or "overview"),
        source_url=meta.get("source_url"),
        missing_fields=list(missing) if isinstance(missing, list) else [],
        strict_db_sync_eligible=meta.get("strict_db_sync_eligible"),
        verified_at=meta.get("verified_at"),
        metadata={k: v for k, v in meta.items() if k != "text"},
    )


class PineconeRagStore:
    """Manages Gemini embeddings and Pinecone vector indexing, search, and cleanup via LangChain."""

    def __init__(self, settings: RagSettings) -> None:
        self.settings = settings
        self._embeddings: Any = None
        self._pc: Any = None
        self._index: Any = None

    def _ensure_credentials(self, require_gemini: bool = True, require_pinecone: bool = True) -> None:
        if require_gemini and not self.settings.has_gemini_key:
            raise RuntimeError("GEMINI_API_KEY is not configured in environment variables.")
        if require_pinecone and not self.settings.has_pinecone_key:
            raise RuntimeError("PINECONE_API_KEY is not configured in environment variables.")

    def get_embeddings(self) -> Any:
        """Lazily initialize LangChain GoogleGenerativeAIEmbeddings for gemini-embedding-2."""
        if self._embeddings is not None:
            return self._embeddings
        self._ensure_credentials(require_gemini=True, require_pinecone=False)
        try:
            from langchain_google_genai import GoogleGenerativeAIEmbeddings
        except ImportError as exc:
            raise RuntimeError(
                "langchain-google-genai is not installed. Install backend/requirements.txt."
            ) from exc

        model_name = self.settings.gemini_embedding_model
        if not model_name.startswith("models/"):
            model_name = f"models/{model_name}"

        self._embeddings = GoogleGenerativeAIEmbeddings(
            model=model_name,
            google_api_key=self.settings.gemini_api_key,
        )
        return self._embeddings

    def _get_pinecone_client(self) -> Any:
        if self._pc is not None:
            return self._pc
        self._ensure_credentials(require_gemini=False, require_pinecone=True)
        try:
            from pinecone import Pinecone
        except ImportError as exc:
            raise RuntimeError("pinecone package is not installed. Install backend/requirements.txt.") from exc
        self._pc = Pinecone(api_key=self.settings.pinecone_api_key)
        return self._pc

    def ensure_index_exists(self) -> Any:
        """Return Pinecone index handle, creating a serverless cosine index if absent."""
        if self._index is not None:
            return self._index

        pc = self._get_pinecone_client()
        existing = pc.list_indexes()
        existing_names = {
            idx["name"] if isinstance(idx, dict) else idx.name
            for idx in (existing.indexes if hasattr(existing, "indexes") else existing)
        }
        if self.settings.pinecone_index_name not in existing_names:
            from pinecone import ServerlessSpec

            logger.info(
                "Creating Pinecone serverless index '%s' (dim=%d, cloud=%s, region=%s)",
                self.settings.pinecone_index_name,
                self.settings.gemini_embedding_dimension,
                self.settings.pinecone_cloud,
                self.settings.pinecone_region,
            )
            pc.create_index(
                name=self.settings.pinecone_index_name,
                dimension=self.settings.gemini_embedding_dimension,
                metric="cosine",
                spec=ServerlessSpec(
                    cloud=self.settings.pinecone_cloud,
                    region=self.settings.pinecone_region,
                ),
            )
            # Wait briefly until index becomes ready
            for _ in range(20):
                desc = pc.describe_index(self.settings.pinecone_index_name)
                ready = getattr(getattr(desc, "status", None), "ready", None)
                if ready is None and isinstance(desc, dict):
                    ready = desc.get("status", {}).get("ready")
                if ready:
                    break
                time.sleep(1.5)

        self._index = pc.Index(self.settings.pinecone_index_name)
        return self._index

    def as_langchain_vectorstore(self, namespace: Optional[str] = None) -> Any:
        """Return a LangChain PineconeVectorStore instance bound to the configured index."""
        try:
            from langchain_pinecone import PineconeVectorStore
        except ImportError as exc:
            raise RuntimeError("langchain-pinecone is not installed. Install backend/requirements.txt.") from exc
        index = self.ensure_index_exists()
        return PineconeVectorStore(
            index=index,
            embedding=self.get_embeddings(),
            text_key="text",
            namespace=namespace or self.settings.pinecone_namespace,
        )

    def _embed_batch_documents(self, texts: List[str]) -> List[List[float]]:
        embedder = self.get_embeddings()
        dim = self.settings.gemini_embedding_dimension

        def _call() -> List[List[float]]:
            try:
                return embedder.embed_documents(texts, output_dimensionality=dim)
            except TypeError:
                return embedder.embed_documents(texts)

        return retry_with_backoff(
            _call,
            max_retries=self.settings.llm_max_retries,
            operation_name="gemini_embed_documents",
        )

    def _embed_query(self, query: str) -> List[float]:
        embedder = self.get_embeddings()
        dim = self.settings.gemini_embedding_dimension

        def _call() -> List[float]:
            try:
                return embedder.embed_query(query, output_dimensionality=dim)
            except TypeError:
                return embedder.embed_query(query)

        return retry_with_backoff(
            _call,
            max_retries=self.settings.llm_max_retries,
            operation_name="gemini_embed_query",
        )

    def upsert_chunks(
        self,
        chunks: Sequence[RagChunk],
        namespace: Optional[str] = None,
    ) -> int:
        """Embed chunks with Gemini and idempotently upsert into Pinecone in batches."""
        if not chunks:
            return 0
        self._ensure_credentials(require_gemini=True, require_pinecone=True)
        index = self.ensure_index_exists()
        target_ns = namespace or self.settings.pinecone_namespace
        batch_size = max(1, min(self.settings.pinecone_batch_size, 100))
        upserted = 0

        for start in range(0, len(chunks), batch_size):
            batch = list(chunks[start : start + batch_size])
            texts = [c.content for c in batch]
            vectors = self._embed_batch_documents(texts)
            if len(vectors) != len(batch):
                raise RuntimeError(
                    f"Embedding count mismatch: expected {len(batch)}, received {len(vectors)}"
                )
            payload = [
                {
                    "id": chunk.chunk_id,
                    "values": vec,
                    "metadata": chunk.metadata,
                }
                for chunk, vec in zip(batch, vectors)
            ]
            retry_with_backoff(
                lambda p=payload: index.upsert(vectors=p, namespace=target_ns),
                max_retries=self.settings.llm_max_retries,
                operation_name="pinecone_upsert",
            )
            upserted += len(payload)
            logger.info("Upserted %d/%d vectors into Pinecone namespace '%s'", upserted, len(chunks), target_ns)

        return upserted

    def similarity_search(
        self,
        query: str,
        top_k: int = 6,
        bank_codes: Optional[Sequence[str]] = None,
        categories: Optional[Sequence[str]] = None,
        source_types: Optional[Sequence[str]] = None,
        strict_db_sync_only: bool = False,
        min_score: Optional[float] = None,
        namespace: Optional[str] = None,
    ) -> List[RetrievedChunk]:
        """Semantic vector search with metadata filtering by bank, category, and source type."""
        self._ensure_credentials(require_gemini=True, require_pinecone=True)
        index = self.ensure_index_exists()
        target_ns = namespace or self.settings.pinecone_namespace
        query_vector = self._embed_query(query)
        metadata_filter = build_pinecone_filter(
            bank_codes=bank_codes,
            categories=categories,
            source_types=source_types,
            strict_db_sync_only=strict_db_sync_only,
        )

        response = retry_with_backoff(
            lambda: index.query(
                vector=query_vector,
                top_k=max(1, min(top_k, self.settings.max_top_k)),
                include_metadata=True,
                namespace=target_ns,
                filter=metadata_filter,
            ),
            max_retries=self.settings.llm_max_retries,
            operation_name="pinecone_query",
        )

        raw_matches = response.get("matches", []) if isinstance(response, dict) else getattr(response, "matches", [])
        threshold = self.settings.min_similarity_score if min_score is None else min_score
        results: List[RetrievedChunk] = []
        for match in raw_matches:
            normalized = match if isinstance(match, dict) else {
                "id": getattr(match, "id", ""),
                "score": getattr(match, "score", 0.0),
                "metadata": getattr(match, "metadata", {}),
            }
            chunk = _match_to_retrieved_chunk(normalized)
            if chunk.score >= threshold:
                results.append(chunk)
        return results

    def delete_vectors(
        self,
        namespace: Optional[str] = None,
        bank_codes: Optional[Sequence[str]] = None,
        delete_all: bool = False,
    ) -> Dict[str, Any]:
        """Delete all vectors in a namespace or selectively by bank_code."""
        self._ensure_credentials(require_gemini=False, require_pinecone=True)
        index = self.ensure_index_exists()
        target_ns = namespace or self.settings.pinecone_namespace
        if delete_all:
            index.delete(delete_all=True, namespace=target_ns)
            return {"deleted": "all", "namespace": target_ns}
        if bank_codes:
            flt = build_pinecone_filter(bank_codes=bank_codes)
            index.delete(filter=flt, namespace=target_ns)
            return {"deleted": "filtered", "namespace": target_ns, "bank_codes": list(bank_codes)}
        raise ValueError("Specify either delete_all=True or non-empty bank_codes.")

    def describe_stats(self) -> Dict[str, Any]:
        """Return Pinecone index statistics if configured."""
        if not self.settings.has_pinecone_key:
            return {"configured": False, "status": "PINECONE_API_KEY not set"}
        try:
            index = self.ensure_index_exists()
            raw = index.describe_index_stats()
            if isinstance(raw, dict):
                return {"configured": True, "index_name": self.settings.pinecone_index_name, **raw}
            return {
                "configured": True,
                "index_name": self.settings.pinecone_index_name,
                "dimension": getattr(raw, "dimension", None),
                "total_vector_count": getattr(raw, "total_vector_count", None),
                "namespaces": {
                    ns: {"vector_count": getattr(info, "vector_count", 0)}
                    for ns, info in (getattr(raw, "namespaces", {}) or {}).items()
                },
            }
        except Exception as exc:
            logger.warning("Failed to fetch Pinecone stats: %s", exc)
            return {"configured": True, "error": "Unable to retrieve Pinecone index statistics."}
