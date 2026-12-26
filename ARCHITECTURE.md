# System Architecture — AI Investigation Chat & CoWork System

> **Target Context:** Tamil Nadu Police 2026 Hackathon — 100% Offline Local Windows Desktop Application  
> **Hardware Baseline (Detected):** Intel Core Ultra 7 258V (8 cores), 31.6 GB RAM, Intel Arc 140V iGPU (16 GB shared), 708.9 GB free SSD.  
> **Minimum Target Spec (`FR-15.12`):** Windows 10/11 64-bit, 4-core CPU, 16 GB RAM (Q4_K_M 7B/8B model), 25 GB free disk (Recommended: 32 GB RAM + Arc/RTX GPU for faster chat latency).

---

## 1. High-Level Architecture Overview

```mermaid
flowchart TB
    subgraph DESKTOP["Local Windows Computer (100% Offline — No External Calls)"]
        subgraph SHELL["Electron Desktop Shell (Bundled Chromium)"]
            UI["React + Vite + TypeScript + Tailwind UI\n(Plain Tamil & English Labels, Lock Screen, Split-Pane Chat)"]
            PDF_ENG["Chromium printToPDF\n(Complex Tamil Script Shaping)"]
            DIALOG["Native OS Folder Picker\n(Manual Read-Only Evidence Selection)"]
        end

        subgraph API["FastAPI Backend (Python 3.11) — 127.0.0.1:8765 ONLY"]
            AUTH["Auth & RBAC Middleware\n(bcrypt, Session Lock, IO vs ADMIN)"]
            INGEST["Intake & Evidence Integrity\n(Read-Only Scanner, SHA-256 Raw Bytes, Job Checkpoints)"]
            PARSERS["Deterministic Parsers\n(Polars/openpyxl/PyMuPDF/pdfplumber)\nCDR · IPDR · CAF · Bank Statements"]
            OCR["Optional Local OCR\n(Tesseract eng+tam / RapidOCR)"]
            ANALYTICS["SQL/Python Analytics & Correlation\n(Profiler, Freq, Patterns, Cross-Case, Gaps)"]
            AI_ORCH["Bilingual AI Orchestrator\n(Intent Gate, Tool Calling, Memory, Verifier, Legal Gate)"]
            DOCGEN["Template Document Generator\n(DOCX · PDF · TXT, Versioned + Hashed)"]
            AUDIT["Append-Only Audit Service\n(Zero-PII App Logging)"]
        end

        subgraph DATA["Local Storage & Databases"]
            PG[("Local PostgreSQL 16/17\n127.0.0.1:5432 Only\n(+ Append-Only Trigger + Encrypted PII)")]
            EVID["IO Evidence Folder\n(STRICT READ-ONLY)\nNever modified/renamed/deleted"]
            OUT["System Output Folder\n<AppData>/outputs/<case_id>/\n(Excluded from ALL scans)"]
            MODELS["Model Store\n(GGUF + SHA-256 Manifest)"]
        end

        subgraph LLM["Local Inference Runtime — 127.0.0.1:11434 ONLY"]
            OLLAMA["Ollama (Local Server)\nQwen2.5-7B-Instruct / Qwen3-8B (Apache 2.0)\nOptional: bge-m3 (MIT) Embeddings"]
        end
    end

    UI <-->|"Loopback HTTP/JSON\n127.0.0.1"| AUTH
    SHELL -->|"Native IPC"| DIALOG
    DOCGEN -->|"HTML + Noto Sans Tamil"| PDF_ENG
    AUTH --> INGEST & PARSERS & OCR & ANALYTICS & AI_ORCH & DOCGEN
    INGEST -->|"open('rb') only"| EVID
    PARSERS -->|"COPY bulk insert"| PG
    OCR --> PG
    ANALYTICS -->|"Deterministic SQL"| PG
    AI_ORCH <-->|"127.0.0.1:11434"| OLLAMA
    AI_ORCH -->|"Tool Calls"| ANALYTICS
    AI_ORCH -->|"Doc Requests"| DOCGEN
    DOCGEN --> OUT
    AUDIT -->|"INSERT only"| PG
    OLLAMA --- MODELS
```

---

## 2. Recommended Technology Stack & Justification

