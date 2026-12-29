#!/usr/bin/env python3
"""CLI utility to inspect (dry-run) or index all 8 banks into Pinecone via the CredVaniAI RAG pipeline."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.rag.config import get_settings
from backend.rag.logging_utils import configure_rag_logging
from backend.rag.models import IndexRequest
from backend.rag.pipeline import CredVaniRagPipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Index CredVaniAI 8-bank loan documents into Pinecone.")
    parser.add_argument("--banks", nargs="*", help="Optional bank codes to index (e.g. sbi hdfc axis).")
    parser.add_argument("--namespace", default=None, help="Optional Pinecone namespace override.")
    parser.add_argument("--dry-run", action="store_true", help="Ingest and chunk locally without calling Gemini/Pinecone.")
    parser.add_argument("--include-remote-pdfs", action="store_true", help="Also fetch allowlisted official bank PDFs (requires RAG_ALLOW_REMOTE_PDF_FETCH=true).")
    parser.add_argument("--include-mssql", action="store_true", help="Also ingest structured loan rows from CredVaniAI_DB.")
    parser.add_argument("--clear-first", action="store_true", help="Clear target Pinecone namespace before upserting.")
    parser.add_argument("--force-reindex", action="store_true", help="Re-embed and overwrite chunks even if already in Pinecone.")
    parser.add_argument("--rpm-limit", type=int, default=None, help="Override GEMINI_EMBED_RPM_LIMIT (e.g. 0 on paid tier, 85 on free tier).")
    parser.add_argument("--no-markdown", action="store_true", help="Skip markdown coverage reports.")
    parser.add_argument("--verbose", action="store_true", help="Enable DEBUG logging.")
    args = parser.parse_args()

    from dataclasses import replace

    settings = get_settings()
    if args.rpm_limit is not None:
        settings = replace(settings, gemini_embed_rpm_limit=max(0, args.rpm_limit))
    configure_rag_logging("DEBUG" if args.verbose else settings.log_level)

    pipeline = CredVaniRagPipeline(settings=settings)
    req = IndexRequest(
        bank_codes=args.banks or None,
        namespace=args.namespace,
        dry_run=args.dry_run,
        include_markdown_reports=not args.no_markdown,
        include_remote_pdfs=args.include_remote_pdfs,
        include_mssql=args.include_mssql,
        clear_namespace_first=args.clear_first,
        skip_existing=not args.force_reindex,
    )
    resp = pipeline.index(req)
    print(json.dumps(resp.model_dump(), indent=2))
    return 0 if resp.status != "partial" else 1


if __name__ == "__main__":
    raise SystemExit(main())
