# Eximbank Local RAG, Ragas Evaluation, Retraining & N-Scale Benchmark Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the Node.js Vercel AI SDK subprocess bridge with pure-Python local LangChain + Ragas evaluation, add RLS-governed feedback & retraining dataset curation/fine-tuning, and add an Indonesia Eximbank `N`-document CPU/GPU capacity benchmark.

**Architecture:** Runtime LLM calls move in-process to Python via a loopback-locked LangChain OpenAI-compatible client (`127.0.0.1` `llama-server`) with optional PII-redacted loopback Langfuse callbacks. PostgreSQL 16 (`FORCE ROW LEVEL SECURITY`, `NOBYPASSRLS`) stores `rag_feedback` inheriting source document sensitivity and UU PDP cascade deletion, feeding JSONL exporters (`ragas_eval`, `embedding_triplets`, `sft_qwen`, `ocr_crops`), a local `multilingual-e5-small` fine-tuner + atomic vector re-indexer, a local Ragas evaluator, and an `N`-document scaling benchmark.

**Tech Stack:** Python 3.10+, FastAPI, PostgreSQL 16 + `pgvector`, SQLAlchemy + Alembic, `langchain-core`, `langchain-openai`, `langchain-text-splitters`, `ragas`, `sentence-transformers` (`multilingual-e5-small` CPU), `llama.cpp` (`Qwen3-4B`/`1.7B` GGUF), `PaddleOCR` 3.7 (`PP-OCRv5` CPU).

**Spec:** `docs/superpowers/specs/2026-11-25-eximbank-local-rag-eval-retrain-design.md`

## Global Constraints

- `OFFLINE_MODE=true` by default: zero outbound connections to non-loopback hosts (`127.0.0.1`, `::1`, `localhost`) during ingest, query, evaluation, tracing, or retraining.
- Hardware memory split for RTX 3050 4.096 MiB VRAM + 16 GB RAM: `PP-OCRv5` and `multilingual-e5-small` run strictly on CPU (`device="cpu"`); GPU VRAM is reserved for single-slot `llama-server` (`--parallel 1`, `--ctx-size 3072`).
- PostgreSQL `docintel_app` role runs with `NOBYPASSRLS`; every new table holding tenant/document data must enable `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
- Zero raw 16-digit NIK, raw OCR text, prompts, or unencrypted PII images written to application logs, external spans, or unencrypted server disk.
- Preserve existing Python compatibility pins (`numpy==1.26.4`, `opencv-python==4.10.0.84`, `torch==2.5.1`, `paddleocr==3.7.0`).

## Review Focus

1. Non-loopback URLs in `LLM_SERVER_URL` or `LANGFUSE_HOST` when `OFFLINE_MODE=true` must fail fast with `LocalInferenceError` / `ValueError` before opening any socket (pinned in Task 1).
2. `rag_feedback` referencing a `confidential` or `sensitive_pii` document must remain invisible to same-tenant callers lacking `confidential:read` / `pii:read_sensitive`, and must be automatically purged when `DELETE /api/v1/documents/{id}` deletes any referenced document (pinned in Task 2).
3. Exporting `ocr_crops` with `redact_pii=true` must exclude `is_sensitive=true` fields rather than pairing masked `************0001` text labels with unmasked pixel crops; `redact_pii=false` must require `dataset:export` + `pii:read_sensitive` + `pii:read_unmasked` (pinned in Task 2).
4. Synchronous `POST /api/v1/eval/ragas` requests with `> 10` samples must reject with HTTP `422`, and access revocations occurring mid-evaluation must abort with HTTP `403` before returning scores (pinned in Task 3).
5. Switching `EMBEDDING_MODEL_PATH` to a fine-tuned checkpoint on an existing database must atomically update active `document_chunks.embedding` vectors and reset `EmbeddingEngine` cache so queries do not compare mismatched vector spaces (pinned in Task 4).

---

### Task 1: Replace Node Vercel AI SDK Bridge with Local LangChain Transport & Loopback Langfuse Hook

**Files:**
- Delete: `app/ai_sdk.py`
- Delete: `inference_bridge/` (`generate.mjs`, `generate.test.mjs`, `package.json`, `package-lock.json`, `node_modules/`)
- Create: `app/langchain_llm.py`
- Modify: `pyproject.toml`
- Modify: `.env.example`
- Modify: `app/config.py`
- Modify: `app/inference.py`
- Modify: `app/routes/search.py`
- Modify: `tests/test_inference.py`

**Interfaces:**
- Consumes: `app.security.NIK_PATTERN`, `app.config.settings`
- Produces:
  - `app.langchain_llm.LocalInferenceError(RuntimeError)`
  - `app.langchain_llm.validate_loopback_url(url: str, *, offline_mode: bool) -> str`
  - `app.langchain_llm.build_local_chat_model(base_url: str, model_name: str, max_tokens: int, timeout_seconds: float, http_client: httpx.Client | None = None) -> ChatOpenAI`
  - `app.langchain_llm.complete_with_langchain(base_url: str, payload: dict[str, Any], timeout_seconds: float) -> str`
  - `Settings.llm_transport: Literal["langchain", "httpx", "ai_sdk"] = "langchain"` (treating `"ai_sdk"` as compatibility alias for `"langchain"`), `Settings.langfuse_enabled: bool = False`, `Settings.langfuse_host: str = "http://127.0.0.1:3000"`

- [ ] **Step 1: Install `langchain-openai` compatible with `.venv` and update `pyproject.toml`**

Ensure `langchain-openai` and `ragas` are declared in `pyproject.toml` without upgrading `torch==2.5.1` or `numpy==1.26.4`.

- [ ] **Step 2: Write failing tests in `tests/test_inference.py` for LangChain loopback transport, non-loopback rejection, `<think>` stripping, and NIK-redacted callback**

```python
def test_langchain_transport_sends_openai_compatible_payload_and_strips_think(monkeypatch: pytest.MonkeyPatch) -> None:
    # Mock httpx.Client injected into build_local_chat_model; assert POST to http://127.0.0.1:8081/v1/chat/completions
    # with chat_template_kwargs={"enable_thinking": False} and response_format={"type": "json_object"}
    ...

