# AI Investigation Chat & CoWork System

**Tamil Nadu Police 2026 Hackathon** — A **100% offline, local-first Windows desktop application** for cybercrime investigators to scan evidence folders read-only, hash raw bytes with SHA-256, parse telecom and banking records deterministically, correlate cross-case links, query a grounded bilingual (`EN / தமிழ் / Tanglish`) local AI assistant, and generate versioned reports, notices, and drafts.

> Full requirement mapping: [REQUIREMENTS_MATRIX.md](REQUIREMENTS_MATRIX.md)  
> System design & schema: [ARCHITECTURE.md](ARCHITECTURE.md)  
> Model documentation (`FR-15.10`): [docs/MODEL_CARD.md](docs/MODEL_CARD.md)  
> Hardening & deployment guide: [DEPLOYMENT.md](DEPLOYMENT.md)

---

## Key Capabilities & Guardrails

- **100% Offline, Loopback-Only (`FR-14.1`–`FR-14.3`, `NFR-SEC`):** FastAPI binds strictly to `127.0.0.1:8765`, PostgreSQL connects via `127.0.0.1`, Ollama runs locally on `127.0.0.1:11434` (`trust_env=False`), and all fonts (`Inter` + `Noto Sans Tamil`) are bundled locally — zero external APIs or CDN calls.
- **Strict Backend RBAC & Inactivity Lock (`FR-1.1`–`FR-1.4`):** `bcrypt` (cost 12) passwords, revocable server-side sessions, configurable app-level inactivity lock (`423 Locked`), and strict `IO` vs `ADMIN` enforcement (`ADMIN` cannot chat, parse files, or generate documents; `IO` cannot view audit logs, manage users, or export anonymized research data).
- **Read-Only Evidence & SHA-256 Integrity (`FR-3`, `FR-4.1`–`FR-4.2`):** Evidence folders are opened strictly in read-only binary mode (`open(path, "rb")`). Streaming 1 MiB chunked SHA-256 hashes are computed *before* inspection/parsing; rescans detect `HASH_MISMATCH` and `MISSING` files. Symlinks/junctions and system-managed output folders (`FR-12.6`) are safely skipped/excluded.
- **Deterministic Multi-Format Parsers (`FR-5.1`–`FR-5.6`):** Streaming `CDR`, `IPDR`, `CAF` (CSV/XLSX/XLS/native PDF), and `Bank Statements` (CSV/XLSX/XLS/native PDF) loaded via `psycopg` v3 `COPY`. Handles operator preambles, header aliases, mixed IST/ISO dates, currency cleaning, and malformed-row tracking (`parse_rejections`).
- **Encryption at Rest & Zero-PII Logging (`NFR-SEC`):** Sensitive fields (`address`, `id_number`, `account_no`, rejection previews) use AES-256-GCM with Windows DPAPI key protection plus HMAC-SHA256 blind indexes for exact joins. External app logs (`app.jsonl`) and append-only `audit_logs` never store raw PII or prompt text.
- **Analysis & Authorized Cross-Case Linking (`FR-2.4`, `FR-8`, `FR-9`):** Deterministic SQL/Python analytics for CDR/IPDR/Bank, within-case temporal correlations, gap-based `"What Next?"` leads, 360° entity profiles, and IO-scoped cross-case links (`PHONE`, `IMEI`, `PUBLIC_IP`, `BANK_ACCOUNT_BIDX`, `ID_NUMBER_BIDX`) framed strictly as indicators for IO verification (`FR-8.6`).
- **Grounded Bilingual AI Chat & On-Demand Legal Guidance (`FR-7`, `FR-10`, `FR-11`, `FR-15`):** Local `qwen2.5:7b-instruct` (Apache-2.0) via Ollama with deterministic tool-calling, English/Tamil/Tanglish support, backend verifier stripping fabricated phone numbers and unsolicited legal sections, clean offline fallback, case-isolated chat memory, and an offline curated legal KB (`IT Act 2000`, `BNS/BNSS/BSA 2023`, `PMLA`) strictly on-demand.
- **Versioned Document Generation & Tamil PDFs (`FR-4.3`–`FR-4.4`, `FR-12`):** 5 bilingual templates (`DOCX`, `PDF`, `TXT`) saved strictly in excluded per-case output folders with sequential versions (`v1`, `v2`, ...) and SHA-256 hashes. Exact `FR-4.3` Report vs. Letter/Email Draft metadata rules enforced. Clean HarfBuzz Tamil PDF shaping via Electron Chromium `printToPDF` / local headless Edge, and DOCX `w:cs="Nirmala UI"`.
- **Admin Anonymisation Export (`FR-15.6`) & Optional OCR (`FR-6`):** Irreversible HMAC-pseudonymized research export (`ADMIN` only), offline evaluation suite (`scripts/eval_local_llm.py`), and gracefully degrading optional Tesseract (`eng+tam`) OCR hook.

---

## Architecture & Tech Stack

