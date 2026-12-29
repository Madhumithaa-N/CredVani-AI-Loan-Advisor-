# CredVaniAI RAG Pipeline — Setup & Operations Guide

Retrieval-Augmented Generation (RAG) service built with **Python + FastAPI + LangChain + Google Gemini Embeddings (`gemini-embedding-2`) + Pinecone + Google Gemini LLM (`gemini-helium`) + optional Microsoft SQL Server (`CredVaniAI_DB`)**.

All existing scrapers (`backend/iob_scraper/`, `backend/ippb_scraper/`, `backend/scripts/scrape_*.py`) and scraped snapshots (`backend/data/`) are consumed strictly read-only.

## 1. Integrated Bank Data Coverage (8 Banks)

| Bank Code | Bank Name | Snapshot File | Products |
| --- | --- | --- | ---: |
| `axis` | Axis Bank | `axis_loans.json` | 93 |
| `canarabank` | Canara Bank | `canarabank_loans.json` | 51 |
| `hdfc` | HDFC Bank | `hdfc_loans.json` | 83 |
| `icici` | ICICI Bank | `icici_loans.json` | 134 |
| `iob` | Indian Overseas Bank | `iob_bank.json` | 82 |
| `ippb` | India Post Payments Bank (IPPB) | `ippb_loans.json` | 21 (referral-only caveat preserved) |
| `sbi` | State Bank of India | `sbi_loans.json` | 85 |
| `unionbank` | Union Bank of India | `union_bank_of_india.json` | 0 (coverage/timeout warning indexed) |

Total: **549 unique loan products**, plus 8 bank coverage summaries and 3 Markdown audit reports (`hdfc_loans_report.md`, `iob_bank_report.md`, `ippb_loans_report.md`). Optional local PDF and HTML directories (`RAG_PDF_DIR`, `RAG_HTML_DIR`) are also supported.

## 2. Install Python Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
```

## 3. Configure Environment Variables

Copy `.env.example` to `.env` (never commit `.env` or hardcode keys):

```env
GEMINI_API_KEY=your_gemini_api_key
GEMINI_EMBEDDING_MODEL=gemini-embedding-2
GEMINI_EMBEDDING_DIMENSION=768
GEMINI_LLM_MODEL=gemini-helium
GEMINI_FALLBACK_LLM_MODEL=gemini-3.5-flash-lite

PINECONE_API_KEY=your_pinecone_api_key
PINECONE_INDEX_NAME=credvani-loans
PINECONE_NAMESPACE=bank-loans-v1
PINECONE_CLOUD=aws
PINECONE_REGION=us-east-1

# Optional: Microsoft SQL Server (CredVaniAI_DB)
MSSQL_SERVER=your_sql_server_host
MSSQL_DATABASE=CredVaniAI_DB
MSSQL_USERNAME=your_readonly_user
MSSQL_PASSWORD=your_password
MSSQL_DRIVER=ODBC Driver 18 for SQL Server

# Protect mutating RAG endpoints (/api/rag/index, DELETE /api/rag/vectors)
RAG_ADMIN_API_KEY=generate_a_long_random_secret
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
```

Notes:
- The Pinecone serverless index (`cosine`, dimension matching `GEMINI_EMBEDDING_DIMENSION`, default `768`) is auto-created on first indexing if absent.
- Remote PDF fetching (`RAG_ALLOW_REMOTE_PDF_FETCH=false` by default) is strictly allowlisted to official bank domains and blocks private/loopback IP ranges.
- MSSQL queries are strictly read-only and parameterized against `dbo.LoanProducts` and `dbo.LoanCategories`.

## 4. Dry-Run & Index Into Pinecone

Verify ingestion and chunk counts locally without calling Gemini or Pinecone:

```bash
python backend/scripts/index_rag.py --dry-run
```

Run full indexing into Pinecone (idempotent upsert by deterministic chunk IDs):

```bash
python backend/scripts/index_rag.py
```

Index specific banks or include MSSQL records:

```bash
python backend/scripts/index_rag.py --banks sbi hdfc axis --include-mssql
```

## 5. Run the FastAPI Server

Standalone mode:

```bash
uvicorn backend.api.main:app --host 0.0.0.0 --port 8000
```

Or mount into an existing FastAPI application without replacing existing routes:

```python
from backend.api.rag_router import router as rag_router
app.include_router(rag_router)
```

To connect the Node.js preview/frontend proxy to this FastAPI server, set `FASTAPI_BACKEND_URL=http://localhost:8000`.

## 6. API Endpoints

- `GET /api/rag/health` — Readiness summary (never exposes secret values).
- `GET /api/rag/stats` — 8-bank corpus counts, Pinecone stats, and MSSQL readiness.
- `POST /api/rag/index` — Ingest, clean, chunk, embed, and upsert (supports `"dry_run": true`; requires `X-API-Key` when `RAG_ADMIN_API_KEY` is set or in production).
- `POST /api/rag/retrieve` — Semantic search with `bank_codes`, `categories`, `source_types`, `strict_db_sync_only`, `top_k`, and `min_score`.
- `POST /api/rag/query` — Grounded Gemini RAG answer returning `answer`, `grounding_status` (`grounded | partial | insufficient_context`), `confidence_score`, cited `sources` (bank name + official URL), `banks_referenced`, and `missing_information_notes`. Supports all 14 CredVaniAI languages via `"language"`.
- `DELETE /api/rag/vectors` — Admin-protected selective bank or namespace delete.

Example query:

```bash
curl -X POST http://localhost:8000/api/rag/query \
  -H "Content-Type: application/json" \
  -d '{
    "query": "Compare home loan interest rates and required documents between SBI and HDFC Bank.",
    "bank_codes": ["sbi", "hdfc"],
    "categories": ["home"],
    "language": "en",
    "top_k": 6
  }'
```

## 7. Run Tests

```bash
pytest backend/tests -v
# Or with Python stdlib unittest:
python3 -m unittest discover -s backend/tests -v
```
