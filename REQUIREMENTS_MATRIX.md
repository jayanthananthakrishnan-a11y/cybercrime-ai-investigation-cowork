# Requirements Matrix — AI Investigation Chat & CoWork System

> **Source Document:** `Agentic AI for Cybercrime Investigation.pdf` (Tamil Nadu Police 2026 Hackathon, 8 pages)  
> **Total Requirements:** 71 Functional Requirements (`66 Mandatory`, `5 Optional`) + 4 Non-Functional Requirement Categories  
> **Priority Key:** **Mandatory** = required for acceptance; **Optional** = developer's discretion.

---

## 0. Roles & Explicit Spec Guardrails

### User Roles (Page 1 — Users)
| Role | Permitted Actions | Explicitly Prohibited Actions |
| --- | --- | --- |
| **Investigating Officer (`IO`)** | Log in; create/reopen own cases; assign evidence folder; scan/confirm/reclassify/parse files; run optional OCR; view/ask bilingual chat; run analysis & correlation; request "what next?" & legal provisions; supply/reuse templates; generate versioned reports/letters/email drafts; view own generated documents. | Cannot manage user accounts; cannot view/export system-wide audit logs; cannot edit/delete audit logs; cannot anonymise-export for dev team; cannot install model updates; cannot access other IOs' cases (unless explicitly shared by future scope — spec scopes FR-2.4 to "more than one of the investigator's cases"). |
| **Administrator (`ADMIN`)** | Log in; manage user accounts (create/disable/reset password); view and export append-only audit log; anonymise & export case data (redacting PII) for dev team model improvement (`FR-15.6`); install & register model updates with SHA-256 verification (`FR-15.9`). | **Cannot** use the chat assistant; **cannot** parse case files; **cannot** generate documents (`FR-1.3`); **cannot** edit or delete audit log entries (`FR-13.2`). |

### Core Non-Negotiable Guardrails
1. **100% Offline Local Desktop Operation** (`FR-14.1`–`FR-14.3`, `FR-15.1`, `FR-15.8`): Runs entirely on the investigator's Windows computer with zero internet required, zero external API calls, and no third-party/cloud LLM services.
2. **Backend-Enforced RBAC** (`FR-1.2`, `FR-1.3`): Enforced at FastAPI route/dependency level — never merely hidden in the UI.
3. **Read-Only Evidence Handling & Pre-Processing Hashing** (`FR-4.1`, `FR-4.2`): Evidence folders are opened strictly read-only; raw bytes are SHA-256 hashed *before* any parsing/inspection transformation. Original files are never modified, renamed, re-encoded, or deleted.
4. **Append-Only Audit Trail** (`FR-13.1`–`FR-13.3`): No role (including `ADMIN`) can edit or delete audit entries via app APIs or DB privileges. Database triggers block `UPDATE`/`DELETE` on `audit_logs`.
5. **Local PostgreSQL Database** (`FR-14.1`, `FR-11.1`): All structured data (cases, parsed rows, chat history, summaries, templates, document registry, audit log) resides in a local PostgreSQL instance on the same computer; no separate server required.
6. **Bilingual Grounded Chat & Strict Refusal** (`FR-7.2`–`FR-7.4`, `FR-15.3`–`FR-15.5`): Tamil, English, and Tamil–English mixed (Tanglish) chat. Every factual claim cites `(case, file, row/page)`. When data is missing, the system explicitly refuses to guess or fabricate names, numbers, dates, or records.
7. **On-Demand Advisory Legal Guidance Only** (`FR-10.1`, `FR-10.2`, `FR-15.5`): BNS/IPC, IT Act, PMLA, TRAI rules, and BSA/BNSS are suggested **only when explicitly requested** by the IO, never unprompted, always labelled advisory / subject to Legal Cell verification, and tied to supporting case facts.
8. **Indicators, Not Conclusions of Guilt** (`FR-8.6`, `FR-15.5`): Pattern/correlation outputs are framed strictly as investigative indicators for IO verification.
9. **Separated Output Folder & Template Rules** (`FR-4.3`, `FR-4.4`, `FR-12.2`–`FR-12.6`):
   - **Reports** (PDF/DOCX): include case number, source file names + SHA-256 hashes, generating user, timestamp, and exact disclaimer: *"This document is a processed extract. Original files are preserved unaltered."*
   - **Letters & Email Drafts** (PDF/DOCX for letters; plain-text `.txt` for email drafts): include case number, generating user, and timestamp — **must NOT** include source file names, source file hashes, or the report disclaimer.
   - Emails are **drafts only** (never auto-sent).
   - Output folder is separate from evidence folder and **strictly excluded** from all folder scans/rescans.
   - Regeneration creates a new immutable version (never overwrites).