| Layer | Choice | Why This Choice (Pragmatic + Hackathon-Ready) |
| --- | --- | --- |
| **Desktop Shell** | **Electron** + bundled **React + Vite + TypeScript + Tailwind CSS** | Node.js v24 & npm 11 are already installed (Rust/Cargo is **not** installed, so Tauri would add setup overhead). Electron gives us (1) true standalone desktop window, (2) native OS folder picker (`FR-2.2`), (3) spawning/stopping the FastAPI sidecar cleanly, and (4) **bundled Chromium `printToPDF` for flawless Tamil ligature/vowel-sign rendering** (critical where ReportLab fails!). |
| **UI Localization** | Bundled `Noto Sans Tamil` + `Inter` fonts + `i18next` (`en` / `ta` / dual-label mode) | 100% offline fonts (`FR-14.3`); clear Tamil & English labels on all main actions for non-technical officers (`NFR-USA`). |
| **Backend API** | **FastAPI** (Python **3.11.9**) + `uvicorn` bound strictly to `127.0.0.1` | Best ecosystem for 100k-row data parsing (`polars`), Excel/PDF extraction, `python-docx`, `bcrypt`, `cryptography`, and local LLM tool orchestration. Pin venv to Python 3.11.9 (not 3.14) for rock-solid binary wheels. |
| **Database** | **Local PostgreSQL 16/17** (`127.0.0.1:5432`) via `psycopg` v3 (binary) + `SQLAlchemy 2.0` + `Alembic` | Satisfies `FR-14.1` directly. `psycopg` v3 `COPY` streams 100k rows in seconds. Supports triggers for DB-enforced append-only `audit_logs` (`FR-13.2`), `pg_trgm` for fuzzy Tamil/English name matching, and JSONB for bank/CDR extra columns. *(Final installer bundles portable Postgres binaries so no separate server setup is needed by police officers.)* |
| **Data Parsing** | `polars` (CSV fast path), `openpyxl` / `xlrd` (XLSX/XLS), `pymupdf` (`fitz`) + `pdfplumber` (native PDF text/tables) | Polars + `COPY` parses 100,000-row CDR files in ~5–15 s (`NFR-PERF`), handles dirty encodings (UTF-8/Latin-1/CP1252), and scans preamble metadata lines cleanly (`FR-5.1`). |
| **Document Generation** | `python-docx` (DOCX), HTML/Jinja2 → Electron Chromium `printToPDF` (PDF), UTF-8 `.txt` (email drafts) | **Critical Tamil Rendering Decision:** ReportLab does *not* shape complex Indic scripts (Tamil matras like `கி`, `கு`, `கொ`, `ௌ` render out of order without HarfBuzz). Rendering Jinja2 HTML with bundled `Noto Sans Tamil` via Electron's Chromium (or WeasyPrint/HarfBuzz fallback) ensures crisp, court-ready Tamil + English PDFs. |
| **Optional OCR (`FR-6`)** | `pytesseract` (Tesseract 5 with local `eng.traineddata` + `tam.traineddata`) | 100% offline, page-by-page word confidence scores (`tsv` output), lightweight on CPU, runs only when IO explicitly triggers it. |
| **Local AI Runtime** | **Ollama** (`127.0.0.1:11434`) | Simplest zero-config Windows local runtime; supports Intel Arc / Vulkan & CPU fallback smoothly; clean REST API for chat, JSON tool calling, and embeddings; SHA-256 verifiable model blobs (`FR-15.9`). |
| **Security & Encryption** | `bcrypt` (cost 12), `PyJWT` (in-memory CSPRNG secret / DPAPI), `cryptography` AES-256-GCM + Windows DPAPI (`pywin32`) | Passwords hashed with bcrypt (`FR-1.4`). Sensitive PII columns (`id_number`, `bank_account_no`) encrypted at rest with AES-256-GCM alongside HMAC-SHA256 blind indexes for exact SQL joins & `FR-2.4` cross-case matching. |

---

## 3. Local AI Layer & Grounded Anti-Hallucination Design

