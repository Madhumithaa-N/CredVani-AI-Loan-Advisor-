"""LangChain RAG orchestration with strict grounding, citations, and missing-data safeguards."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .banks import BANK_BY_CODE, LANGUAGE_NAMES, resolve_bank_code
from .chunker import chunk_documents
from .config import RagSettings
from .ingest import ingest_all_sources
from .models import (
    CitationSource,
    IndexRequest,
    IndexResponse,
    QueryRequest,
    QueryResponse,
    RetrieveRequest,
    RetrieveResponse,
    RetrievedChunk,
)
from .mssql_loader import MssqlLoanRepository
from .vectorstore import PineconeRagStore, retry_with_backoff

logger = logging.getLogger("credvani.rag.pipeline")

SYSTEM_PROMPT_TEMPLATE = """You are CredVaniAI, an objective, evidence-grounded Indian loan advisory assistant covering 8 banks (Axis Bank, Canara Bank, HDFC Bank, ICICI Bank, Indian Overseas Bank, India Post Payments Bank / IPPB, State Bank of India, and Union Bank of India).

STRICT GROUNDING RULES (MANDATORY):
1. Answer EXCLUSIVELY using the verified context blocks provided below ([S1], [S2], ... and [DB1], [DB2], ...).
2. NEVER invent, estimate, or extrapolate interest rates, loan amounts, tenures, processing fees, age limits, credit score thresholds, or eligibility criteria that do not appear verbatim in the provided context.
3. For every factual claim, cite the source ID inline (e.g., [S1]) and state the exact bank name. Include official source URLs from the context blocks when available.
4. If a requested detail, bank, or category is missing, marked "Not disclosed", or unavailable (for example, Union Bank of India's snapshot currently has 0 products due to portal timeout), explicitly state that the information is missing/unavailable in the current dataset.
5. If a product notes a lending partner or referral-only arrangement (for example, IPPB distributing partner loans), clearly disclose that caveat.
6. Respond strictly in {target_language}. Keep official bank names, acronyms (EMI, CIBIL, KCC, MSME, RLLR, EBLR, MCLR, APR, FOIR, GST, ITR), and official URLs unchanged.
7. Be concise, well-structured (bullet points or compact comparison), and do not add unsupported disclaimers beyond the facts."""

USER_PROMPT_TEMPLATE = """User Question: {question}

{coverage_warnings_block}

Verified Retrieved Context:
{context_block}

Structured SQL Database Records (CredVaniAI_DB):
{mssql_block}

Provide a grounded, well-cited answer following all strict grounding rules."""


def detect_query_coverage_warnings(
    query: str,
    bank_codes: Optional[Sequence[str]] = None,
) -> List[str]:
    """Flag known bank data gaps (e.g., Union Bank 0 products, IPPB referral-only) early."""
    warnings: List[str] = []
    mentioned_codes = set(bank_codes or [])
    lower_q = query.lower()
    for code, spec in BANK_BY_CODE.items():
        if any(alias in lower_q for alias in spec.aliases):
            mentioned_codes.add(code)

    for code in sorted(mentioned_codes):
        spec = BANK_BY_CODE.get(code)
        if not spec:
            continue
        if code == "unionbank":
            warnings.append(
                "Union Bank of India currently has 0 scraped loan products in the local dataset "
                "because official portal URLs timed out during scraping. Do not quote specific rates or terms for Union Bank."
            )
        elif code == "ippb":
            warnings.append(
                "India Post Payments Bank (IPPB) operates primarily as a referral/doorstep partner "
                "for external lenders (e.g., HDFC Bank); verify partner terms and missing document lists directly."
            )
    return warnings


def format_context_blocks(chunks: Sequence[RetrievedChunk]) -> str:
    if not chunks:
        return "(No vector context chunks cleared the relevance threshold.)"
    blocks: List[str] = []
    for idx, ch in enumerate(chunks, start=1):
        missing = ", ".join(ch.missing_fields) if ch.missing_fields else "None listed"
        url_line = ch.source_url or "Not available"
        blocks.append(
            f"[S{idx}] Bank: {ch.bank_name} ({ch.bank_code}) | Product: {ch.loan_name or 'N/A'} | "
            f"Category: {ch.primary_category or 'unspecified'} | Source Type: {ch.source_type} | "
            f"Relevance: {ch.score:.3f} | Official URL: {url_line} | Missing Fields: {missing}\n"
            f"{ch.content}"
        )
    return "\n\n---\n\n".join(blocks)


def format_mssql_blocks(rows: Sequence[Dict[str, Any]]) -> str:
    if not rows:
        return "(No live MSSQL records attached for this query.)"
    lines: List[str] = []
    for idx, row in enumerate(rows[:8], start=1):
        lines.append(
            f"[DB{idx}] Bank: {row.get('lender_name')} | Product: {row.get('loan_name')} | "
            f"Category: {row.get('category_slug')} | Rate: {row.get('interest_rate')}% p.a. | "
            f"Amount: ₹{row.get('minimum_amount')}–₹{row.get('maximum_amount')} | "
            f"Max Tenure: {row.get('maximum_tenure')} months | Fee: {row.get('processing_fee')} | "
            f"URL: {row.get('official_source_url') or 'Not available'}"
        )
    return "\n".join(lines)


def build_citations_from_chunks(chunks: Sequence[RetrievedChunk]) -> List[CitationSource]:
    """Derive deduplicated verified citations strictly from retrieved chunks."""
    citations: List[CitationSource] = []
    seen_keys = set()
    for idx, ch in enumerate(chunks, start=1):
        dedupe_key = (ch.bank_code, (ch.loan_name or "").lower(), ch.source_url or "", ch.source_type)
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        citations.append(
            CitationSource(
                source_id=f"S{idx}",
                bank_code=ch.bank_code,
                bank_name=ch.bank_name,
                loan_name=ch.loan_name,
                primary_category=ch.primary_category,
                source_type=ch.source_type,
                source_url=ch.source_url,
                score=ch.score,
                data_completeness_status=ch.metadata.get("data_completeness_status"),
                missing_fields=ch.missing_fields,
            )
        )
    return citations


def collect_missing_info_notes(
    chunks: Sequence[RetrievedChunk],
    coverage_warnings: Sequence[str],
) -> List[str]:
    notes: List[str] = list(coverage_warnings)
    for ch in chunks:
        if ch.source_type == "coverage_report" and ch.metadata.get("data_completeness_status") == "empty":
            msg = f"{ch.bank_name}: 0 scraped product records available."
            if msg not in notes:
                notes.append(msg)
        if ch.missing_fields:
            label = f"{ch.bank_name} - {ch.loan_name or 'Scheme'}: missing {', '.join(ch.missing_fields[:6])}"
            if label not in notes:
                notes.append(label)
    return notes[:12]


class CredVaniRagPipeline:
    """End-to-end RAG orchestration service reusing CredVaniAI's 8-bank corpus and MSSQL."""

    def __init__(
        self,
        settings: RagSettings,
        vector_store: Optional[PineconeRagStore] = None,
        mssql_repo: Optional[MssqlLoanRepository] = None,
        llm_callable: Optional[Callable[[str, str], Tuple[str, str]]] = None,
    ) -> None:
        self.settings = settings
        self.vector_store = vector_store or PineconeRagStore(settings)
        self.mssql_repo = mssql_repo or MssqlLoanRepository(settings)
        self._llm_callable = llm_callable
        self._llm_instance: Any = None
        self._fallback_llm_instance: Any = None

    def _get_langchain_llm(self, model_name: str) -> Any:
        if not self.settings.has_gemini_key:
            raise RuntimeError("GEMINI_API_KEY is not configured in environment variables.")
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI
        except ImportError as exc:
            raise RuntimeError(
                "langchain-google-genai is not installed. Install backend/requirements.txt."
            ) from exc

        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=self.settings.gemini_api_key,
            timeout=self.settings.llm_timeout_seconds,
            max_retries=self.settings.llm_max_retries,
        )

    def _invoke_llm(self, system_prompt: str, user_prompt: str) -> Tuple[str, str]:
        """Run LangChain LCEL prompt | LLM | StrOutputParser with fallback model on 503."""
        if self._llm_callable is not None:
            return self._llm_callable(system_prompt, user_prompt)

        from langchain_core.output_parsers import StrOutputParser
        from langchain_core.prompts import ChatPromptTemplate

        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", "{system_prompt}"),
                ("human", "{user_prompt}"),
            ]
        )

        if self._llm_instance is None:
            self._llm_instance = self._get_langchain_llm(self.settings.gemini_llm_model)

        chain = prompt | self._llm_instance | StrOutputParser()
        try:
            text = retry_with_backoff(
                lambda: chain.invoke({"system_prompt": system_prompt, "user_prompt": user_prompt}),
                max_retries=self.settings.llm_max_retries,
                operation_name="gemini_rag_generate",
            )
            return str(text).strip(), self.settings.gemini_llm_model
        except Exception as exc:
            msg = str(exc).upper()
            if "503" in msg or "UNAVAILABLE" in msg:
                if self._fallback_llm_instance is None:
                    self._fallback_llm_instance = self._get_langchain_llm(self.settings.gemini_fallback_llm_model)
                fb_chain = prompt | self._fallback_llm_instance | StrOutputParser()
                fb_text = fb_chain.invoke({"system_prompt": system_prompt, "user_prompt": user_prompt})
                return str(fb_text).strip(), self.settings.gemini_fallback_llm_model
            raise

    def index(self, request: IndexRequest) -> IndexResponse:
        """Ingest, clean, chunk, and optionally embed + upsert all 8 bank sources into Pinecone."""
        started = time.perf_counter()
        target_ns = request.namespace or self.settings.pinecone_namespace

        ingestion = ingest_all_sources(
            settings=self.settings,
            bank_codes=request.bank_codes,
            include_markdown_reports=request.include_markdown_reports,
            include_local_pdfs=request.include_local_pdfs,
            include_local_html=request.include_local_html,
            include_remote_pdfs=request.include_remote_pdfs,
            include_mssql=request.include_mssql,
            max_remote_pdfs_per_bank=request.max_remote_pdfs_per_bank,
        )

        chunks = chunk_documents(
            ingestion.documents,
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
        )

        warnings = list(ingestion.warnings)
        errors = list(ingestion.errors)
        upserted = 0
        skipped = 0

        if not request.dry_run:
            if request.clear_namespace_first:
                self.vector_store.delete_vectors(namespace=target_ns, delete_all=True)
            upserted, skipped = self.vector_store.upsert_chunks(
                chunks,
                namespace=target_ns,
                skip_existing=request.skip_existing and not request.clear_namespace_first,
            )

        duration_ms = int((time.perf_counter() - started) * 1000)
        if request.dry_run:
            status = "dry_run"
        elif errors:
            status = "partial"
        else:
            status = "completed"

        return IndexResponse(
            status=status,
            dry_run=request.dry_run,
            namespace=target_ns,
            documents_loaded=len(ingestion.documents),
            chunks_created=len(chunks),
            vectors_upserted=upserted,
            vectors_skipped=skipped,
            banks_indexed=ingestion.banks_loaded,
            source_type_counts=ingestion.source_type_counts,
            warnings=warnings,
            errors=errors,
            duration_ms=duration_ms,
        )

    def retrieve(self, request: RetrieveRequest) -> RetrieveResponse:
        """Perform semantic search with bank and loan-category metadata filtering."""
        coverage_warnings = detect_query_coverage_warnings(request.query, request.bank_codes)
        results = self.vector_store.similarity_search(
            query=request.query,
            top_k=min(request.top_k, self.settings.max_top_k),
            bank_codes=request.bank_codes,
            categories=request.categories,
            source_types=request.source_types,
            strict_db_sync_only=request.strict_db_sync_only,
            min_score=request.min_score,
            namespace=request.namespace,
        )
        filters_applied: Dict[str, Any] = {
            "bank_codes": request.bank_codes,
            "categories": request.categories,
            "source_types": request.source_types,
            "strict_db_sync_only": request.strict_db_sync_only,
            "min_score": self.settings.min_similarity_score if request.min_score is None else request.min_score,
        }
        return RetrieveResponse(
            query=request.query,
            filters_applied=filters_applied,
            total_results=len(results),
            results=results,
            coverage_warnings=coverage_warnings,
        )

    def query(self, request: QueryRequest) -> QueryResponse:
        """Execute full grounded RAG query with Pinecone retrieval, MSSQL enrichment, and Gemini LLM."""
        lang_code = request.language if request.language in LANGUAGE_NAMES else "en"
        target_language = LANGUAGE_NAMES[lang_code]

        retrieve_resp = self.retrieve(request)
        chunks = retrieve_resp.results
        coverage_warnings = retrieve_resp.coverage_warnings

        # Optional structured enrichment from CredVaniAI_DB (MSSQL)
        mssql_rows: List[Dict[str, Any]] = []
        if request.include_mssql_context and self.settings.enable_mssql_enrichment and self.mssql_repo.is_configured:
            mssql_rows = self.mssql_repo.fetch_structured_loans(
                bank_codes=request.bank_codes,
                categories=request.categories,
                limit=8,
            )

        # Refuse to hallucinate when neither vector store nor MSSQL yields verified evidence
        if not chunks and not mssql_rows:
            missing_notes = list(coverage_warnings) or [
                "No sufficiently relevant records matched the query and active filters in the indexed bank corpus."
            ]
            answer = (
                "I do not have enough verified bank loan data to answer this question accurately. "
                + (" ".join(coverage_warnings) + " " if coverage_warnings else "")
                + "Try broadening your bank/category filter or check the official lender portal directly."
            )
            return QueryResponse(
                query=request.query,
                language=lang_code,
                answer=answer,
                grounding_status="insufficient_context",
                confidence_score=0.0,
                sources=[],
                banks_referenced=[],
                missing_information_notes=missing_notes,
                mssql_records_used=0,
                retrieved_chunks_count=0,
                model_used=None,
                embedding_model_used=self.settings.gemini_embedding_model,
            )

        # Build strictly grounded prompt
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(target_language=target_language)
        coverage_block = (
            "Known Dataset Coverage Warnings:\n- " + "\n- ".join(coverage_warnings)
            if coverage_warnings
            else ""
        )
        user_prompt = USER_PROMPT_TEMPLATE.format(
            question=request.query,
            coverage_warnings_block=coverage_block,
            context_block=format_context_blocks(chunks),
            mssql_block=format_mssql_blocks(mssql_rows),
        )

        answer_text, model_used = self._invoke_llm(system_prompt, user_prompt)
        if not answer_text:
            raise RuntimeError("Gemini LLM returned an empty response.")

        citations = build_citations_from_chunks(chunks)
        banks_referenced = sorted(
            {c.bank_name for c in citations}
            | {str(r["lender_name"]) for r in mssql_rows if r.get("lender_name")}
        )
        missing_notes = collect_missing_info_notes(chunks, coverage_warnings)

        # Determine honest grounding status & confidence score
        top_score = max((c.score for c in chunks), default=0.0)
        if mssql_rows and top_score == 0.0:
            confidence = 0.72
            grounding_status = "partial"
        else:
            confidence = round(min(1.0, max(0.0, top_score)), 3)
            has_gaps = bool(coverage_warnings) or any(
                c.metadata.get("data_completeness_status") in {"empty", "incomplete"}
                for c in chunks
            )
            grounding_status = "partial" if (has_gaps or confidence < 0.55) else "grounded"

        return QueryResponse(
            query=request.query,
            language=lang_code,
            answer=answer_text,
            grounding_status=grounding_status,
            confidence_score=confidence,
            sources=citations,
            banks_referenced=banks_referenced,
            missing_information_notes=missing_notes,
            mssql_records_used=len(mssql_rows),
            retrieved_chunks_count=len(chunks),
            model_used=model_used,
            embedding_model_used=self.settings.gemini_embedding_model,
        )

    def get_corpus_summary(self) -> Dict[str, Any]:
        """Compute local 8-bank corpus stats without calling external APIs."""
        ingestion = ingest_all_sources(
            settings=self.settings,
            include_markdown_reports=True,
            include_local_pdfs=False,
            include_local_html=False,
            include_remote_pdfs=False,
            include_mssql=False,
        )
        banks_info = []
        for code, spec in BANK_BY_CODE.items():
            banks_info.append(
                {
                    "bank_code": code,
                    "bank_name": spec.bank_name,
                    "snapshot_file": spec.snapshot_filename,
                    "documents_available": ingestion.banks_loaded.get(code, 0),
                    "notes": spec.notes or None,
                }
            )
        return {
            "total_documents": len(ingestion.documents),
            "source_type_counts": ingestion.source_type_counts,
            "banks": banks_info,
            "warnings": ingestion.warnings,
            "pinecone": self.vector_store.describe_stats(),
            "mssql_configured": self.mssql_repo.is_configured,
        }


def infer_bank_filter_from_text(query: str) -> Optional[str]:
    """Utility helper to resolve explicit bank mentions if callers want auto-filtering."""
    return resolve_bank_code(query)