def test_non_loopback_llm_or_langfuse_url_rejected_in_offline_mode() -> None:
    with pytest.raises(LocalInferenceError, match="loopback"):
        validate_loopback_url("https://api.openai.com/v1", offline_mode=True)
```

- [ ] **Step 3: Run `pytest tests/test_inference.py -v` to verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_inference.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'app.langchain_llm'`).

- [ ] **Step 4: Implement `app/langchain_llm.py`, update `app/config.py`, `app/inference.py`, `app/routes/search.py`, `.env.example`, and delete `app/ai_sdk.py` + `inference_bridge/`**

Use `httpx.Client(timeout=timeout_seconds, trust_env=False)` inside `ChatOpenAI(base_url=f"{base_url.rstrip('/')}/v1", api_key="local-no-key", ...)` so OS proxy env vars are ignored and `enable_offline_network_guard()` remains honored. When `settings.langfuse_enabled` is `True`, validate `settings.langfuse_host` via `validate_loopback_url` and scrub `NIK_PATTERN` in a custom `BaseCallbackHandler` before recording spans.

- [ ] **Step 5: Run `pytest tests/test_inference.py -v` to verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_inference.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add -A pyproject.toml .env.example app/ inference_bridge/ tests/test_inference.py
git commit -m "feat: replace Node Vercel AI SDK bridge with local LangChain transport"
```

---

### Task 2: Feedback & Retraining Dataset Curation (`0003` Migration, RLS, Cascade Delete, & Export API)

**Files:**
- Create: `migrations/versions/0003_rag_feedback_and_curation.py`
- Create: `app/training_export.py`
- Create: `app/routes/eval_and_training.py`
- Modify: `app/routes/schemas.py`
- Modify: `app/api_reference.py`
- Modify: `app/api.py`
- Modify: `scripts/manage_users.py`
- Modify: `tests/test_swagger_portal.py`
- Create: `tests/test_feedback_and_training_export.py`

**Interfaces:**
- Consumes: `DatabaseManager.principal_session`, `EncryptedFileStore`, `mask_nik`
- Produces:
  - Tables `rag_feedback` and `rag_feedback_documents` (`down_revision = "0002_ingest_access"`, `revision = "0003_feedback_curation"`)
  - Permissions `"eval:run"` and `"dataset:export"` in `scripts/manage_users.py:API_PERMISSIONS`
  - `POST /api/v1/feedback` (`permission="search:query"`, returns `{"feedback_id": str, "sensitivity": str, "verdict": str}`)
  - `POST /api/v1/datasets/export` (`permission="dataset:export"`, body `DatasetExportRequest(format: Literal["ragas_eval", "embedding_triplets", "sft_qwen", "ocr_crops"], redact_pii: bool = True)`, returns `{"format": str, "count": int, "records": list[dict[str, Any]]}`)
  - `app.training_export.export_curated_dataset(db: DatabaseManager, store: EncryptedFileStore, principal: Principal, export_format: str, redact_pii: bool = True) -> list[dict[str, Any]]`

- [ ] **Step 1: Write failing tests in `tests/test_feedback_and_training_export.py`**

Cover:
1. Submitting `approved`/`corrected` feedback snapshots `verified_passages_json` & `rejected_passages_json`, computes max `sensitivity` (`sensitive_pii` > `confidential` > `general`), and blocks unauthorized callers via PostgreSQL RLS.
2. `DELETE /api/v1/documents/{id}` cascades deletion to `rag_feedback` rows referencing that document via `rag_feedback_documents`.
3. `POST /api/v1/datasets/export` exports `ragas_eval`, `embedding_triplets`, and `sft_qwen` with NIKs masked when `redact_pii=True`.
4. `ocr_crops` excludes `is_sensitive=true` fields when `redact_pii=True`, rejects `redact_pii=False` with `403` when caller lacks `pii:read_unmasked`, and returns `crop_png_base64` + unmasked `ground_truth_text` when caller holds `dataset:export` + `pii:read_sensitive` + `pii:read_unmasked`.

- [ ] **Step 2: Run `pytest tests/test_feedback_and_training_export.py -v` to verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_feedback_and_training_export.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement migration `0003_rag_feedback_and_curation.py`, `app/training_export.py`, `app/routes/eval_and_training.py`, and wire OpenAPI metadata**

In `0003_rag_feedback_and_curation.py`, add an `AFTER DELETE ON rag_feedback_documents` trigger (or `DELETE` statement in `documents.py` + `ON DELETE CASCADE`) that deletes any `rag_feedback` row whose linked document was deleted so UU PDP erasure leaves zero orphaned feedback from deleted documents. Enforce `FORCE ROW LEVEL SECURITY` on both tables matching `documents` sensitivity rules.

- [ ] **Step 4: Run `pytest tests/test_feedback_and_training_export.py tests/test_swagger_portal.py -v` to verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_feedback_and_training_export.py tests/test_swagger_portal.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add migrations/versions/0003_rag_feedback_and_curation.py app/ scripts/manage_users.py tests/test_feedback_and_training_export.py tests/test_swagger_portal.py
git commit -m "feat: add RLS-governed RAG feedback and retraining dataset export"
```

