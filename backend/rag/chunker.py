"""Structure-aware document chunker preserving flat Pinecone-compatible metadata."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Sequence

from .models import RagChunk, RagDocument

_MAX_METADATA_TEXT_CHARS = 1800
_MAX_METADATA_LIST_ITEMS = 25


def _fallback_recursive_split(text: str, chunk_size: int, chunk_overlap: int) -> List[str]:
    """Deterministic recursive splitter matching LangChain RecursiveCharacterTextSplitter semantics."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    separators = ["\n\n", "\n", ". ", "; ", ", ", " "]
    return _split_recursive(cleaned, separators, chunk_size, chunk_overlap)


def _split_recursive(text: str, separators: Sequence[str], chunk_size: int, chunk_overlap: int) -> List[str]:
    if len(text) <= chunk_size:
        return [text.strip()] if text.strip() else []

    if not separators:
        step = max(1, chunk_size - chunk_overlap)
        return [text[i : i + chunk_size].strip() for i in range(0, len(text), step) if text[i : i + chunk_size].strip()]

    sep = separators[0]
    parts = text.split(sep)
    if len(parts) == 1:
        return _split_recursive(text, separators[1:], chunk_size, chunk_overlap)

    chunks: List[str] = []
    current = ""
    for part in parts:
        piece = part.strip()
        if not piece:
            continue
        candidate = f"{current}{sep}{piece}" if current else piece
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            if current:
                chunks.append(current.strip())
                # Apply tail overlap when starting next chunk
                overlap_text = current[-chunk_overlap:].strip() if chunk_overlap > 0 else ""
                if overlap_text and len(overlap_text) + len(sep) + len(piece) <= chunk_size:
                    current = f"{overlap_text}{sep}{piece}"
                    continue
            if len(piece) > chunk_size:
                chunks.extend(_split_recursive(piece, separators[1:], chunk_size, chunk_overlap))
                current = ""
            else:
                current = piece
    if current.strip():
        chunks.append(current.strip())
    return chunks


def split_text_meaningfully(text: str, chunk_size: int = 900, chunk_overlap: int = 150) -> List[str]:
    """Use LangChain RecursiveCharacterTextSplitter when available, else stdlib fallback."""
    if not text or not text.strip():
        return []
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=["\n\n", "\n", ". ", "; ", " | ", ", ", " "],
            keep_separator=False,
        )
        return [c.strip() for c in splitter.split_text(text) if c.strip()]
    except ImportError:
        return _fallback_recursive_split(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def _sanitize_metadata_value(value: Any) -> Any:
    """Ensure metadata conforms to Pinecone rules (no None, no nested dicts)."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    if isinstance(value, list):
        clean_list = [str(item).strip() for item in value if item is not None and str(item).strip()]
        return clean_list[:_MAX_METADATA_LIST_ITEMS] if clean_list else None
    return str(value).strip() or None


def build_chunk_metadata(doc: RagDocument, chunk_text: str, chunk_index: int, chunk_total: int) -> Dict[str, Any]:
    """Build flat, filter-ready metadata dictionary for Pinecone storage."""
    raw: Dict[str, Any] = {
        "doc_id": doc.doc_id,
        "bank_code": doc.bank_code,
        "bank_name": doc.bank_name,
        "product_id": doc.product_id,
        "loan_name": doc.loan_name,
        "primary_category": doc.primary_category,
        "category_tags": doc.category_tags,
        "source_type": doc.source_type,
        "section": doc.section,
        "source_url": doc.source_url,
        "source_pdfs": doc.source_pdfs,
        "min_rate_pct": doc.min_rate_pct,
        "max_rate_pct": doc.max_rate_pct,
        "min_amount_inr": doc.min_amount_inr,
        "max_amount_inr": doc.max_amount_inr,
        "max_months": doc.max_months,
        "data_completeness_status": doc.data_completeness_status,
        "strict_db_sync_eligible": doc.strict_db_sync_eligible,
        "missing_fields": doc.missing_fields,
        "lending_partner": doc.lending_partner,
        "effective_date": doc.effective_date,
        "verified_at": doc.verified_at,
        "chunk_index": chunk_index,
        "chunk_total": chunk_total,
        "text": chunk_text[:_MAX_METADATA_TEXT_CHARS],
    }
    for k, v in doc.metadata_extra.items():
        if k not in raw:
            raw[k] = v

    return {k: cleaned for k, v in raw.items() if (cleaned := _sanitize_metadata_value(v)) is not None}


def chunk_document(doc: RagDocument, chunk_size: int = 900, chunk_overlap: int = 150) -> List[RagChunk]:
    """Split a RagDocument into overlapping chunks with contextual headers and deterministic IDs."""
    pieces = split_text_meaningfully(doc.content, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    if not pieces:
        return []

    context_header_parts = [f"Bank: {doc.bank_name}"]
    if doc.loan_name:
        context_header_parts.append(f"Product: {doc.loan_name}")
    if doc.primary_category:
        context_header_parts.append(f"Category: {doc.primary_category}")
    context_header = " | ".join(context_header_parts)

    doc_hash = hashlib.sha256(doc.doc_id.encode("utf-8")).hexdigest()[:16]
    total = len(pieces)
    chunks: List[RagChunk] = []

    for idx, piece in enumerate(pieces):
        # Prefix continuation chunks with compact identity context so retrieval preserves attribution
        if idx > 0 and not piece.lower().startswith("bank:"):
            enriched = f"{context_header}\n{piece}"
        else:
            enriched = piece
        content_hash = hashlib.sha256(enriched.encode("utf-8")).hexdigest()[:24]
        safe_bank = re.sub(r"[^a-z0-9]+", "-", doc.bank_code.lower()).strip("-") or "bank"
        chunk_id = f"{safe_bank}:{doc.source_type}:{doc_hash}:{idx}"
        metadata = build_chunk_metadata(doc, enriched, chunk_index=idx, chunk_total=total)
        metadata["content_hash"] = content_hash
        chunks.append(
            RagChunk(
                chunk_id=chunk_id,
                content=enriched,
                content_hash=content_hash,
                metadata=metadata,
            )
        )
    return chunks


def chunk_documents(
    docs: Sequence[RagDocument],
    chunk_size: int = 900,
    chunk_overlap: int = 150,
) -> List[RagChunk]:
    """Chunk a batch of documents and deduplicate identical chunk IDs."""
    all_chunks: List[RagChunk] = []
    seen_ids = set()
    for doc in docs:
        for ch in chunk_document(doc, chunk_size=chunk_size, chunk_overlap=chunk_overlap):
            if ch.chunk_id not in seen_ids:
                seen_ids.add(ch.chunk_id)
                all_chunks.append(ch)
    return all_chunks