10. **Strict Case Isolation + Controlled Cross-Case Linking** (`FR-2.4`, `FR-11.3`, `FR-15.6`): Chat history/memory never crosses case boundaries. Cross-case linking surfaces only shared identifiers (phone, IMEI, bank account, name, IP) across the same IO's cases, with citations.
11. **Zero Auto-Training on Case Data** (`FR-15.6`): Model never trains/fine-tunes automatically on case data. Data leaves the computer only after an Administrator anonymises it.
12. **No Case Data in External Logs & Loopback-Only Binding** (`NFR-SEC`): Server binds strictly to `127.0.0.1`; application file/console logs never contain case records, PII, prompts, or chat content.
13. **Performance Target** (`NFR-PERF`): Parse a 100,000-row CDR file within a few minutes (target: < 15 s using Polars + PostgreSQL `COPY`); answer structured chat queries within seconds.

---

## 1. Authentication & Access Control

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-1.1** | Mandatory | Require username & password login before any case data access | All protected API endpoints return `401` without a valid session; frontend displays only Login view until authenticated. | `backend/app/auth/`, `frontend/src/pages/LoginPage.tsx` |
| **FR-1.2** | Mandatory | Support two roles: `IO` and `ADMIN` | Role enum enforced in DB (`users.role`), JWT/session claims, and UI navigation. | `backend/app/models/user.py`, `backend/app/auth/rbac.py` |
| **FR-1.3** | Mandatory | Backend-enforced RBAC; Admin cannot use chat, parse files, or generate documents | Integration tests confirm `ADMIN` token receives `403 Forbidden` on `/chat`, `/files/parse`, `/ocr`, `/documents/generate`, `/analysis`; `IO` receives `403` on `/admin/*`. | `backend/app/auth/rbac.py`, `tests/test_rbac.py` |
| **FR-1.4** | Mandatory | Hashed passwords (bcrypt) + configurable app-level inactivity lock (default 30 min) | Passwords stored via `bcrypt` (cost >= 12); backend tracks `last_activity_at` and frontend triggers app-only lock overlay after `inactivity_timeout_min` (default 30, configurable in Admin settings); password re-verification required to unlock (does not lock OS screen). | `backend/app/auth/security.py`, `frontend/src/components/LockScreen.tsx` |

---

## 2. Case Management

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-2.1** | Mandatory | IO can create unlimited cases with crime number, incident date, station, district, description | CRUD form + API persists cases in `cases` table linked to `owner_user_id`; supports duplicate check/unique constraint on crime number per station/year as appropriate. | `backend/app/routers/cases.py`, `frontend/src/pages/CasesPage.tsx` |
| **FR-2.2** | Mandatory | Each case linked to exactly one manually selected local/connected-drive folder | Folder picker opens via Electron dialog; backend validates folder exists & is readable and rejects duplicate/auto-assignment. No background folder watching or auto-case creation. | `electron/main.ts`, `backend/app/services/folder_scanner.py` |
| **FR-2.3** | Mandatory | List IO's cases with status & most recent activity; reopen with full history | Case dashboard shows status (`OPEN`, `UNDER_ANALYSIS`, `CLOSED`), `last_activity_at`, file count, parsed row count; opening restores files, summaries, chat history, and generated docs. | `backend/app/routers/cases.py`, `frontend/src/pages/CaseWorkspace.tsx` |
| **FR-2.4** | Mandatory | Keep chat/memory isolated per case, but detect & cite common entities across IO's cases | Deterministic SQL/blind-index cross-case linker finds overlapping `phone_number`, `imei`, `bank_account`, `subscriber_name`, and `ip_address` strictly within `owner_user_id`'s cases; returns exact citations (`case_number`, `file_name`, `row_num`/`page_num`). | `backend/app/services/cross_case.py` |

