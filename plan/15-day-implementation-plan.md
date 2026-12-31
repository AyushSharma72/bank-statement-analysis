# Bank Statement Spend Analyzer — 15-Day Implementation Plan

## Current Project State
- **Workspace:** `d:\bank-statement-analysis`
- **Repository Status:** Freshly initialized Git repository containing only [README.md](../README.md).
- **Target Pace:** 5–6 hours/day across 15 days.
- **Core Pipeline:** `Upload → Unlock → Extract Rows → Reconcile Balances → Mask → Categorise → Summary & Q&A → Expire (15m inactivity or "Delete now")`

> [!IMPORTANT]
> **Day 5 Hard Checkpoint:** SBI parsing and balance reconciliation must pass by the end of Day 5. If behind schedule, drop HDFC support (Day 12) first. **Never** cut PII masking, balance reconciliation, or session isolation.

---

## Proposed Repository Structure

```text
bank-statement-analysis/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI routes (upload, session, summary, transactions, chat)
│   │   ├── core/           # Config, security, CSRF, encryption, rate limits
│   │   ├── parsers/        # Base parser interface + SBI & HDFC implementations
│   │   ├── services/       # Unlock, reconciliation, masking, categorisation, RAG/Q&A
│   │   ├── models/         # Pydantic schemas (Decimal amounts, masked/unmasked rows)
│   │   └── main.py
│   ├── tests/
│   │   ├── fixtures/       # Synthetic & anonymised sample PDFs (never real PII in git)
│   │   └── ...
│   ├── Dockerfile
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── pages/          # Upload, Summary, Transactions, Ask/Q&A
│   │   ├── components/     # Charts, table, "What the AI saw" drawer, Delete-now bar
│   │   └── api/            # Typed API client with CSRF & cookie handling
│   ├── Dockerfile
│   └── package.json
├── deploy/
│   ├── Caddyfile
│   └── docker-compose.prod.yml
├── .github/workflows/ci.yml
├── docker-compose.yml
└── README.md
```

---

## Phase 1: Foundation, Ingestion & Core Financial Engine (Days 1–5)

### Day 1 — Repo, FastAPI, React, Docker Compose, Error Handling, Logging & CI
- **Goal:** Working local skeleton running with one command (`docker compose up`), with global error handling and PII-safe structured logging in place.
- **Tasks:**
  - Initialize `backend/` (Python 3.12+, FastAPI, Pydantic, `pytest`, `ruff`) with `/health` endpoint.
  - Set up global error handling in FastAPI (custom exception classes, consistent JSON error envelope with `code`, `message`, and `request_id`, and safe `500` handler that hides stack traces/internal payloads in responses).
  - Set up structured logging (e.g., JSON logs with `request_id`, method, path, status, latency) with strict PII/user-data redaction: **never** log request/response bodies, PDF filenames/contents, passwords, cookies, session tokens, or transaction/user details.
  - Initialize `frontend/` (React + Vite + TypeScript) with basic routing/tabs (Upload, Summary, Transactions, Questions) and a global error boundary / API error toast handler.
  - Add `redis` service to `docker-compose.yml` with persistence disabled (`--save "" --appendonly no`).
  - Set up `.github/workflows/ci.yml` to run `pytest` and frontend build/lint on every push/PR.
  - Add `.gitignore` (explicitly ignoring `.env`, `*.pdf` outside synthetic test fixtures, and local caches).
- **Done when:** `docker compose up` starts backend, frontend, and Redis cleanly, unhandled errors return clean JSON without leaking internals, logs contain no user information, and CI passes on GitHub.

### Day 2 — Upload, PDF Unlock, Limits & Isolation
- **Goal:** Safely accept PDF uploads, enforce strict size/type/page limits, and unlock encrypted PDFs in memory/temp isolation.
- **Tasks:**
  - Build `POST /api/upload` accepting multipart PDF + optional password.
  - Validate magic bytes (`%PDF`), MIME type, max file size (e.g., 10 MB), and max page count.
  - Use `pikepdf` to inspect encryption and unlock password-protected PDFs; return clean `400/422` errors for wrong passwords or corrupted/non-text (scanned) PDFs.
  - Ensure uploaded PDF bytes are processed in an isolated per-request temp directory (or memory stream) and wiped immediately after extraction.
  - Wire up the Frontend Upload screen with drag-and-drop, password input, and error states.