---

### Task 3: Offline Ragas Evaluation Module, API Endpoint, & CLI Suite

**Files:**
- Create: `app/evaluation.py`
- Modify: `app/routes/eval_and_training.py`
- Modify: `app/routes/schemas.py`
- Modify: `app/api_reference.py`
- Modify: `scripts/benchmark.py`
- Modify: `tests/test_swagger_portal.py`
- Create: `tests/test_ragas_evaluation.py`

**Interfaces:**
- Consumes: `SearchAndRAGService`, `EmbeddingEngine`, `build_local_chat_model`, `Principal`
- Produces:
  - `app.evaluation.EvalSampleInput(TypedDict)` (`question: str`, `ground_truth: str`, `document_id: str | None`)
  - `app.evaluation.evaluate_rag_samples(rag_service: SearchAndRAGService, principal: Principal, samples: list[EvalSampleInput], *, use_ragas_llm_judge: bool = True) -> dict[str, Any]`
  - `POST /api/v1/eval/ragas` (`permission="eval:run"`, `samples: list[RagasSampleRequest]` with `min_length=1, max_length=10`, post-evaluation permission re-check)
  - CLI suite `python -m scripts.benchmark ragas [--dataset path.jsonl] [--output path.json]`

- [ ] **Step 1: Write failing tests in `tests/test_ragas_evaluation.py`**