### 3.1 Model Selection (`FR-15.1`–`FR-15.3`, `FR-15.12`)
| Tier | Model | License | Size (Q4_K_M) | Role & Notes |
| --- | --- | --- | --- | --- |
| **Primary (Recommended)** | `qwen2.5:7b-instruct` *(or `qwen3:8b` in non-thinking mode)* | Apache 2.0 | ~4.7–5.2 GB | Best balance of **Tamil + English + Tanglish** understanding, reliable JSON tool-calling, strong instruction adherence, and fast response (seconds) on Ultra 7 258V + 31.6 GB RAM. |
| **High-Accuracy Option** | `qwen2.5:14b-instruct` | Apache 2.0 | ~9.0 GB | Stronger Tamil prose for legal/document drafting; fits easily in 31.6 GB RAM (benchmark latency vs 7B in Phase 5). |
| **Alternative to Benchmark** | `gemma3:12b-it` (or `gemma3:4b-it`) | Gemma Terms (open weights) | ~3.3–8.1 GB | Very fluent Indic/Tamil generation; compare against Qwen in `eval/run_eval.py` (`FR-15.11`). Check licence acceptability for deployment. |
| **Local Embeddings (Optional RAG)** | `bge-m3` | MIT | ~1.2 GB | Multilingual embeddings covering Tamil + English for unstructured PDF/OCR/narration chunks (stored in Postgres `FLOAT4[]` + cosine scoring in NumPy — avoids Windows `pgvector` C++ compilation hassle). |

> **All models are benchmarked offline** via `eval/run_eval.py` (`FR-15.11`) before acceptance, and every release's name, version, licence, and SHA-256 hash are recorded in `model_releases` + `docs/MODEL_CARD.md` (`FR-15.2`, `FR-15.9`, `FR-15.10`).

### 3.2 Deterministic Tool-Calling + Verification Pipeline (Near-Zero Fabrication)

The LLM **never** computes counts, totals, rankings, durations, or cross-case matches in its head, and **never** queries raw files directly. Instead, every chat turn passes through a 6-stage backend-enforced pipeline (`FR-15.5`):

```mermaid
sequenceDiagram
    participant IO as Investigating Officer
    participant GATE as Intent & Legal Gate
    participant MEM as Case Memory (Isolated)
    participant TOOLS as Deterministic SQL/Python Tools
    participant LLM as Local Ollama Model
    participant VER as Grounding & Policy Verifier
    participant AUD as Append-Only Audit Log

    IO->>GATE: Question (TA / EN / Tanglish)
    GATE->>GATE: Detect language (ta/en/mixed)<br/>Check explicit legal request (FR-10.1)<br/>Check doc-gen request (FR-12.1)
    GATE->>MEM: Load active case summary + recent turns ONLY (FR-11.3)
    GATE->>LLM: Route to tool call(s) (JSON schema)
    LLM-->>TOOLS: Structured tool call + args
    TOOLS->>TOOLS: Query active case + FR-2.4 linked entities<br/>Return exact values + citations[]
    alt No matching records found
        TOOLS-->>VER: Empty result set
        VER-->>IO: Explicit bilingual refusal (FR-7.4) — no LLM guessing
    else Records returned
        TOOLS-->>LLM: Grounded evidence bundle + strict rules prompt
        LLM-->>VER: Draft answer with [CIT:n] tags
        VER->>VER: 1. Validate all [CIT:n] exist in tool bundle<br/>2. Check digits/numbers/phones match evidence<br/>3. Strip unsolicited legal sections (FR-10.1)<br/>4. Attach advisory/indicator banners (FR-8.6, FR-10.2)<br/>5. Append OCR confidence tags (FR-6.5)
        VER-->>IO: Verified answer + clickable citation chips
    end
    VER->>AUD: Log query event, model_version, case_id, source refs (no PII in file logs)
```

**Deterministic Tool Registry (`backend/app/ai/tools.py`):**
- `get_case_overview(case_id)`
- `get_entity_profile(case_id, identifier)` *(FR-8.1)*
- `query_cdr_stats(case_id, filters, mode)` *(FR-8.2: top contacts, busiest days, time window, first/last call, unique vs repeat)*
- `query_ipdr(case_id, filters)` *(FR-5.2, FR-8.3)*
- `query_caf(case_id, filters)` *(FR-5.3)*
- `query_bank_txns(case_id, filters)` *(FR-5.4)*
- `correlate_calls_and_bank(case_id, window_minutes)` *(FR-8.3)*
- `detect_patterns(case_id, config)` *(FR-8.4, FR-8.5: call forwarding, night activity, spikes, rapid credit-debit, round amounts)*
- `find_cross_case_links(case_id)` *(FR-2.4 — strictly scoped to `owner_user_id`)*
- `suggest_next_steps(case_id)` *(FR-9.1–FR-9.2)*
- `generate_case_summary(case_id)` *(FR-9.3)*
- `lookup_legal_provisions(case_id, topic)` *(FR-10.1 — **callable ONLY when `intent_gate.allow_legal_guidance == True`**)*
- `search_text_chunks(case_id, query)` *(unstructured PDF/OCR chunks with OCR confidence metadata)*
- `initiate_document_draft(case_id, doc_type, template_hint, params)` *(FR-12.1)*

