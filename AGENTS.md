# AGENTS.md

Instructions for coding agents working in this repository. `CLAUDE.md` points here; keep one source of truth.

## What this project is

A fully local Intelligent Document Processing (IDP) platform for Indonesia Eximbank: scanned and digital documents go in, validated structured data with source evidence comes out (JSON, CSV, XLSX, REST API), with human review in between.

It is **not** a chatbot. Do not add chat, conversational AI, RAG, embeddings, vector databases, semantic retrieval, or calls to external AI APIs. Local LLMs and VLMs are allowed only for classification, visual understanding, extraction, normalisation and validation help. Plain SQL filters and PostgreSQL full-text search are fine. See `docs/architecture-decisions/0001-ruang-lingkup-idp.md`.

## Engineering Book Skills

For each task in this repository, use the relevant skills from Engineering Book Skills. Check the installed catalog or `~/.claude/plugins/marketplaces/engineering-book-skills/skills/`. Read the selected `SKILL.md` and the sections needed for the decision. State which skills apply and verify the result with project-specific tests. The collection is a development resource. The offline application must run independently of it.

| Work | Relevant skills |
| --- | --- |
| Classical computer vision, document geometry, image quality and preprocessing | `computer-vision-python`, `opencv` |
| Recognition models, training and error analysis | `ml-for-computer-vision`, `hands-on-ml` |
| Agent routing, tool budgets, fallbacks and human decisions | `ai-engineering` |
| Release checks, benchmarks, failure slices and monitoring | `reliable-ml` |
| Transactions, tenant isolation, queues and downstream delivery | `data-intensive-systems`, `data-integration` |
| Explaining operational measurements on dashboards and in reports | `data-storytelling` |

Preserve the IDP scope and the hard rules below when using a skill. Use aggregate telemetry. Keep synthetic integration checks separate from accuracy measurements on independently labelled documents.

## Hard rules

- **Personal data.** `dataset/raw_google` and `dataset/raw_data_sample_1` hold real people's documents. Never print, log, store, or show their text or images; only counts, statuses and timings. Never write raw NIK, OCR text, prompts, or unencrypted page images to logs or to disk.
- **Offline.** `OFFLINE_MODE` is on; the app may only talk to loopback. Model files are provisioned ahead of time under `models/` (git-ignored).
- **Version pins.** Keep numpy==1.26.4, opencv-python==4.10.0.84, torch==2.5.1, paddleocr==3.7.0 (paddlepaddle 3.3.1, paddlex 3.7.2). `onnxruntime-gpu` replaces `onnxruntime` only in a GPU environment; never install both.
- **Never fabricate.** No placeholder values, no invented benchmark numbers, no LLM confidence used as probability. A missing value is `null` with an explicit status.
- **No em dash** in UI text, docs or reports.
- **Git.** Do not commit unless the user asks. Other sessions may edit the repo concurrently: do not revert changes you did not make.
- **Do not touch the user's running server or GPU** (port 8000, llama-server on 8081) without asking.
- **Code style.** Small focused modules and functions, thin route handlers, no spaghetti. Pure functions where possible; I/O at the edges.

## Layout

| Path | What |
| --- | --- |
| `app/` | FastAPI app, ingest worker, OCR, extraction, review, storage |
| `app/routes/` | Thin HTTP handlers; logic lives in `app/` modules |
| `app/canonical/` | Vendor-neutral document representation (Pydantic, versioned) |
| `migrations/versions/` | Alembic, forward-only; never edit an applied migration |
| `web/` | React 19 + TypeScript + Vite SPA, built into `app/web_static/` |
| `scripts/` | Benchmarks, dataset preparation, model download, reports |
| `scripts/reading_benchmark/` | Reading benchmark by sample size (labelled pool or a folder of real scans) |
| `tests/` | pytest; PostgreSQL via `pgserver` fixtures |
| `docs/` | Architecture, ADRs, plan, gap analysis, measurements (Indonesian) |
| `dataset/`, `models/`, `storage/`, `bin/` | Git-ignored data, weights, encrypted storage, binaries |

## Commands (Windows, from the repo root)

```powershell
.\.venv\Scripts\python.exe -m pytest -q                    # all tests
.\.venv\Scripts\python.exe -m scripts.run_demo              # local server on 127.0.0.1:8000
npm --prefix web run build                                   # rebuild the SPA into app/web_static
.\.venv\Scripts\python.exe -m scripts.benchmark_reading      # reading benchmark, 60 labelled documents
.\.venv\Scripts\python.exe -m scripts.benchmark_reading --dir dataset/raw_data_sample_1   # a folder of real scans, counts only
```

OCR device: `OCR_DEVICE=cpu|gpu` (GPU needs `onnxruntime-gpu` plus CUDA 12 / cuDNN 9 runtime packages), `OCR_ENGINE=ppocrv5_mobile|ppocrv6_small|ppocrv6_medium`.

## Where to read first

1. `docs/architecture-gap-analysis.md`: what exists, what is missing.
2. `docs/implementation-plan.md`: phases and progress; tick items as they are finished and tested.
3. `docs/architecture-decisions/`: why the stack differs from the master prompt (PostgreSQL queue, Vite, local encrypted store).
4. `docs/research-references.md` and `docs/model-registry.md`: model IDs, licenses, measured hardware use.
