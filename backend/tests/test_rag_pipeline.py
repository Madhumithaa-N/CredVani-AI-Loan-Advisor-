"""Unit and integration tests for the CredVaniAI 8-bank RAG pipeline.

Runs with pytest (when installed) OR Python stdlib unittest:
    python3 -m unittest discover -s backend/tests -v
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

HAS_PYDANTIC = importlib.util.find_spec("pydantic") is not None
HAS_FASTAPI = importlib.util.find_spec("fastapi") is not None

from backend.rag.banks import BANK_REGISTRY, LOAN_CATEGORIES, resolve_bank_code, resolve_category_slug
from backend.rag.config import RagSettings
from backend.rag.logging_utils import redact_secrets


class TestBankRegistryAndConfig(unittest.TestCase):
    def test_all_eight_banks_registered(self) -> None:
        self.assertEqual(len(BANK_REGISTRY), 8)
        codes = {spec.bank_code for spec in BANK_REGISTRY}
        self.assertEqual(
            codes,
            {"axis", "canarabank", "hdfc", "icici", "iob", "ippb", "sbi", "unionbank"},
        )

    def test_all_eight_snapshot_files_exist(self) -> None:
        data_dir = ROOT / "backend" / "data"
        for spec in BANK_REGISTRY:
            snapshot_path = data_dir / spec.snapshot_filename
            self.assertTrue(snapshot_path.is_file(), f"Missing snapshot for {spec.bank_name}: {snapshot_path}")

    def test_bank_and_category_aliases(self) -> None:
        self.assertEqual(resolve_bank_code("State Bank of India"), "sbi")
        self.assertEqual(resolve_bank_code("Indian Overseas Bank"), "iob")
        self.assertEqual(resolve_bank_code("IPPB"), "ippb")
        self.assertEqual(resolve_bank_code("Union Bank"), "unionbank")
        self.assertIsNone(resolve_bank_code("Unknown Random Bank"))

        self.assertEqual(resolve_category_slug("housing"), "home")
        self.assertEqual(resolve_category_slug("KCC"), "agriculture")
        self.assertEqual(resolve_category_slug("MSME"), "business")
        self.assertIn("agriculture", LOAN_CATEGORIES)

    def test_secret_redaction_and_safe_status(self) -> None:
        settings = RagSettings(
            gemini_api_key="AIzaFakeSecretKeyForTesting123456",
            pinecone_api_key="pcsk_FakePineconeSecretKey123456",
            rag_admin_api_key="admin-secret-value",
        )
        # Repr must not expose secrets
        self.assertNotIn("AIzaFakeSecretKey", repr(settings))
        self.assertNotIn("pcsk_FakePinecone", repr(settings))
        self.assertNotIn("admin-secret-value", repr(settings))

        status = settings.safe_status()
        self.assertTrue(status["gemini_configured"])
        self.assertTrue(status["pinecone_configured"])
        self.assertNotIn("AIzaFakeSecretKey", json.dumps(status))

        redacted = redact_secrets("Error calling AIzaABCDEF1234567890 with Bearer my.jwt.token PWD=supersecret;")
        self.assertNotIn("AIzaABCDEF1234567890", redacted)
        self.assertNotIn("my.jwt.token", redacted)
        self.assertNotIn("supersecret", redacted)


class TestDataFilesIntegrity(unittest.TestCase):
    """Verify all 8 bank JSON snapshots parse cleanly without modifying scraped data."""

    def test_all_eight_json_snapshots_parse_with_expected_totals(self) -> None:
        data_dir = ROOT / "backend" / "data"
        total_products = 0
        counts: Dict[str, int] = {}
        for spec in BANK_REGISTRY:
            raw = json.loads((data_dir / spec.snapshot_filename).read_text(encoding="utf-8"))
            products = raw.get("products", [])
            self.assertIsInstance(products, list)
            counts[spec.bank_code] = len(products)
            total_products += len(products)
        self.assertEqual(total_products, 549)
        self.assertEqual(counts["unionbank"], 0)
        self.assertGreater(counts["icici"], 100)
        self.assertGreater(counts["axis"], 50)
        self.assertGreater(counts["hdfc"], 50)


@unittest.skipUnless(HAS_PYDANTIC, "pydantic not installed in current Python environment")
class TestRagPipelineEndToEnd(unittest.TestCase):
    """Full end-to-end tests using fake vector store and LLM (no external API calls)."""

    def test_ingest_all_eight_banks_and_chunk_metadata(self) -> None:
        from backend.rag.chunker import chunk_documents
        from backend.rag.ingest import ingest_all_sources

        settings = RagSettings(data_dir=ROOT / "backend" / "data", chunk_size=900, chunk_overlap=150)
        result = ingest_all_sources(
            settings=settings,
            include_markdown_reports=True,
            include_local_pdfs=False,
            include_local_html=False,
            include_remote_pdfs=False,
            include_mssql=False,
        )
        # 549 products + 8 coverage summaries + 3 markdown audit reports = 560 docs
        self.assertEqual(len(result.documents), 560)
        self.assertEqual(set(result.banks_loaded.keys()), {s.bank_code for s in BANK_REGISTRY})
        self.assertTrue(any("Union Bank of India" in w for w in result.warnings))

        chunks = chunk_documents(result.documents, chunk_size=900, chunk_overlap=150)
        self.assertGreater(len(chunks), len(result.documents))

        # Verify Pinecone metadata constraints (no None values, no nested dicts, unique IDs)
        ids = set()
        for ch in chunks:
            self.assertNotIn(ch.chunk_id, ids)
            ids.add(ch.chunk_id)
            self.assertIn("bank_code", ch.metadata)
            self.assertIn("bank_name", ch.metadata)
            self.assertIn("text", ch.metadata)
            for key, val in ch.metadata.items():
                self.assertIsNotNone(val, f"Metadata key {key} must not be None for Pinecone")
                self.assertNotIsInstance(val, dict, f"Metadata key {key} must not be nested dict")

    def test_html_cleaning_and_local_html_containment(self) -> None:
        from backend.rag.banks import BANK_BY_CODE
        from backend.rag.preprocessors import clean_html_to_text, ensure_path_within, load_local_html_document

        raw_html = """
        <html>
          <head><style>.x { color: red; }</style><script>alert(1)</script></head>
          <body>
            <nav>Home > Loans > Personal</nav>
            <h1>SBI Home Loan</h1>
            <p>Interest rate starts at 8.40% p.a. | Zero prepayment penalty.</p>
            <footer>Copyright © 2026</footer>
          </body>
        </html>
        """
        cleaned = clean_html_to_text(raw_html)
        self.assertIn("SBI Home Loan", cleaned)
        self.assertIn("8.40%", cleaned)
        self.assertNotIn("alert(1)", cleaned)
        self.assertNotIn("color: red", cleaned)
        self.assertNotIn("Copyright", cleaned)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            html_file = base / "sbi_home_loan.html"
            html_file.write_text(raw_html, encoding="utf-8")
            doc = load_local_html_document(html_file, base_dir=base, bank_spec=BANK_BY_CODE["sbi"], primary_category="home")
            self.assertIsNotNone(doc)
            self.assertEqual(doc.source_type, "html")
            self.assertEqual(doc.bank_code, "sbi")

            with self.assertRaises(ValueError):
                ensure_path_within(base / ".." / "etc" / "passwd", base)

    def test_ssrf_and_sql_identifier_guards(self) -> None:
        from backend.rag.mssql_loader import validate_sql_table_name
        from backend.rag.preprocessors import is_safe_remote_url, sanitize_url

        self.assertIsNone(sanitize_url("javascript:alert(1)"))
        self.assertIsNone(sanitize_url("data:text/html,hi"))
        self.assertEqual(sanitize_url("https://sbi.co.in/web/home-loans"), "https://sbi.co.in/web/home-loans")

        ok_local, _ = is_safe_remote_url("http://127.0.0.1/secret.pdf")
        self.assertFalse(ok_local)
        ok_meta, _ = is_safe_remote_url("http://169.254.169.254/latest/meta-data/")
        self.assertFalse(ok_meta)
        ok_unlisted, _ = is_safe_remote_url("https://evil.example.com/loan.pdf")
        self.assertFalse(ok_unlisted)

        self.assertEqual(validate_sql_table_name("dbo.LoanProducts"), "[dbo].[LoanProducts]")
        with self.assertRaises(ValueError):
            validate_sql_table_name("dbo.LoanProducts; DROP TABLE Users;--")

    def test_pinecone_metadata_filter_construction(self) -> None:
        from backend.rag.vectorstore import build_pinecone_filter

        self.assertIsNone(build_pinecone_filter())
        flt = build_pinecone_filter(bank_codes=["sbi", "hdfc"], categories=["home"], strict_db_sync_only=True)
        self.assertIn("$and", flt)
        clauses = flt["$and"]
        self.assertIn({"bank_code": {"$in": ["hdfc", "sbi"]}}, clauses)
        self.assertIn(
            {"$or": [{"primary_category": {"$in": ["home"]}}, {"category_tags": {"$in": ["home"]}}]},
            clauses,
        )
        self.assertIn({"strict_db_sync_eligible": {"$eq": True}}, clauses)

    def test_grounded_rag_query_and_insufficient_context_refusal(self) -> None:
        from backend.rag.models import QueryRequest, RetrievedChunk
        from backend.rag.pipeline import CredVaniRagPipeline

        class FakeVectorStore:
            def __init__(self, chunks: List[RetrievedChunk]) -> None:
                self._chunks = chunks

            def similarity_search(self, **kwargs) -> List[RetrievedChunk]:
                return list(self._chunks)

        class FakeMssql:
            is_configured = False

            def fetch_structured_loans(self, **kwargs):
                return []

        sample_chunk = RetrievedChunk(
            chunk_id="sbi:json:abc:0",
            score=0.84,
            content="Bank: State Bank of India\nProduct: Regular Home Loan\nInterest Rate: 8.40% p.a.",
            bank_code="sbi",
            bank_name="State Bank of India",
            loan_name="Regular Home Loan",
            primary_category="home",
            category_tags=["home"],
            source_type="json",
            source_url="https://homeloans.sbi/",
            missing_fields=["age_limits"],
            metadata={"data_completeness_status": "partial"},
        )

        called = {"llm": 0}

        def fake_llm(sys_p: str, usr_p: str) -> Tuple[str, str]:
            called["llm"] += 1
            self.assertIn("State Bank of India", usr_p)
            self.assertIn("https://homeloans.sbi/", usr_p)
            return "SBI Regular Home Loan starts at 8.40% p.a. [S1]. Age limits are not disclosed.", "gemini-helium"

        settings = RagSettings(data_dir=ROOT / "backend" / "data")
        pipeline = CredVaniRagPipeline(
            settings=settings,
            vector_store=FakeVectorStore([sample_chunk]),
            mssql_repo=FakeMssql(),
            llm_callable=fake_llm,
        )
        resp = pipeline.query(QueryRequest(query="What is SBI home loan interest rate?", bank_codes=["sbi"], categories=["home"]))
        self.assertEqual(called["llm"], 1)
        self.assertEqual(resp.grounding_status, "grounded")
        self.assertEqual(resp.banks_referenced, ["State Bank of India"])
        self.assertEqual(resp.sources[0].source_url, "https://homeloans.sbi/")
        self.assertTrue(any("age_limits" in n for n in resp.missing_information_notes))

        # Insufficient context must NOT invoke LLM (prevents hallucination)
        empty_pipeline = CredVaniRagPipeline(
            settings=settings,
            vector_store=FakeVectorStore([]),
            mssql_repo=FakeMssql(),
            llm_callable=fake_llm,
        )
        empty_resp = empty_pipeline.query(QueryRequest(query="What is Union Bank of India home loan rate?"))
        self.assertEqual(called["llm"], 1)
        self.assertEqual(empty_resp.grounding_status, "insufficient_context")
        self.assertEqual(empty_resp.confidence_score, 0.0)
        self.assertTrue(any("Union Bank of India" in n for n in empty_resp.missing_information_notes))

    def test_retry_delay_parsing_and_rate_limit_backoff(self) -> None:
        from unittest.mock import patch

        from backend.rag.vectorstore import parse_retry_delay_seconds, retry_with_backoff

        sample_err = (
            "429 RESOURCE_EXHAUSTED. Please retry in 59.248844818s. "
            "{'retryDelay': '59s'}"
        )
        self.assertAlmostEqual(parse_retry_delay_seconds(sample_err), 59.248844818, places=4)
        self.assertEqual(parse_retry_delay_seconds("{'retryDelay': '12s'}"), 12.0)
        self.assertIsNone(parse_retry_delay_seconds("transient network error"))

        attempts = {"n": 0}

        def flaky() -> str:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED Please retry in 10s.")
            return "ok"

        with patch("backend.rag.vectorstore.time.sleep") as mock_sleep:
            result = retry_with_backoff(flaky, max_retries=3, operation_name="test_embed")
        self.assertEqual(result, "ok")
        self.assertEqual(attempts["n"], 2)
        mock_sleep.assert_called_once_with(12.0)


@unittest.skipUnless(HAS_FASTAPI, "fastapi not installed in current Python environment")
class TestFastApiRagRouter(unittest.TestCase):
    def test_rag_health_and_dry_run_index_routes(self) -> None:
        from fastapi.testclient import TestClient

        from backend.api.main import create_app

        app = create_app()
        client = TestClient(app)

        health = client.get("/api/rag/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")

        dry_run = client.post("/api/rag/index", json={"dry_run": True, "bank_codes": ["sbi"]})
        self.assertEqual(dry_run.status_code, 200)
        body = dry_run.json()
        self.assertEqual(body["status"], "dry_run")
        self.assertGreater(body["documents_loaded"], 0)
        self.assertEqual(body["vectors_upserted"], 0)


if __name__ == "__main__":
    unittest.main()