- **Done when:** Bad files, oversized PDFs, scanned/empty PDFs, and wrong passwords are rejected with clear messages; unlocked text PDFs proceed.

### Days 3–4 — SBI Statement Parser
- **Goal:** Reliably extract all transaction rows and metadata from text-based SBI savings/current account PDFs.
- **Tasks:**
  - Define a clean `BankParser` protocol/interface returning normalized `StatementData` (account metadata, opening/closing balance, list of `Transaction` with `date`, `value_date`, `narration`, `ref_no`, `debit`, `credit`, `balance` as `Decimal`).
  - Implement `SBIParser` using `pdfplumber`:
    - Handle multi-line narrations (common in UPI/NEFT descriptions).
    - Handle page headers/footers, wrapped tables, and Indian number formatting (`1,23,456.78`).
    - Parse opening balance and statement period.
  - Write unit tests against multiple SBI statement layouts (savings, current, multi-page, zero-debit/credit edge cases).
- **Done when:** All rows from all sample SBI statements are extracted with exact `Decimal` amounts and clean narrations.

### Day 5 — Balance Reconciliation & Tests *(Checkpoint Day)*
- **Goal:** Mathematically verify every extracted statement row-by-row.
- **Tasks:**
  - Implement `reconcile_statement(transactions, opening_balance, closing_balance)` using Python `Decimal` only (no `float` anywhere).
  - Verify `prev_balance - debit + credit == row.balance` for every row, and final row balance equals statement closing balance.
  - Return structured reconciliation report: `status` (`matched` / `mismatch`), total debits, total credits, and exact failing row index/details on mismatch.
  - Add pytest suite covering valid statements, off-by-1-paisa errors, missing rows, and swapped debit/credit columns.
- **Done when:** Valid SBI samples reconcile 100%, and injected discrepancies pinpoint the exact failing row.

---

## Phase 2: Privacy, Sessions & Deterministic Analytics (Days 6–8)

### Day 6 — PII Masking & Bank-System Category Rules
- **Goal:** Strip personal identifiers before any LLM exposure and tag unambiguous bank-system rows in code, leaving merchant/UPI classification to Gemini (Day 9).
- **Tasks:**
  - Build `mask_text()` / `mask_transaction()` pipeline:
    - Mask account numbers, card digits, phone numbers, email addresses, IFSCs, UPI IDs/handles (`user@okicici` → `[UPI_ID]`), reference/UTR numbers, SBI branch tails (`AT <code > <CITY>` → `[BRANCH]`), and personal names (`Mr./Mrs./Ms./Shri/Smt <NAME>` and P2P names → `[PERSON]`).
    - Apply a **business-suffix guard** (`STORE`, `MART`, `PHARMACY`, `TRADERS`, `CAFE`, `ENTERPRISES`, etc.) so merchant names like `SHARMA STORE` stay intact for Gemini while personal names are masked.
  - Write adversarial "planted identifier" tests (phone, PAN, account no., email, titled full name, branch tail, UPI handle) asserting **zero** planted tokens survive in the masked output.
  - Implement minimal deterministic rules only for unambiguous bank-system rows (`ATM WDL` → `ATM/Cash`, `FIRDFTFRREF`/`OF [PERSON]` → `Transfers`, `SALARY` → `Salary/Income`, `INT.PD`/`SMS CHRG` → `Fees/Interest`), leaving merchant/UPI rows as `Uncategorised` for Gemini.
- **Done when:** Zero planted identifiers survive masking tests, business names with suffixes stay intact, and bank-system rows are tagged accurately.