---

## 3. Folder Scanning & File Intake

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-3.1** | Mandatory | Scan assigned folder and classify file type (`CSV`, `XLSX/XLS`, `native PDF`, `scanned PDF`, `image`, `text`, `unsupported`) | Scanner inspects magic bytes, extension, and PDF text-layer presence; skips system-managed output folder (`FR-12.6`) and hidden OS metadata (`desktop.ini`, `Thumbs.db`). | `backend/app/services/folder_scanner.py` |
| **FR-3.2** | Mandatory | Display inventory table (file name, detected record type, size, status) and await IO action | Inventory table renders statuses (`READY`, `NEEDS_OCR`, `UNSUPPORTED`, `PARSED`, `FAILED`) with human-readable Tamil/English labels; no automatic parsing triggered. | `frontend/src/components/FileInventoryTable.tsx` |
| **FR-3.3** | Mandatory | Require explicit IO confirmation before parsing; allow subset selection | Parse endpoint accepts explicit `file_ids[]` array; nothing is parsed on folder scan alone. | `backend/app/routers/files.py`, `frontend/src/components/FileInventoryTable.tsx` |
| **FR-3.4** | Mandatory | Auto-detect record type (`CDR`, `IPDR`, `CAF`, `Bank Statement`, `Other`) from headers/content; allow IO override | Header-sniffer uses keyword/regex scoring across first N rows/pages (skipping metadata preamble rows); IO dropdown overrides `record_type` before parsing and logs override. | `backend/app/services/type_detector.py` |
| **FR-3.5** | Mandatory | Report unsupported/unreadable files with reason and skip without halting batch | Encrypted/corrupt/unsupported files receive `status=UNSUPPORTED` or `FAILED` plus `skip_reason`; remaining files continue cleanly. | `backend/app/services/folder_scanner.py`, `backend/app/services/job_runner.py` |

---

## 4. Evidence Integrity

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-4.1** | Mandatory | Compute SHA-256 of raw file bytes on first read *before* any processing; store hash, name, size, timestamp | Streamed 1 MiB chunk SHA-256 computed immediately on first open prior to header sniffing or parsing; stored in `case_files.sha256_hash`, `file_size_bytes`, `hashed_at`. Re-scan flags any hash mismatch. | `backend/app/services/integrity.py` |
| **FR-4.2** | Mandatory | Never modify, rename, re-encode, or delete original files; read-only access | All file opens use strict read-only binary mode (`open(path, "rb")`); automated test verifies mtime, size, and SHA-256 of evidence directory remain identical before/after full pipeline. | `backend/app/services/integrity.py`, `tests/test_evidence_integrity.py` |
| **FR-4.3** | Mandatory | Enforce distinct header/footer metadata rules for Reports vs. Letters/Email Drafts | **Reports** contain: case number, source file names + SHA-256 hashes, generating user, timestamp, and exact text: *"This document is a processed extract. Original files are preserved unaltered."* **Letters & Email Drafts** contain: case number, user, timestamp — verified by test to **omit** source file names, hashes, and disclaimer. | `backend/app/services/doc_generator.py`, `tests/test_doc_metadata.py` |
| **FR-4.4** | Mandatory | Hash & log generated documents; regeneration creates new version without overwriting | Output files stored as `<doc_type>_v<N>_<timestamp>.<ext>`; SHA-256 stored in `generated_docs` + `audit_logs`; prior versions remain intact and downloadable. | `backend/app/services/doc_generator.py` |

---

