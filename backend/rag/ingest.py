"""Ingestion orchestrator for all 8 bank JSON snapshots, PDFs, HTMLs, reports, and MSSQL."""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .banks import BANK_REGISTRY, BankSpec, resolve_bank_code
from .config import RagSettings
from .models import RagDocument
from .mssql_loader import MssqlLoanRepository
from .preprocessors import (
    build_coverage_report_document,
    clean_markdown_report,
    ensure_path_within,
    fetch_and_extract_remote_pdf,
    load_local_html_document,
    load_local_pdf_document,
    product_json_to_rag_document,
)

logger = logging.getLogger("credvani.rag.ingest")


@dataclass
class IngestionResult:
    documents: List[RagDocument] = field(default_factory=list)
    banks_loaded: Dict[str, int] = field(default_factory=dict)
    source_type_counts: Dict[str, int] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


def _match_bank_from_filename(path: Path) -> Optional[BankSpec]:
    stem = path.stem.lower()
    code = resolve_bank_code(stem)
    if code:
        for spec in BANK_REGISTRY:
            if spec.bank_code == code:
                return spec
    return None


def ingest_bank_json_snapshots(
    settings: RagSettings,
    bank_specs: Sequence[BankSpec],
    result: IngestionResult,
    include_remote_pdfs: bool = False,
    max_remote_pdfs_per_bank: int = 5,
) -> None:
    """Read existing scraped JSON files strictly read-only without modifying scraping code."""
    data_dir = settings.data_dir
    if not data_dir.exists():
        result.errors.append(f"Data directory not found: {data_dir}")
        return

    for spec in bank_specs:
        candidate = data_dir / spec.snapshot_filename
        try:
            safe_path = ensure_path_within(candidate, data_dir)
        except ValueError as exc:
            result.errors.append(str(exc))
            continue

        if not safe_path.is_file():
            result.warnings.append(f"Snapshot missing for {spec.bank_name}: {spec.snapshot_filename}")
            continue

        try:
            dataset = json.loads(safe_path.read_text(encoding="utf-8"))
        except Exception as exc:
            msg = f"Failed to parse JSON snapshot for {spec.bank_name} ({spec.snapshot_filename}): {exc}"
            logger.error(msg)
            result.errors.append(msg)
            continue

        products = dataset.get("products") if isinstance(dataset, dict) else []
        if not isinstance(products, list):
            products = []

        bank_doc_count = 0
        remote_pdf_urls_seen: List[str] = []
        pdf_meta_map: Dict[str, Dict[str, Optional[str]]] = {}

        for product in products:
            doc = product_json_to_rag_document(product, spec, dataset)
            if doc is not None:
                result.documents.append(doc)
                bank_doc_count += 1
                if include_remote_pdfs and settings.allow_remote_pdf_fetch:
                    for pdf_url in doc.source_pdfs:
                        if pdf_url not in pdf_meta_map:
                            remote_pdf_urls_seen.append(pdf_url)
                            pdf_meta_map[pdf_url] = {
                                "category": doc.primary_category,
                                "loan_name": doc.loan_name,
                                "product_id": doc.product_id,
                            }

        # Always emit a bank-level coverage summary (vital for empty/blocked banks like Union Bank)
        coverage_doc = build_coverage_report_document(dataset, spec)
        result.documents.append(coverage_doc)
        bank_doc_count += 1
        if len(products) == 0:
            result.warnings.append(
                f"{spec.bank_name} snapshot contains 0 products; indexed coverage/missing-data report only."
            )

        # Optional allowlisted remote PDF ingestion (off by default for offline/fast runs)
        if include_remote_pdfs and settings.allow_remote_pdf_fetch and max_remote_pdfs_per_bank > 0:
            for pdf_url in remote_pdf_urls_seen[:max_remote_pdfs_per_bank]:
                meta = pdf_meta_map[pdf_url]
                pdf_doc = fetch_and_extract_remote_pdf(
                    pdf_url,
                    bank_spec=spec,
                    timeout_seconds=settings.remote_fetch_timeout_seconds,
                    max_bytes=settings.max_remote_pdf_bytes,
                    primary_category=meta["category"],
                    loan_name=meta["loan_name"],
                    product_id=meta["product_id"],
                )
                if pdf_doc is not None:
                    result.documents.append(pdf_doc)
                    bank_doc_count += 1
                else:
                    result.warnings.append(f"Skipped/failed remote PDF for {spec.bank_name}: {pdf_url}")

        result.banks_loaded[spec.bank_code] = result.banks_loaded.get(spec.bank_code, 0) + bank_doc_count
        logger.info("Loaded %d RAG documents from %s (%d products)", bank_doc_count, spec.snapshot_filename, len(products))