### Day 7 — Redis Sessions, Encryption, Expiry & Delete Now
- **Goal:** Store parsed/masked session state in Redis with strict isolation, encryption at rest in Redis, and 15-minute sliding TTL.
- **Tasks:**
  - Implement session manager backed by Redis (`persistence off`):
    - Generate cryptographically random session ID stored in `HttpOnly`, `Secure`, `SameSite=Lax` cookie.
    - Add CSRF token validation on state-changing requests (`POST`, `DELETE`).
    - Encrypt session payload in Redis (e.g., `cryptography.fernet` / AES-GCM with server-side key).
    - Refresh 15-minute TTL (`EXPIRE`) on every authenticated activity.
  - Implement `DELETE /api/session` ("Delete now") to purge Redis key + clear cookie + drop any in-memory vector store for that session.
  - Write isolation tests proving Session A cannot read, query, or delete Session B's data.
- **Done when:** Sessions expire automatically after 15m inactivity, "Delete now" wipes data immediately, and cross-session access is blocked.

### Day 8 — Summary & Transaction Screens
- **Goal:** Build the deterministic analytics endpoints and React UI for exploring spending.
- **Tasks:**
  - Backend `GET /api/summary` and `GET /api/transactions`:
    - Month-by-month totals (income, spend, net savings) computed strictly in Python `Decimal`.
    - Category breakdown totals and percentages.
    - Filterable/searchable transaction list (by month, category, type, search query) + manual category override endpoint (`PATCH /api/transactions/{id}`).
  - Frontend Summary & Transactions screens:
    - Monthly summary cards, category breakdown chart/bars, reconciliation status badge, and interactive transaction table.
    - Session countdown timer + persistent "Delete now" button in header.
- **Done when:** UI totals match hand-calculated totals for sample statements to the paisa.

---

## Phase 3: AI Categorisation, Structured Q&A & In-Memory RAG (Days 9–11)

### Day 9 — Gemini Batched Categorisation & Corrections
- **Goal:** Use Gemini (via `langchain-core`, paid tier, LangSmith tracing **off**) to classify all remaining `Uncategorised` merchant/UPI descriptions in one batched call using **masked** text only.
- **Tasks:**
  - Deduplicate all `Uncategorised` masked descriptions in the statement and send them in a single batched structured-output call to Gemini with the defined category enum (`Food & Dining`, `Groceries`, `Utilities & Bills`, `Travel & Fuel`, `Shopping`, `Health & Medical`, `Entertainment`, `Transfers`, `Rent`, `ATM/Cash`, `Salary/Income`, `Fees/Interest`, `Uncategorised`).
  - Validate every LLM response strictly: unreadable descriptions, invalid/unknown categories, or malformed JSON safely fall back to `Uncategorised`.
  - Allow user category corrections in the UI (applying to all matching merchant rows in the session) and recalculate summaries immediately.
  - Log exact masked payload sent to Gemini for the Day 13 transparency panel.
- **Done when:** Deduplicated masked merchant/UPI rows are categorised in batch via Gemini, and bad/unreadable replies cleanly become `Uncategorised`.

### Day 10 — Structured Questions with LangChain
- **Goal:** Answer quantitative and analytical questions accurately by letting the LLM interpret intent while Python code computes all numbers.
- **Tasks:**
  - Design a LangChain structured-output intent/query router (e.g., `month`, `category`, `debit/credit`, `aggregation: sum|count|top_n|avg|list`, `merchant_filter`).
  - Execute the parsed query deterministically in Python (`Decimal`) against the session's transactions.
  - Format a natural-language answer grounded in the exact computed numbers **and** return the list of supporting transaction rows.
  - Build the Frontend Questions screen showing the answer + expandable supporting transactions table.
- **Done when:** Questions like *"How much did I spend on food in October?"* or *"What were my top 5 debits?"* return exact `Decimal` totals and the exact supporting rows.

### Day 11 — RAG with In-Memory Search (FastEmbed + `InMemoryVectorStore`)
- **Goal:** Support fuzzy merchant/narration search and semantic retrieval without an external vector database.
- **Tasks:**
  - Integrate `FastEmbed` (`BAAI/bge-small-en-v1.5`) via LangChain's `Embeddings` adapter (pre-warm/cache model in Docker image so cold starts are fast).
  - Build per-session `InMemoryVectorStore` from **masked** transaction narrations (rebuilt on demand from Redis session if needed, evicted on expiry/delete).
  - Add hybrid retrieval path for merchant/fuzzy questions (e.g., *"Did I pay anything to that coffee place?"*) with a similarity threshold.
  - Return a clear "no matching transactions found" response when nothing crosses the threshold (no hallucinated rows).