Cover:
1. Local LangChain `Embeddings` adapter around `EmbeddingEngine` prefixes `embed_documents` with `"passage: "` and `embed_query` with `"query: "` on CPU with zero network calls.
2. `POST /api/v1/eval/ragas` rejects `> 10` samples with HTTP `422`, rejects callers without `eval:run` with `403`, aborts with `403` if permissions are revoked mid-run, and returns per-sample + aggregate scores (`context_recall`, `context_precision`, `faithfulness`, `answer_relevancy`, `citation_accuracy`, `abstention_accuracy`).
3. Ragas wrapper runs offline against a mocked local OpenAI-compatible judge endpoint without opening external sockets under `enable_offline_network_guard()`.

- [ ] **Step 2: Run `pytest tests/test_ragas_evaluation.py -v` to verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ragas_evaluation.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `app/evaluation.py`, wire `POST /api/v1/eval/ragas`, and add `ragas` suite to `scripts/benchmark.py`**

Wrap `EmbeddingEngine` in a `langchain_core.embeddings.Embeddings` subclass (`LocalE5LangChainEmbeddings`) and bind `ragas.evaluate` (using `LangchainLLMWrapper` + `LangchainEmbeddingsWrapper`, `RunConfig(max_workers=1, timeout=60)` to respect `--parallel 1` on RTX 3050 4 GB). Provide deterministic lexical/embedding fallback metrics (`judge_mode="deterministic_offline"`) when `--no-llm-judge` or `DeterministicTestLLMClient` is active.

- [ ] **Step 4: Run `pytest tests/test_ragas_evaluation.py tests/test_swagger_portal.py -v` to verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ragas_evaluation.py tests/test_swagger_portal.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add app/ scripts/benchmark.py tests/test_ragas_evaluation.py tests/test_swagger_portal.py
git commit -m "feat: integrate offline Ragas evaluation via local LangChain and E5"
```

---

### Task 4: Local Embedding Fine-Tuning & Atomic Live Vector Re-Indexing

**Files:**
- Create: `scripts/finetune_embeddings.py`
- Create: `scripts/reindex_embeddings.py`
- Modify: `app/embeddings.py`
- Create: `tests/test_retrain_and_reindex.py`

**Interfaces:**
- Consumes: `embedding_triplets` JSONL (`query`, `positive`, `negative`), `EmbeddingEngine`, `DatabaseManager`
- Produces:
  - `EmbeddingEngine.reload(model_path: str | None = None) -> EmbeddingEngine`
  - `scripts.finetune_embeddings.finetune_e5_from_triplets(triplets_path: Path, base_model_path: Path, output_dir: Path, *, epochs: int = 1, batch_size: int = 4, learning_rate: float = 2e-5) -> dict[str, Any]`
  - `scripts.reindex_embeddings.reindex_active_chunks(db: DatabaseManager, model_path: Path, *, batch_size: int = 32) -> dict[str, int]`

- [ ] **Step 1: Write failing tests in `tests/test_retrain_and_reindex.py`**

Verify that:
1. `finetune_e5_from_triplets` fine-tunes local `models/multilingual-e5-small` for 1 step on synthetic Eximbank triplets under `enable_offline_network_guard()` and writes a valid `SentenceTransformer` directory with `config.json` + `model.safetensors`.
2. `reindex_active_chunks` recomputes active `document_chunks.embedding` rows in PostgreSQL atomically and reloads `EmbeddingEngine.shared()` to the new checkpoint path.

- [ ] **Step 2: Run `pytest tests/test_retrain_and_reindex.py -v` to verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_retrain_and_reindex.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `EmbeddingEngine.reload`, `scripts/finetune_embeddings.py`, and `scripts/reindex_embeddings.py`**

Use `SentenceTransformer` + `InputExample(texts=[f"query: {q}", f"passage: {pos}", f"passage: {neg}"])` + `losses.MultipleNegativesRankingLoss` on CPU (`target_devices=["cpu"]` by default so GPU running `llama-server` never OOMs). In `reindex_active_chunks`, fetch active `document_chunks` inside a transaction, compute `embed_passages`, update `embedding = CAST(:emb AS vector)` for every row, commit once, and call `EmbeddingEngine.reload(str(model_path))`.

- [ ] **Step 4: Run `pytest tests/test_retrain_and_reindex.py -v` to verify GREEN**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_retrain_and_reindex.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add app/embeddings.py scripts/finetune_embeddings.py scripts/reindex_embeddings.py tests/test_retrain_and_reindex.py
git commit -m "feat: add offline E5 embedding fine-tuning and atomic chunk re-indexing"
```