def ingest_markdown_reports(
    settings: RagSettings,
    bank_specs: Sequence[BankSpec],
    result: IngestionResult,
) -> None:
    """Ingest existing markdown audit reports from backend/data/."""
    data_dir = settings.data_dir
    for spec in bank_specs:
        if not spec.report_filename:
            continue
        candidate = data_dir / spec.report_filename
        try:
            safe_path = ensure_path_within(candidate, data_dir)
        except ValueError as exc:
            result.errors.append(str(exc))
            continue
        if not safe_path.is_file():
            continue
        try:
            raw_md = safe_path.read_text(encoding="utf-8", errors="ignore")
            doc = clean_markdown_report(raw_md, spec, spec.report_filename)
            if doc:
                result.documents.append(doc)
                result.banks_loaded[spec.bank_code] = result.banks_loaded.get(spec.bank_code, 0) + 1
        except Exception as exc:
            result.errors.append(f"Failed to read markdown report {spec.report_filename}: {exc}")


def ingest_local_directory(
    directory: Optional[Path],
    extensions: Sequence[str],
    allowed_bank_codes: Optional[set],
    result: IngestionResult,
    loader_kind: str,
) -> None:
    """Ingest optional local PDF or HTML documents safely inside configured directories."""
    if directory is None:
        return
    if not directory.exists() or not directory.is_dir():
        result.warnings.append(f"Configured {loader_kind.upper()} directory does not exist: {directory}")
        return

    for file_path in sorted(directory.rglob("*")):
        if not file_path.is_file() or file_path.suffix.lower() not in extensions:
            continue
        bank_spec = _match_bank_from_filename(file_path) or _match_bank_from_filename(file_path.parent)
        if bank_spec is None:
            result.warnings.append(f"Could not infer bank for {loader_kind.upper()} file '{file_path.name}'; skipping.")
            continue
        if allowed_bank_codes and bank_spec.bank_code not in allowed_bank_codes:
            continue
        try:
            if loader_kind == "pdf":
                doc = load_local_pdf_document(file_path, base_dir=directory, bank_spec=bank_spec)
            else:
                doc = load_local_html_document(file_path, base_dir=directory, bank_spec=bank_spec)
            if doc is not None:
                result.documents.append(doc)
                result.banks_loaded[bank_spec.bank_code] = result.banks_loaded.get(bank_spec.bank_code, 0) + 1
        except Exception as exc:
            result.errors.append(f"Failed to ingest {loader_kind.upper()} '{file_path.name}': {exc}")


def ingest_all_sources(
    settings: RagSettings,
    bank_codes: Optional[Sequence[str]] = None,
    include_markdown_reports: bool = True,
    include_local_pdfs: bool = True,
    include_local_html: bool = True,
    include_remote_pdfs: bool = False,
    include_mssql: bool = False,
    max_remote_pdfs_per_bank: int = 5,
) -> IngestionResult:
    """Run complete multi-source ingestion across all 8 banks."""
    result = IngestionResult()
    allowed_set = set(bank_codes) if bank_codes else None
    selected_specs = [s for s in BANK_REGISTRY if not allowed_set or s.bank_code in allowed_set]

    ingest_bank_json_snapshots(
        settings=settings,
        bank_specs=selected_specs,
        result=result,
        include_remote_pdfs=include_remote_pdfs,
        max_remote_pdfs_per_bank=max_remote_pdfs_per_bank,
    )

    if include_markdown_reports:
        ingest_markdown_reports(settings=settings, bank_specs=selected_specs, result=result)

    if include_local_pdfs and settings.pdf_dir:
        ingest_local_directory(settings.pdf_dir, (".pdf",), allowed_set, result, loader_kind="pdf")

    if include_local_html and settings.html_dir:
        ingest_local_directory(settings.html_dir, (".html", ".htm"), allowed_set, result, loader_kind="html")

    if include_mssql:
        repo = MssqlLoanRepository(settings)
        if repo.is_configured:
            mssql_docs = repo.load_as_rag_documents(bank_codes=bank_codes)
            for doc in mssql_docs:
                result.documents.append(doc)
                result.banks_loaded[doc.bank_code] = result.banks_loaded.get(doc.bank_code, 0) + 1
            logger.info("Loaded %d structured loan documents from MSSQL", len(mssql_docs))
        else:
            result.warnings.append("include_mssql=True requested, but MSSQL environment variables are not configured.")

    counts = Counter(doc.source_type for doc in result.documents)
    result.source_type_counts = dict(sorted(counts.items()))
    return result