**Why This Works for `FR-15.4` & `FR-15.5`:**
Even if the model attempts to hallucinate a phone number, cite an unrequested BNS section, or claim a suspect is "guilty," the **backend verifier** (`verifier.py`) enforces the spec deterministically regardless of UI state or prompt phrasing.

---

## 4. Local PostgreSQL Schema Overview

> All tables live in schema `public` inside local database `tnp_cybercrime_db`.  
> **PII Encryption:** Columns marked `🔒` store AES-256-GCM ciphertext; matching `*_bidx` columns store HMAC-SHA256 blind indexes for exact joins & `FR-2.4` cross-case matching without exposing plaintext.

### 4.1 Core Tables & Relationships

```mermaid
erDiagram
    users ||--o{ cases : "owns (IO)"
    users ||--o{ audit_logs : "performs"
    users ||--o{ doc_templates : "uploads"
    cases ||--o{ case_files : "contains"
    cases ||--o{ ingestion_jobs : "runs"
    case_files ||--o{ parsed_cdr : "rows"
    case_files ||--o{ parsed_ipdr : "rows"
    case_files ||--o{ parsed_caf : "rows"
    case_files ||--o{ parsed_bank_txns : "rows"
    case_files ||--o{ ocr_pages : "pages"
    case_files ||--o{ parse_rejections : "rejected"
    cases ||--o{ chat_messages : "history (isolated)"
    cases ||--o{ case_summaries : "compressed memory"
    cases ||--o{ generated_docs : "versioned outputs"
    doc_templates ||--o{ generated_docs : "rendered from"
    model_releases ||--o{ audit_logs : "version tracked"
```

### 4.2 Table Definitions (Key Columns & Indexes)

1. **`users`**
   - `id` (UUID PK), `username` (UNIQUE), `full_name`, `badge_no`, `role` (`'IO' | 'ADMIN'`), `password_hash` (bcrypt), `is_active` (BOOL), `inactivity_timeout_min` (INT, default 30), `last_login_at`, `created_at`.
2. **`app_settings`**
   - `key` (TEXT PK), `value_json` (JSONB), `updated_by` (UUID FK), `updated_at`. *(Stores configurable defaults: `inactivity_timeout_min`, `ocr_min_confidence`, `call_bank_window_min`, `night_start_hour`, `night_end_hour`.)*
3. **`model_releases`** *(FR-15.2, FR-15.9)*
   - `id` (UUID PK), `name`, `version`, `base_model`, `quantization`, `license`, `ollama_tag`, `sha256_hash`, `is_active` (BOOL), `installed_by` (UUID FK), `installed_at`, `notes`.
4. **`cases`** *(FR-2.1–FR-2.3)*
   - `id` (UUID PK), `owner_user_id` (UUID FK → `users`), `crime_number`, `incident_date` (DATE), `station`, `district`, `description`, `evidence_folder_path` (TEXT, UNIQUE per active case — manual selection only), `output_folder_path` (TEXT, system-managed `<AppData>/outputs/<id>`), `status` (`'OPEN' | 'UNDER_ANALYSIS' | 'CLOSED'`), `last_activity_at`, `created_at`.
   - Index: `(owner_user_id, last_activity_at DESC)`.
5. **`case_files`** *(FR-3.1–FR-3.5, FR-4.1–FR-4.2)*
   - `id` (UUID PK), `case_id` (UUID FK → `cases`), `relative_path`, `file_name`, `file_ext`, `file_size_bytes` (BIGINT), `detected_file_kind` (`'CSV'|'XLSX'|'XLS'|'NATIVE_PDF'|'SCANNED_PDF'|'IMAGE'|'TEXT'|'UNSUPPORTED'`), `detected_record_type` (`'CDR'|'IPDR'|'CAF'|'BANK'|'OTHER'`), `confirmed_record_type` (NULL or IO override), `sha256_hash` (CHAR(64) NOT NULL — raw bytes before processing), `hashed_at`, `status` (`'READY'|'NEEDS_OCR'|'UNSUPPORTED'|'PARSING'|'PARSED'|'FAILED'|'HASH_MISMATCH'`), `skip_reason`, `rows_read`, `rows_parsed`, `rows_rejected`, `warnings_json` (JSONB), `last_scanned_at`.
   - Unique index: `(case_id, relative_path)`.