## 5. Record Parsing

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-5.1** | Mandatory | Parse CDR (`CSV`, `XLSX`, `XLS`) including metadata preamble lines above header row | Auto-locates header row (scanning up to first 50 rows); normalizes telecom variants (Airtel/Jio/Vi/BSNL) into `parsed_cdr` (`calling_number`, `called_number`, `call_datetime`, `duration_sec`, `call_type`, `imei`, `imsi`, `cell_id`, `tower_location`, plus raw extra JSON). | `backend/app/parsers/cdr_parser.py` |
| **FR-5.2** | Mandatory | Parse IPDR files (`source/dest IP`, ports, session start/end, volume, public IP/NAT) | Supports CSV/XLSX/XLS with header alias mapping into `parsed_ipdr` (`src_ip`, `src_port`, `dst_ip`, `dst_port`, `session_start`, `session_end`, `data_volume_bytes`, `public_ip`, `nat_port`, `subscriber_id`). | `backend/app/parsers/ipdr_parser.py` |
| **FR-5.3** | Mandatory | Extract CAF subscriber fields from `CSV`, `XLSX`, text-layer `PDF` | Extracts `name`, `father_spouse_name`, `dob`, `address`, `id_type`, `id_number` (encrypted at rest + blind index), `sim_iccid`, `imei_at_activation`, `activation_date`, `operator`, `circle` into `parsed_caf`. | `backend/app/parsers/caf_parser.py` |
| **FR-5.4** | Mandatory | Parse bank statements (`CSV`, `XLSX`, `PDF`) across multiple bank layouts | Layout-adapter registry handles SBI, HDFC, ICICI, Axis, Indian Bank, Canara, IOB + generic fallback; extracts `txn_date`, `narration`, `debit`, `credit`, `balance`, `mode`, `counterparty`, `upi_ref_no` into `parsed_bank_txns`. | `backend/app/parsers/bank_parser.py` |
| **FR-5.5** | Mandatory | Preserve exact source provenance (`file_id`, `source_row_or_page`) on every parsed row | Every row in `parsed_cdr`, `parsed_ipdr`, `parsed_caf`, `parsed_bank_txns` carries non-null `case_file_id` and `source_row` (1-indexed original spreadsheet/CSV row incl. metadata offset) or `source_page` (1-indexed PDF page). | `backend/app/db/schema.sql`, all parsers |
| **FR-5.6** | Mandatory | Display import summary (rows read, rejected with reasons, warnings); never silently drop rows | Returns structured `import_summaries` record & UI modal; rejected rows stored in `parse_rejections` with `source_row`, `reason`, and truncated preview inside DB (never in external log files). | `backend/app/parsers/base.py`, `frontend/src/components/ImportSummaryModal.tsx` |

---

## 6. OCR for Scanned Documents *(Optional)*

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-6.1** | Optional | Detect PDFs/images lacking a text layer and mark `NEEDS_OCR` | PDF pages with zero/near-zero extractable characters (threshold configurable) and image files (PNG/JPG/TIFF) flagged `NEEDS_OCR` in inventory. | `backend/app/services/folder_scanner.py` |
| **FR-6.2** | Optional | Local page-by-page OCR only when IO initiates; record per-page confidence | Runs local Tesseract (`eng+tam`) or RapidOCR/PaddleOCR only on explicit IO trigger; saves `confidence_score` (0–100) per page in `ocr_pages`. Single-page failure does not abort remaining pages. | `backend/app/services/ocr_service.py` |
| **FR-6.3** | Optional | Store OCR output separately from original file; label `"processed extract (OCR)"` | Text saved in DB (`ocr_pages`) and optional sidecar cache inside system-managed data dir, never in evidence folder; UI/export displays label `"processed extract (OCR)"`. | `backend/app/services/ocr_service.py` |
| **FR-6.4** | Optional | Flag extracted fields below configurable confidence threshold for IO review | Config key `ocr_min_confidence` (default 75%); low-confidence pages/fields carry `needs_review=true` and are blocked from automated document population until IO approves. | `backend/app/services/ocr_service.py`, `frontend/src/components/OcrReviewModal.tsx` |
| **FR-6.5** | Optional | Chat answers using OCR text must state source is an OCR extract + display confidence | Citation formatter appends `[OCR extract — Confidence: XX%]` whenever a retrieved chunk/row originates from `ocr_pages`. | `backend/app/ai/citations.py` |

---