| Layer | Technology |
| --- | --- |
| **Desktop Shell** | Electron 33 (`contextIsolation: true`, `sandbox: true`, native folder picker, Chromium `printToPDF`) |
| **Frontend** | React 18, Vite 6, TypeScript, Tailwind CSS 3, `i18next` (`EN / தமிழ்`), bundled `@fontsource/inter` & `@fontsource/noto-sans-tamil` |
| **Backend** | FastAPI, Python 3.11, SQLAlchemy 2.0, `psycopg` v3 (`COPY`), Alembic, `bcrypt`, `cryptography` (AES-256-GCM + DPAPI) |
| **Database** | Local PostgreSQL 17 (`127.0.0.1`) with DB-enforced append-only triggers on `audit_logs` |
| **Parsing & Docs** | `openpyxl`, `xlrd`, `pymupdf` (`PyMuPDF`), `python-docx`, local headless Edge/Chromium PDF shaping |
| **Local AI** | Ollama (`127.0.0.1:11434`) running `qwen2.5:7b-instruct` (Apache-2.0) |

---

## Local Setup (Windows PowerShell)

### Prerequisites
- **Python 3.11.x** (recommended; pinned in `backend/.venv`)
- **Node.js 20+** and **npm**
- **PostgreSQL 16 or 17** running locally on `127.0.0.1`
- **Ollama** installed locally with `qwen2.5:7b-instruct` pulled (optional — app gracefully falls back to deterministic mode if offline)

### 1. Backend Environment
```powershell
# Create Python 3.11 venv and install dependencies
py -3.11 -m venv backend\.venv
.\backend\.venv\Scripts\pip.exe install -e "backend[dev]"

# Create local .env from template and set your PostgreSQL port/password
Copy-Item backend\.env.example backend\.env
notepad backend\.env
```

> Never commit `backend/.env`. Only `backend/.env.example` belongs in Git.

### 2. Initialize PostgreSQL Schema & Triggers
```powershell
cd backend
.\.venv\Scripts\python.exe -m app.db.init_db
cd ..
```

### 3. Seed Initial Accounts (`admin` and `io_officer`)
Generates strong random passwords and prints them **once** in the terminal:
```powershell
.\backend\.venv\Scripts\python.exe scripts\seed_dev_users.py
```

### 4. Pull & Warm Up Local Ollama Model (Optional for Live LLM)
```powershell
ollama pull qwen2.5:7b-instruct
```
*(If Ollama is stopped, chat cleanly falls back to verified deterministic Phase 4 analytics.)*

### 5. Install Frontend & Electron Dependencies
```powershell
cd frontend
npm install
cd ..\electron
npm install
cd ..
```

### 6. Start the Application
Run these in separate terminals:

```powershell
# Terminal 1 — FastAPI backend (127.0.0.1:8765)
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8765

# Terminal 2 — Vite frontend (127.0.0.1:5173)
cd frontend
npm run dev

# Terminal 3 — Electron desktop shell (optional)
cd electron
npm run dev
```

Open **`http://127.0.0.1:5173/`** in your browser (or use the Electron desktop window).

> **Note for Windows paths containing `&`:** `frontend/package.json` and `electron/package.json` invoke `node ./node_modules/...` directly so builds work reliably even inside folders with `&` or spaces.

---

## Synthetic Tamil Nadu Demo Dataset (`TN-CYB-2026-001`)

Generate the strictly synthetic 2-case Tamil Nadu dataset (9 files, 743 valid rows, 8 intentionally malformed rows, shared phone/IMEI/public IP/mule bank account):

```powershell
.\backend\.venv\Scripts\python.exe scripts\generate_synthetic_tn_data.py
```

Output folder (gitignored):
- `sample_data\synthetic_tn\Case1_Chennai_UPI_Phishing` (5 files)
- `sample_data\synthetic_tn\Case2_Coimbatore_Job_Scam` (4 files)

**Demo Tips:**
- Create one combined case (e.g., `TN-CYB-2026-001`) linked to `sample_data\synthetic_tn` for a quick all-in-one walkthrough (`9` files parsed, `743` valid rows, `8` rejected).
- To demonstrate **Cross-Case Links (`FR-2.4`)** live, create **two separate cases** under `io_officer` linked to `Case1_Chennai_UPI_Phishing` and `Case2_Coimbatore_Job_Scam`, then scan, parse, and run analysis on both.

---

## Verification & Benchmarks

```powershell
# Full automated test suite (Phases 1–6: 24/24 passing)
cd backend
.\.venv\Scripts\pytest.exe -v
cd ..

# 100,000-row CDR streaming parse & PostgreSQL COPY benchmark (NFR-PERF)
# Verified: 17.45 s (~5,732 rows/sec), 3.74 MB peak Python memory
.\backend\.venv\Scripts\python.exe scripts\bench_cdr_100k.py --rows 100000

# Offline local AI & guardrails evaluation script (FR-15.11)
.\backend\.venv\Scripts\python.exe scripts\eval_local_llm.py --out docs\eval_report_offline.json

# Production frontend & Electron builds
cd frontend; npm run build; cd ..\electron; npm run build; cd ..
```

---

## License & Notice
Developed for the **Tamil Nadu Police 2026 Hackathon**. All test datasets are strictly synthetic. Investigative outputs are indicators for officer verification only, and legal references are advisory pending Legal Cell verification.