6. **`ingestion_jobs` & `ingestion_job_items`** *(NFR-REL resumable batches)*
   - `ingestion_jobs`: `id`, `case_id`, `job_type` (`'PARSE'|'OCR'`), `status` (`'PENDING'|'RUNNING'|'PAUSED'|'COMPLETED'|'PARTIAL_FAILED'`), `created_by`, `started_at`, `updated_at`, `completed_at`.
   - `ingestion_job_items`: `id`, `job_id`, `case_file_id`, `status`, `checkpoint_row_or_page` (INT), `error_message`, `attempts`, `updated_at`.
7. **`parse_rejections`** *(FR-5.6)*
   - `id` (BIGSERIAL PK), `case_id`, `case_file_id`, `source_row_or_page`, `reason_code`, `reason_text`, `raw_preview` (encrypted or redacted in UI as needed), `created_at`.
8. **`parsed_cdr`** *(FR-5.1, FR-5.5)*
   - `id` (BIGSERIAL PK), `case_id`, `case_file_id`, `source_row` (INT NOT NULL), `calling_number`, `called_number`, `call_datetime` (TIMESTAMPTZ), `duration_sec` (INT), `call_type` (e.g., `IN`, `OUT`, `SMS`, `CF`), `is_call_forwarded` (BOOL), `imei`, `imsi`, `cell_id`, `tower_location`, `extra_json` (JSONB).
   - Indexes: `(case_id, calling_number)`, `(case_id, called_number)`, `(case_id, call_datetime)`, `(calling_number)`, `(called_number)`, `(imei)` *(supports fast 100k-row stats & FR-2.4 cross-case joins)*.
9. **`parsed_ipdr`** *(FR-5.2, FR-5.5)*
   - `id` (BIGSERIAL PK), `case_id`, `case_file_id`, `source_row` (INT NOT NULL), `subscriber_number`, `src_ip` (INET), `src_port` (INT), `dst_ip` (INET), `dst_port` (INT), `session_start` (TIMESTAMPTZ), `session_end` (TIMESTAMPTZ), `data_volume_bytes` (BIGINT), `public_ip` (INET), `nat_port` (INT), `extra_json` (JSONB).
   - Indexes: `(case_id, src_ip)`, `(case_id, public_ip)`, `(case_id, subscriber_number)`, `(src_ip)`, `(public_ip)`.
10. **`parsed_caf`** *(FR-5.3, FR-5.5)*
    - `id` (BIGSERIAL PK), `case_id`, `case_file_id`, `source_row_or_page` (INT NOT NULL), `phone_number`, `subscriber_name`, `subscriber_name_norm` (lowercase + trigram index for FR-2.4), `father_spouse_name`, `dob` (DATE), `address` 🔒, `id_type`, `id_number_enc` 🔒, `id_number_bidx`, `sim_iccid`, `imei_at_activation`, `activation_date` (DATE), `operator`, `circle`, `extra_json` (JSONB).
    - Indexes: `(case_id, phone_number)`, `(phone_number)`, `(imei_at_activation)`, `GIN(subscriber_name_norm gin_trgm_ops)`.
11. **`parsed_bank_txns`** *(FR-5.4, FR-5.5)*
    - `id` (BIGSERIAL PK), `case_id`, `case_file_id`, `source_row_or_page` (INT NOT NULL), `account_no_enc` 🔒, `account_no_bidx`, `account_no_masked` (e.g. `XXXX4821`), `bank_name`, `txn_datetime` (TIMESTAMPTZ), `txn_date` (DATE), `narration`, `debit` (NUMERIC(15,2)), `credit` (NUMERIC(15,2)), `balance` (NUMERIC(15,2)), `mode` (`UPI|NEFT|RTGS|IMPS|ATM|CASH|OTHER`), `counterparty`, `upi_ref_no`, `extra_json` (JSONB).
    - Indexes: `(case_id, txn_datetime)`, `(case_id, account_no_bidx)`, `(account_no_bidx)`, `(upi_ref_no)`.