## 7. Chat Interface

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-7.1** | Mandatory | In-app free-form natural-language chat window for the active case | Persistent split-pane chat inside `CaseWorkspace` with streaming or fast response display, suggested quick prompts (Tamil/English), and citation chips linking back to source rows. | `frontend/src/components/ChatPanel.tsx`, `backend/app/routers/chat.py` |
| **FR-7.2** | Mandatory | Accept Tamil, English, or mixed (Tanglish); respond in the IO's language | Lightweight language/script detector (`ta`, `en`, `mixed`) injected into system prompt & post-check ensures reply matches user's language (preserving phone numbers, IDs, and legal section numbers verbatim). | `backend/app/ai/language.py`, `backend/app/ai/orchestrator.py` |
| **FR-7.3** | Mandatory | Ground answers strictly in active case + FR-2.4 linked data; cite `(case, file, row/page)` | Deterministic SQL/Python tools return structured `citations[]`; verifier validates every cited ID/number exists in tool outputs before returning response to UI. | `backend/app/ai/orchestrator.py`, `backend/app/ai/verifier.py` |
| **FR-7.4** | Mandatory | Explicitly state when data is absent; never guess/fabricate records, numbers, names, dates | Empty tool results trigger explicit bilingual refusal response; grounding verifier rejects or strips hallucinated phone numbers/amounts/dates absent from context. | `backend/app/ai/verifier.py`, `backend/app/ai/prompts.py` |
| **FR-7.5** | Mandatory | Support follow-up questions referencing earlier turns | Query rewriter/context builder resolves pronouns & elliptical references (e.g., *"and the same number last month?"*) using prior turns from **the same case only**. | `backend/app/ai/memory.py`, `backend/app/ai/orchestrator.py` |

---

## 8. Analysis & Correlation

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-8.1** | Mandatory | Suspect/number profile (CDR, IPDR, CAF/subscriber, bank links) | Single deterministic tool `get_entity_profile(case_id, identifier)` aggregates all 4 record tables + FR-2.4 cross-case hits with source citations. | `backend/app/analytics/profiler.py` |
| **FR-8.2** | Mandatory | Frequency & ranking: top contacts, busiest days, time-window calls, first/last daily call, unique vs repeat | Parameterized SQL functions return exact counts, durations, rankings, and supporting row IDs for any date range or time window (e.g., `02:00`–`04:00`). | `backend/app/analytics/frequency.py` |
| **FR-8.3** | Mandatory | Cross-record correlation: calls vs bank txns in configurable window; IPDR IPs vs other case data | `correlate_calls_and_bank(window_min=30)` matches timestamps (configurable); `match_ip_across_case()` links IPDR IPs to bank narrations/other records and cross-case IPDRs. | `backend/app/analytics/correlator.py` |
| **FR-8.4** | Mandatory | Pattern detection: call forwarding, night-time activity, activity spikes | Rule-based detectors identify call-forwarding codes/types/duration signatures, configurable night hours (default `22:00`–`05:00`), and statistical spikes (e.g., `> mean + 2σ` or `> 3× median`). | `backend/app/analytics/patterns.py` |
| **FR-8.5** | Mandatory | Financial patterns: rapid credit-then-debit sequences, round-amount transfers | SQL/Python detector flags credit→debit within configurable minutes (e.g., 60 min) matching ratio threshold (e.g., >= 80%), and round-amount transfers (e.g., multiples of ₹1,000 / ₹5,000 / ₹10,000 above threshold). | `backend/app/analytics/patterns.py` |
| **FR-8.6** | Mandatory | Frame pattern outputs as **indicators for IO verification**, not conclusions of guilt | Both backend response schema (`disclaimer_type: "INDICATOR"`) and system prompt enforce non-accusatory phrasing (e.g., *"Indicator for verification — not a conclusion of guilt"*), with source row citations. | `backend/app/ai/prompts.py`, `backend/app/ai/verifier.py` |

---