- **Done when:** Merchant search finds relevant masked transactions, and unrelated queries explicitly state nothing matched.

---

## Phase 4: Second Bank, Transparency, Hardening & Launch (Days 12–15)

### Day 12 — HDFC Bank Parser
- **Goal:** Add HDFC savings/current PDF support cleanly behind the existing `BankParser` interface.
- **Tasks:**
  - Implement `HDFCParser` using `pdfplumber` (handling HDFC date formats, Chq/Ref No., Value Dt, Withdrawal/Deposit columns, and multi-line narrations).
  - Add bank auto-detection (or selector fallback) in the upload pipeline.
  - Run the full reconciliation, masking, and summary test suites against HDFC samples without modifying downstream pipeline code.
- **Done when:** HDFC statements upload, reconcile, mask, categorise, and answer questions identically to SBI without pipeline changes.

### Day 13 — "What the AI Saw" Panel, Rate Limits & LLM Cap
- **Goal:** Give users full visibility into outbound LLM data and protect the backend from abuse/cost spikes.
- **Tasks:**
  - Store the exact masked prompt/payload strings sent to Gemini in the session's audit log.
  - Build the **"What the AI saw"** drawer/panel in the UI displaying the exact outbound text for categorisation and Q&A calls.
  - Add per-session and per-IP rate limiting (e.g., SlowAPI / Redis-backed counter) and a hard per-session LLM call/token cap.
  - Double-check `LANGCHAIN_TRACING_V2=false` and zero raw PII in application logs.
- **Done when:** Users can inspect the exact masked text sent to Gemini, and exceeding rate/LLM caps returns graceful `429` responses.

### Day 14 — Deploy to GCP Compute Engine
- **Goal:** Live production deployment over HTTPS with Secret Manager and Docker Compose.
- **Tasks:**
  - Provision GCP Compute Engine VM (e.g., `e2-small` or `e2-medium` to comfortably hold `bge-small` FastEmbed in RAM alongside Redis, FastAPI, and Caddy).
  - Store `GEMINI_API_KEY`, session encryption key, and CSRF secret in GCP Secret Manager (injected at runtime, not baked into images).
  - Configure `Caddyfile` for automatic HTTPS, security headers (`HSTS`, `X-Content-Type-Options`, `CSP`), and reverse proxy to frontend/backend.
  - Deploy with `docker compose -f docker-compose.prod.yml up -d` and verify with a synthetic sample statement.
- **Done when:** App is reachable over HTTPS on your domain/VM, processes a sample statement end-to-end, and expires/deletes sessions properly.

### Day 15 — Evaluation, Load Test, README & Demo Video
- **Goal:** Measure accuracy/performance, document trade-offs and privacy limits honestly, and publish the project.
- **Tasks:**
  - Run an evaluation set: 10–15 Q&A prompts + categorisation accuracy check + masking leak check across SBI & HDFC samples.
  - Run a lightweight load test (e.g., `locust` or `k6`) for concurrent uploads/queries to verify Redis memory, FastEmbed latency, and rate limits.
  - Update [README.md](../README.md) with architecture diagram, setup instructions, evaluation results, trade-offs, and honest privacy limits (including DPDP Act note).
  - Record a short walkthrough video (upload → reconcile → summary → Q&A → "What the AI saw" → "Delete now").
- **Done when:** Evaluation metrics, README, and demo video are published.

---

## Key Risks & Mitigations
1. **PDF Layout Variations (Days 3–4, 12):** Bank statements vary across account types and years. Collect 3–5 distinct sample layouts early and build fixture-based regression tests.
2. **FastEmbed RAM Usage on GCP VM (Day 11, 14):** `bge-small` + Python workers can use 400–700 MB RAM. Keep Gunicorn/Uvicorn worker count modest (1–2 workers) and pre-download the model during Docker build.
3. **LLM Arithmetic Hallucinations (Day 10):** Enforce the rule that the LLM **never** sums or counts transactions—it only outputs structured query parameters or explains numbers already computed by Python `Decimal`.