12. **`ocr_pages` & `text_chunks`** *(FR-6 Optional + Unstructured PDF/text RAG)*
    - `ocr_pages`: `id`, `case_id`, `case_file_id`, `page_number`, `extracted_text`, `label` (`'processed extract (OCR)'`), `confidence_score` (REAL), `needs_review` (BOOL), `reviewed_by` (UUID), `reviewed_at`.
    - `text_chunks`: `id`, `case_id`, `case_file_id`, `source_page`, `source_kind` (`'NATIVE_PDF'|'TEXT'|'OCR'`), `ocr_confidence` (REAL NULL), `chunk_text`, `embedding` (`REAL[]` NULL for optional `bge-m3`).
13. **`chat_messages`** *(FR-7, FR-11.1, FR-11.3)*
    - `id` (UUID PK), `case_id` (UUID FK NOT NULL), `role` (`'user'|'assistant'`), `content`, `language` (`'ta'|'en'|'mixed'`), `citations_json` (JSONB), `flags_json` (JSONB — e.g. `refusal`, `advisory_legal`, `indicator_only`, `ocr_used`), `model_version`, `created_by` (UUID), `created_at`.
    - Index: `(case_id, created_at ASC)`.
14. **`case_summaries`** *(FR-11.2, FR-9.3)*
    - `id` (UUID PK), `case_id` (UUID FK NOT NULL), `summary_type` (`'MEMORY_ROLLUP'|'EVIDENCE_SUMMARY'`), `covers_up_to_msg_id` (UUID NULL), `summary_text`, `citations_json` (JSONB), `model_version`, `created_at`.
15. **`doc_templates`** *(FR-12.2)*
    - `id` (UUID PK), `name`, `doc_kind` (`'REPORT'|'LETTER'|'EMAIL_DRAFT'`), `format` (`'DOCX'|'HTML'|'TXT'`), `storage_path` (inside `<AppData>/templates/`), `placeholders_json` (JSONB), `language` (`'ta'|'en'|'mixed'`), `uploaded_by` (UUID FK), `created_at`.
16. **`generated_docs`** *(FR-4.3, FR-4.4, FR-12.4, FR-12.6)*
    - `id` (UUID PK), `case_id` (UUID FK), `template_id` (UUID FK NULL), `doc_kind` (`'REPORT'|'LETTER'|'EMAIL_DRAFT'`), `title`, `version_num` (INT), `parent_doc_id` (UUID NULL — links regenerated versions), `file_format` (`'PDF'|'DOCX'|'TXT'`), `output_path` (strictly under `<AppData>/outputs/<case_id>/`), `sha256_hash` (CHAR(64)), `source_file_hashes_json` (JSONB — populated for `REPORT` only, `NULL`/unused in `LETTER`/`EMAIL_DRAFT` rendering per `FR-4.3`), `model_version`, `generated_by` (UUID FK), `created_at`.
17. **`audit_logs`** *(FR-13.1–FR-13.3, FR-15.9 — **APPEND-ONLY**)*
    - `id` (BIGSERIAL PK), `event_type`, `user_id` (UUID NULL), `username`, `role`, `computer_name`, `case_id` (UUID NULL), `source_file_ref` (TEXT NULL), `model_version` (TEXT NULL), `details_json` (JSONB — metadata only, no raw case content leakage to external logs), `created_at` (TIMESTAMPTZ DEFAULT now()).
    - **DB Trigger:**
      ```sql
      CREATE OR REPLACE FUNCTION prevent_audit_mutation()
      RETURNS trigger AS $$
      BEGIN
        RAISE EXCEPTION 'audit_logs is append-only (FR-13.2)';
      END;
      $$ LANGUAGE plpgsql;

      CREATE TRIGGER trg_audit_no_update_delete
      BEFORE UPDATE OR DELETE ON audit_logs
      FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
      ```
    - Plus DB role grants revoke `UPDATE`, `DELETE`, `TRUNCATE` on `audit_logs` from the application DB role!

---

## 5. Repository Folder Structure