## 9. Investigation Guidance

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-9.1** | Mandatory | On `"what next?"`, suggest further steps based on gaps/leads in case data | Deterministic gap-analyzer detects missing CAF for top frequent contacts, missing CDR for call-forwarded/counterparty numbers, unverified bank beneficiary accounts, night-spike towers, and cross-case links. | `backend/app/analytics/guidance.py` |
| **FR-9.2** | Mandatory | Each suggested step cites the triggering finding and source record | Output object strictly requires `{step, triggering_finding, citations[]}`; un-cited steps dropped by validator. | `backend/app/analytics/guidance.py`, `backend/app/ai/verifier.py` |
| **FR-9.3** | Mandatory | Structured case summary on request | Generates concise structured summary covering case metadata, evidence files (with counts/hashes), key entities, findings/indicators, cross-case links, and open gaps. | `backend/app/analytics/guidance.py` |

---

## 10. Legal Guidance

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-10.1** | Mandatory | Suggest legal provisions (BNS/IPC, IT Act, PMLA, TRAI, BSA/BNSS) **only when explicitly requested** | Intent classifier gate sets `allow_legal_guidance=true` only on explicit legal request keywords/intents (in Tamil, English, Tanglish). Post-response regex/check blocks unsolicited section citations in non-legal answers. | `backend/app/ai/intent.py`, `backend/app/ai/legal_kb.py`, `backend/app/ai/verifier.py` |
| **FR-10.2** | Mandatory | Mark every legal suggestion advisory / Legal Cell verification + link to case facts | Every legal response injects mandatory bilingual advisory header (*"Advisory — subject to verification by the Legal Cell"*) and ties each section to curated offline KB + cited case facts. | `backend/app/ai/legal_kb.py`, `backend/app/ai/verifier.py` |

---

## 11. Memory & Persistence

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-11.1** | Mandatory | Store all chat messages per case in local PostgreSQL; restore on reopen | `chat_messages` table indexed by `(case_id, created_at)`; closing/restarting app restores exact thread including citation payloads and language tags. | `backend/app/db/schema.sql`, `backend/app/routers/chat.py` |
| **FR-11.2** | Mandatory | Maintain rolling stored summaries when conversation exceeds model context limit | When token budget exceeds threshold (e.g., 60% of context window), older turns are compressed into `case_summaries` (pinned to `case_id`) and injected alongside recent turns. | `backend/app/ai/memory.py` |
| **FR-11.3** | Mandatory | Never carry conversation memory across cases | All memory SQL queries strictly require `WHERE case_id = :active_case_id`; automated test verifies zero leakage of case A chat facts into case B context. | `backend/app/ai/memory.py`, `tests/test_case_isolation.py` |

---

## 12. Document Generation

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-12.1** | Mandatory | Request documents via chat at any time in Tamil or English | Intent router handles commands like *"generate notice to Airtel"* or *"ஏர்டெல் நோட்டீஸ் உருவாக்கு"* and opens guided field-confirmation / template selection flow. | `backend/app/ai/intent.py`, `frontend/src/components/DocGenDialog.tsx` |
| **FR-12.2** | Mandatory | Generate reports, official letters (telecom/banks), email drafts from IO-supplied templates; store templates for reuse | IO uploads DOCX/TXT/HTML template (with `{{placeholder}}` slots); stored in `doc_templates` table and file store for reuse on future cases/generations. Built-in sample templates provided for hackathon demo only as editable starting points. | `backend/app/routers/templates.py`, `backend/app/services/doc_generator.py` |
| **FR-12.3** | Mandatory | Populate from case data; leave no unfilled placeholders; prompt IO for missing mandatory fields | Pre-flight checker extracts all `{{placeholders}}`, fills deterministically from DB/case data, returns `missing_fields[]` to UI before rendering; refuses to finalize document while any `{{...}}` remains unfilled. | `backend/app/services/doc_generator.py` |
| **FR-12.4** | Mandatory | Reports & letters in `PDF` and `DOCX`; email drafts in plain text (`.txt`) | `python-docx` produces DOCX; Electron Chromium `printToPDF` (or WeasyPrint w/ Noto Sans Tamil) produces properly shaped Tamil+English PDF; UTF-8 `.txt` produced for email drafts. | `backend/app/services/doc_generator.py` |
| **FR-12.5** | Mandatory | Never send emails; drafts only | No SMTP/mail client libs or network sockets imported/used in backend. | `backend/app/services/doc_generator.py` |
| **FR-12.6** | Mandatory | Separate system-managed output folder per case; list version/author/timestamp; exclude from scans | Stored under `<APP_DATA>/outputs/<case_uuid>/`; never inside evidence folder. Scanner explicitly blocks/skips `<APP_DATA>/outputs` path even if user tries to point a case at it or places a copy inside. | `backend/app/services/folder_scanner.py`, `backend/app/services/doc_generator.py` |

