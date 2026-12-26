# Model Card — AI Investigation Chat & CoWork System (`FR-15.2`, `FR-15.10`, `FR-15.12`)

## 1. Base Model & Runtime
- **Primary Recommended Model:** `Qwen2.5-7B-Instruct` (`qwen2.5:7b-instruct`, Q4_K_M quantization, ~4.7 GB)
- **License:** Apache-2.0 (openly licensed, local self-hosted weights)
- **Alternative Benchmark Candidates:** `Qwen2.5-14B-Instruct` (Apache-2.0), `Gemma 3 12B IT` (Gemma Terms — check deployment acceptance)
- **Runtime:** Local Ollama daemon bound strictly to `http://127.0.0.1:11434` (`trust_env=False`, zero external API calls)

## 2. Adaptation, Retrieval & Tool-Use Architecture
- **No automatic training or fine-tuning on case data** (`FR-15.6`).
- **Deterministic Tool Calling (`backend/app/ai/tools.py`):** All counts, totals, rankings, durations, timelines, correlations, and cross-case links are computed in PostgreSQL/Python by Phase 4 modules (`frequency.py`, `correlator.py`, `profiler.py`, `cross_case.py`, `guidance.py`).
- **Backend Verifier (`backend/app/ai/verifier.py`):** Enforces spec rules independent of UI (`FR-15.5`):
  - Refuses cleanly when parsed case data is absent (`FR-7.4`).
  - Strips fabricated/ungrounded 10-digit phone numbers not present in tool evidence.
  - Blocks unsolicited legal section citations when legal guidance was not requested (`FR-10.1`).
  - Injects advisory disclaimers on legal guidance (`FR-10.2`) and indicator-only disclaimers on pattern findings (`FR-8.6`).
- **Graceful Offline Fallback:** When Ollama is stopped or weights are not yet pulled, chat returns verified deterministic Phase 4 analysis directly with an explicit offline status badge.

## 3. Supported Languages (`FR-15.3`)
- English (`en`), Tamil (`தமிழ்`, `ta`), and code-mixed Tamil-English (`tanglish`), including telecom (`CDR/IPDR/CAF`), banking (`UPI/NEFT/IMPS`), and Indian legal terminology (`IT Act 2000`, `BNS/BNSS/BSA 2023`).

## 4. Minimum Hardware Specification (`FR-15.12`)
- **Minimum:** Windows 10/11 64-bit, 4-core CPU, 16 GB RAM, 25 GB free disk (runs Q4_K_M 7B on CPU).
- **Recommended (verified workstation):** Intel Core Ultra 7 258V / equivalent, 32 GB RAM, Arc/RTX GPU, NVMe SSD.

## 5. Known Limitations
- Local 7B models may produce less fluent Tamil legal prose than larger models; therefore all numeric claims come from deterministic tools and all legal references are advisory pending Legal Cell verification.
- Optional OCR (`FR-6`) requires offline installation of Tesseract 5 with `eng` and `tam` traineddata packs.
- Model release SHA-256 hash should be populated in `model_releases` via Admin registration once weights are frozen for production acceptance (`FR-15.9`).