```text
Cybercrime AI Investigation - Chat & CoWork System/
├── Agentic AI for Cybercrime Investigation.pdf   # Source requirement spec
├── REQUIREMENTS_MATRIX.md                        # Complete FR-1.1..15.12 + NFR matrix
├── ARCHITECTURE.md                               # This document
├── README.md                                     # Setup & offline run guide
├── docs/
│   ├── MODEL_CARD.md                             # FR-15.2, FR-15.10 model documentation
│   └── EVALUATION_REPORT.md                      # FR-15.11 benchmark report (generated)
├── backend/
│   ├── pyproject.toml                            # Pinned Python 3.11 dependencies
│   ├── alembic/                                  # DB migrations
│   ├── app/
│   │   ├── main.py                               # FastAPI entry (127.0.0.1 only)
│   │   ├── core/
│   │   │   ├── config.py                         # Paths, timeouts, loopback enforcement
│   │   │   ├── crypto.py                         # AES-256-GCM + DPAPI key + blind index
│   │   │   └── logging_config.py                 # Zero-PII structured logging (NFR-SEC)
│   │   ├── auth/
│   │   │   ├── security.py                       # bcrypt + session/JWT + inactivity lock
│   │   │   └── rbac.py                           # Strict IO vs ADMIN dependencies
│   │   ├── db/
│   │   │   ├── session.py                        # SQLAlchemy 2.0 + psycopg v3 pool
│   │   │   ├── models.py                         # ORM models
│   │   │   └── init_triggers.sql                 # Append-only audit trigger + pg_trgm
│   │   ├── services/
│   │   │   ├── integrity.py                      # Raw-byte SHA-256 + read-only guard
│   │   │   ├── folder_scanner.py                 # Type detection + output-folder exclusion
│   │   │   ├── type_detector.py                  # Header/content CDR/IPDR/CAF/Bank sniffer
│   │   │   ├── job_runner.py                     # Resumable batch job queue (NFR-REL)
│   │   │   ├── ocr_service.py                    # Optional local Tesseract eng+tam (FR-6)
│   │   │   ├── cross_case.py                     # FR-2.4 common entity linker
│   │   │   ├── doc_generator.py                  # DOCX/HTML/PDF/TXT + FR-4.3 rules + versioning
│   │   │   ├── anonymizer.py                     # FR-15.6 Admin PII redaction exporter
│   │   │   ├── model_registry.py                 # FR-15.9 release SHA-256 verification
│   │   │   └── audit.py                          # Append-only audit recorder
│   │   ├── parsers/
│   │   │   ├── base.py                           # ImportSummary + Rejection tracking
│   │   │   ├── cdr_parser.py                     # Polars/openpyxl + metadata-line skipping
│   │   │   ├── ipdr_parser.py                    # IPDR normalizer
│   │   │   ├── caf_parser.py                     # CSV/XLSX/text-PDF CAF extractor
│   │   │   └── bank_parser.py                    # Multi-bank CSV/XLSX/PDF adapters
│   │   ├── analytics/
│   │   │   ├── profiler.py                       # FR-8.1 suspect/number 360 profile
│   │   │   ├── frequency.py                      # FR-8.2 stats, rankings, time windows
│   │   │   ├── correlator.py                     # FR-8.3 call↔bank, IPDR IP links
│   │   │   ├── patterns.py                       # FR-8.4–8.5 forwarding, night, spikes, rapid c→d
│   │   │   └── guidance.py                       # FR-9.1–9.3 "what next?" + summary
│   │   ├── ai/
│   │   │   ├── llm_client.py                     # Local Ollama client (127.0.0.1 guard)
│   │   │   ├── language.py                       # ta / en / mixed detector
│   │   │   ├── intent.py                         # Legal gate (FR-10.1), doc-gen, next-steps
│   │   │   ├── prompts.py                        # Bilingual grounded system prompts
│   │   │   ├── tools.py                          # Deterministic SQL/Python tool registry
│   │   │   ├── memory.py                         # Case-isolated memory + rollup summaries
│   │   │   ├── legal_kb.py                       # Offline BNS/IPC/IT/PMLA/TRAI/BSA-BNSS KB
│   │   │   ├── citations.py                      # Citation + OCR confidence formatter
│   │   │   ├── verifier.py                       # Anti-fabrication, indicator & legal guardrails
│   │   │   └── orchestrator.py                   # End-to-end chat pipeline
│   │   └── routers/                              # auth, cases, files, ocr, chat, analysis, templates, docs, admin
│   └── tests/                                    # RBAC, integrity, parsers, isolation, guardrails
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   ├── src/
│   │   ├── assets/fonts/                         # Bundled Noto Sans Tamil + Inter (offline)
│   │   ├── i18n/                                 # en.json, ta.json (plain bilingual labels)
│   │   ├── api/                                  # Typed loopback API client
│   │   ├── components/                           # LockScreen, FileInventoryTable, ChatPanel, CitationDrawer, DocGenDialog
│   │   └── pages/                                # LoginPage, CasesPage, CaseWorkspace, AdminUsersPage, AdminAuditPage, AdminModelsPage
├── electron/
│   ├── main.ts                                   # Window, FastAPI launcher, folder picker, printToPDF IPC
│   └── preload.ts                                # Safe contextBridge API
├── templates/                                    # Starter editable Tamil/English templates (non-hardcoded)
├── scripts/
│   ├── generate_synthetic_tn_data.py             # Synthetic TN cybercrime cases (CDR/IPDR/CAF/Bank)
│   └── bench_cdr_100k.py                         # 100k-row parse & query latency benchmark
├── eval/
│   ├── eval_dataset.jsonl                        # Held-out TA/EN/mixed + refusal + legal-gate tests
│   └── run_eval.py                               # FR-15.11 offline model evaluation suite
└── packaging/                                    # Future Windows installer scripts (portable PG + Ollama)
```