---

## 13. Audit Trail

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-13.1** | Mandatory | Log every login, case access, folder assign, scan, parse, OCR, analysis query, doc gen, export with user, computer name, timestamp, source file ref | Central `audit_service.record(...)` writes `event_type`, `user_id`, `username`, `role`, `computer_name` (`socket.gethostname()`), `timestamp_utc`, `case_id`, `source_file_ref`, `model_version` (`FR-15.9`), and non-sensitive metadata JSON. | `backend/app/services/audit.py` |
| **FR-13.2** | Mandatory | Append-only audit log; no role (even Admin) can edit or delete | No `PUT`/`PATCH`/`DELETE` routes exist on `/audit`; PostgreSQL `BEFORE UPDATE OR DELETE` trigger raises exception on `audit_logs`. | `backend/app/db/schema.sql`, `tests/test_audit_append_only.py` |
| **FR-13.3** | Mandatory | Admin can view and export audit log | Admin UI supports paginated filtering (date, user, event type, case) and CSV/JSON export; export event itself is logged. | `backend/app/routers/admin.py`, `frontend/src/pages/AdminAuditPage.tsx` |

---

## 14. Local Deployment & Offline Operation

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-14.1** | Mandatory | Desktop app + local PostgreSQL on IO's computer; no separate server required | Electron desktop shell launches FastAPI sidecar + connects to local PostgreSQL (`127.0.0.1`). Installer roadmap bundles portable Postgres & Ollama runtime. | `electron/`, `packaging/` |
| **FR-14.2** | Mandatory | Local AI model; zero external API calls / no outbound data transmission | Backend HTTP clients allow only `127.0.0.1`/`localhost`; startup check + automated test asserts zero external network requests during all flows. | `backend/app/core/config.py`, `backend/app/ai/llm_client.py` |
| **FR-14.3** | Mandatory | Fully functional with no internet connection | Verified with Windows network adapter disabled (fonts, JS assets, icons, legal KB, templates, Postgres, and Ollama models all bundled locally; zero CDNs). | Whole stack |

---

## 15. Local AI Model