---

### Task 5: Indonesia Eximbank Use-Case Corpus, `N`-Document Scaling Benchmark, & Documentation

**Files:**
- Create: `app/eximbank_cases.py`
- Modify: `scripts/benchmark.py`
- Modify: `README.md`
- Modify: `docs/panduan-swagger.md`
- Create: `tests/test_eximbank_scale_benchmark.py`

**Interfaces:**
- Consumes: `app.synthetic`, `IngestService`, `IngestWorker`, `SearchAndRAGService`, `evaluate_rag_samples`
- Produces:
  - `app.eximbank_cases.build_eximbank_corpus(doc_count: int, *, scan_ratio: float = 0.25, seed: int = 42) -> EximbankWorkload` (covering UC-1 KYC KTP/KK, UC-2 Export/ISO Certificates, UC-3 Confidential Credit/Compliance SOPs across 2 divisions, and labeled QA + Ragas ground-truth pairs)
  - CLI suite `python -m scripts.benchmark scale --counts 10,25,50 [--scan-ratio 0.0] [--output benchmarks/results/scale.json]` reporting per-`N`: `pages_per_min`, `ingest_p95_ms`, `embed_tokens_total`, `pgvector_bytes`, `sql_lookup_p95_ms`, `hybrid_retrieval_p95_ms`, `recall_at_5`, `peak_rss_mib`, `peak_vram_mib`.

- [ ] **Step 1: Write failing tests in `tests/test_eximbank_scale_benchmark.py`**

Verify `build_eximbank_corpus(12, scan_ratio=0.0)` produces balanced UC-1..UC-3 documents + labeled queries across two workspaces, and running `compare_scale(counts=[6, 12], scan_ratio=0.0)` returns monotonic `pgvector_bytes`, `recall_at_5 >= 0.8`, and zero cross-division canary leaks.

- [ ] **Step 2: Run `pytest tests/test_eximbank_scale_benchmark.py -v` to verify RED**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_eximbank_scale_benchmark.py -v`
Expected: FAIL.

- [ ] **Step 3: Implement `app/eximbank_cases.py`, add `scale` subcommand to `scripts/benchmark.py`, and update `README.md` + `docs/panduan-swagger.md`**

Remove all stale references to Vercel AI SDK / `inference_bridge` from `README.md` and `docs/panduan-swagger.md`; document the Eximbank 4-plane architecture, LangChain + Ragas local workflow, retraining commands (`finetune_embeddings.py` & `reindex_embeddings.py`), and measured `scale` + `ragas` benchmark results.

- [ ] **Step 4: Run full test suite and generate measured `scale` + `ragas` benchmark artifacts**

Run:
```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m scripts.benchmark scale --counts 10,25,50 --scan-ratio 0.0 --output benchmarks/results/eximbank-scale.json
.\.venv\Scripts\python.exe -m scripts.benchmark ragas --output benchmarks/results/eximbank-ragas.json
```
Expected: All pytest tests PASS (`0 failed`), and both JSON benchmark artifacts are generated cleanly under `OFFLINE_MODE=true`.

- [ ] **Step 5: Commit**

```powershell
git add -A
git commit -m "feat: add Eximbank N-document scaling benchmark and update docs"
```