---

## 6. Phased Build Plan (Independently Testable Milestones)

| Phase | Milestone Scope | Key Requirements | Exit / Verification Gate |
| --- | --- | --- | --- |
| **Phase 1** | **Project Scaffold + Auth/RBAC + Local PostgreSQL + Append-Only Audit Log** | `FR-1.1`–`FR-1.4`, `FR-13.1`–`FR-13.3`, `FR-14.1`, `NFR-SEC` | Login works with bcrypt; inactivity lock overlay tested; Admin gets `403` on IO endpoints; `UPDATE/DELETE` on `audit_logs` fails at DB trigger; Admin can view/export audit log. Electron shell loads React UI + FastAPI sidecar on `127.0.0.1`. |
| **Phase 2** | **Case Management + Read-Only Folder Scanner + SHA-256 Hashing** | `FR-2.1`–`FR-2.3`, `FR-3.1`–`FR-3.5`, `FR-4.1`–`FR-4.2`, `FR-12.6` | IO creates cases linked manually to one folder; inventory shows file kind, record type, size, status; IO overrides misclassification & selects subset; raw-byte SHA-256 stored; output folder excluded; automated test confirms evidence files untouched. |
| **Phase 3** | **Deterministic Parsers + Import Summary + 100k Benchmark + Synthetic TN Dataset** | `FR-5.1`–`FR-5.6`, `NFR-PERF`, `NFR-REL`, `FR-15.7` | Synthetic TN dataset generator creates 2–3 linked cybercrime cases (overlapping phone/IMEI/account/IP) + 100k-row CDR file. All 4 parsers populate PostgreSQL with provenance + import summary + `parse_rejections` + resumable job checkpoints. Benchmark parses 100k CDR well under 1 min. |
| **Phase 4** | **Analysis, Correlation & Cross-Case Entity Linking Engine** | `FR-2.4`, `FR-8.1`–`FR-8.6`, `FR-9.1`–`FR-9.3` | Deterministic SQL/Python endpoints deliver entity profiles, rankings, call↔bank correlation, IPDR links, forwarding/night/spike/rapid credit-debit/round-amount indicators, cross-case links (same IO only), "what next?" gap leads, and structured case summaries — all with citations and indicator-only framing. |
| **Phase 5** | **Local LLM Bilingual Chat (TA/EN/Tanglish), Grounded Citations & On-Demand Legal Guidance** | `FR-7.1`–`FR-7.5`, `FR-10.1`–`FR-10.2`, `FR-11.1`–`FR-11.3`, `FR-15.1`–`FR-15.6`, `FR-15.9` | Ollama serves local Qwen model; Tamil/English/mixed questions call deterministic tools; answers cite `(case, file, row/page)`; missing data refuses cleanly; legal provisions appear *only* when asked + marked advisory; chat memory persists per case with zero cross-case bleed; `model_version` logged in `audit_logs`. |
| **Phase 6** | **Template Document Generation, Versioning, Admin Anonymiser, Eval Suite & Optional OCR** | `FR-4.3`–`FR-4.4`, `FR-12.1`–`FR-12.6`, `FR-15.6`, `FR-15.10`–`FR-15.12`, `FR-6.1`–`FR-6.5` *(opt)* | Templates saved/reused; missing fields prompted; Reports carry hashes + exact disclaimer while Letters/Email drafts omit them; crisp Tamil+English PDF/DOCX/TXT generated into excluded output folder with version hashing; Admin PII-anonymised export works; `eval/run_eval.py` produces `EVALUATION_REPORT.md` + `MODEL_CARD.md`; optional local Tesseract OCR module tested. |