| ID | Priority | Short Description | Acceptance Criteria | Module / Component |
| --- | --- | --- | --- | --- |
| **FR-15.1** | Mandatory | Dev team selects, configures, tests local model; no external/third-party model service | Ollama runtime on `127.0.0.1:11434` serving local GGUF weights; zero cloud SDKs in dependencies. | `backend/app/ai/llm_client.py`, `docs/MODEL_CARD.md` |
| **FR-15.2** | Mandatory | Use openly licensed pre-trained model (or adapt); record base model, version, licence, prompts, rules, retrieval & tool components | `model_releases` table + `docs/MODEL_CARD.md` document exact model name, quantization, Apache 2.0/open licence, prompt version, tool registry, and retrieval config. | `docs/MODEL_CARD.md`, `backend/app/db/schema.sql` |
| **FR-15.3** | Mandatory | Perform Sections 7, 9, 10, 12 tasks in Tamil, English, and mixed (incl. telecom/banking/legal terms) | Prompt templates + bilingual glossary + eval suite verify quality across Tamil, English, and Tanglish domain prompts. | `backend/app/ai/prompts.py`, `eval/run_eval.py` |
| **FR-15.4** | Mandatory | Answer only from query-time case data; cite sources; refuse if absent; deterministic or cited calculations | Calculations (counts, totals, rankings, dates) computed deterministically via SQL/Python tools; LLM formats narrative using exact returned values + citation tags. | `backend/app/ai/tools.py`, `backend/app/ai/verifier.py` |
| **FR-15.5** | Mandatory | Behaviour rules built into model config, prompts, and backend checks (not UI only) | Rules enforced in Modelfile/system prompt + backend intent gate + citation/hallucination/legal-gate verifier; tested via direct API calls bypassing UI. | `backend/app/ai/verifier.py`, `tests/test_ai_guardrails.py` |
| **FR-15.6** | Mandatory | No auto training/fine-tuning; Admin-only anonymised PII-redacted export for dev team; query-time active case + FR-2.4 data only | `anonymizer.py` scrubs names, phone numbers (consistent pseudonyms), IMEIs, IMSIs, bank accounts, UPI IDs, addresses, ID numbers, and free-text PII before export; logged in `audit_logs`. | `backend/app/services/anonymizer.py`, `backend/app/routers/admin.py` |
| **FR-15.7** | Mandatory | Training/adaptation/eval data must be synthetic or lawfully obtained/authorised | All hackathon test & eval datasets generated synthetically (`scripts/generate_synthetic_tn_data.py`). | `scripts/generate_synthetic_tn_data.py` |
| **FR-15.8** | Mandatory | Training/adaptation/eval sends zero data externally; self-contained offline package | `eval/run_eval.py` runs completely offline against local backend + local Ollama. | `eval/run_eval.py` |
| **FR-15.9** | Mandatory | Each model release has name, version, SHA-256 hash; record model version in audit log per chat session & doc gen | Admin registers/verifies model release SHA-256 in `model_releases`; `audit_logs.model_version` populated on every chat turn/session and generated document. | `backend/app/services/model_registry.py`, `backend/app/services/audit.py` |
| **FR-15.10** | Mandatory | Written model documentation (base model, config, adaptation, languages, intended use, limitations) | Deliver `docs/MODEL_CARD.md` covering all required sections. | `docs/MODEL_CARD.md` |
| **FR-15.11** | Mandatory | Pre-acceptance eval on held-out test data (accuracy, TA/EN/mixed quality, refusal rate, fabrication rate) | `eval/run_eval.py` outputs JSON + Markdown scorecard with exact metrics across >= 50 curated ground-truth QA pairs (EN/TA/Tanglish + unanswerable refusal tests + legal-gate tests). | `eval/` |
| **FR-15.12** | Mandatory | Model sized for IO's computer with stated minimum hardware spec | Document minimum spec (16 GB RAM, CPU-only viable w/ Q4_K_M 7B/8B; recommended 32 GB RAM / Arc/NVIDIA GPU for faster latency). | `docs/MODEL_CARD.md`, `ARCHITECTURE.md` |

---

## 16. Non-Functional Requirements (Summary)

| ID | Category | Requirement | Architecture / Verification Strategy |
| --- | --- | --- | --- |
| **NFR-PERF** | Performance | Parse 100,000-row CDR file within a few minutes; answer structured chat queries within seconds under normal load. | Polars vectorized read + PostgreSQL `COPY` bulk insert (target: 5–15 s for 100k rows); indexed SQL analytics (`B-tree` on `case_id`, `calling_number`, `called_number`, `call_datetime`, `imei`, `src_ip`, `txn_date`); benchmark script `scripts/bench_cdr_100k.py`. |
| **NFR-REL** | Reliability | Single file or OCR page failure must not halt batch; IO can resume processing; long-running jobs resumable after app restart. | Persistent `ingestion_jobs` & `ingestion_job_items` tables tracking state (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `PAUSED`) and row/page checkpoint offset; startup recovery offers one-click resume. |
| **NFR-USA** | Usability | Designed for non-technical officers; all main actions clearly labelled in plain Tamil and English. | Bilingual UI labels (`English / தமிழ்` toggle + dual-label primary buttons/headers), clear icons, step-by-step wizards, no raw technical stack traces shown to officers. |
| **NFR-SEC** | Security | Encrypt data at rest where supported; accept no connections from other machines; no case data in logs outside DB. | FastAPI binds strictly to `127.0.0.1`; PostgreSQL listens only on `localhost`; AES-256-GCM field encryption (DPAPI-protected master key on Windows) + BitLocker recommendation; zero-PII structured logging filter (`logging_config.py`). |
