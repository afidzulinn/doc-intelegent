"""Tests for Task 2: LlamaServerManager GPU lock, DATA DEMO seeder, isolated vs end-to-end eval, and manual grading."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.api import create_app
from app.db import DatabaseManager
from app.demo_seeds import seed_demo_environment
from app.evidence import EvidenceBlock
from app.inference import DeterministicTestLLMClient, LLMGenerationOutput
from app.llama_manager import LlamaServerManager
from app.security import EncryptedFileStore


class RecordingModelClient:
    """Captures exact context block IDs passed to each model to verify isolated_model parity."""

    def __init__(self, tag: str, seen_log: list[tuple[str, list[str]]]) -> None:
        self.tag = tag
        self.seen_log = seen_log
        self._inner = DeterministicTestLLMClient()

    def generate_grounded(self, question: str, context_blocks: list[EvidenceBlock]) -> LLMGenerationOutput:
        self.seen_log.append((self.tag, [b["evidence_id"] for b in context_blocks]))
        out = self._inner.generate_grounded(question, context_blocks)
        return out


def test_eval_rbac_isolated_vs_e2e_manual_grade_and_gpu_lock(pg_db: DatabaseManager, tmp_path: Path) -> None:
    store = EncryptedFileStore(tmp_path / "priv_eval")
    seeded = seed_demo_environment(pg_db, store, include_ocr_demo=False)
    assert "klien-demo" in seeded["accounts"]
    assert "evaluator-admin" in seeded["accounts"]
    assert len(seeded["demo_documents"]) >= 4

    seen_contexts: list[tuple[str, list[str]]] = []

    def fake_model_resolver(model_name: str, auto_spawn: bool) -> tuple[Any | None, dict[str, Any]]:
        if model_name == "Qwen3-Unmounted-Test.gguf" and not auto_spawn:
            return None, {"model": model_name, "status_label": "BELUM DIUJI", "startup_ms": None, "swapped": False}
        return (
            RecordingModelClient(model_name, seen_contexts),
            {"model": model_name, "status_label": "TERUKUR", "startup_ms": 125.0, "swapped": True},
        )

    mgr = LlamaServerManager(client_resolver=fake_model_resolver)
    app = create_app(db=pg_db, store=store, llm_client=DeterministicTestLLMClient())
    app.state.llama_manager = mgr
    client = TestClient(app)

    tok_client = client.post(
        "/api/v1/auth/login",
        json={"username": "klien-demo", "password": seeded["default_password"]},
    ).json()["access_token"]
    tok_eval = client.post(
        "/api/v1/auth/login",
        json={"username": "evaluator-admin", "password": seeded["default_password"]},
    ).json()["access_token"]

    # 1. Client role is blocked (403) from presets, compare, and runs
    assert client.get("/api/v1/eval/presets", headers={"Authorization": f"Bearer {tok_client}"}).status_code == 403
    assert client.get("/api/v1/eval/runs", headers={"Authorization": f"Bearer {tok_client}"}).status_code == 403
    assert (
        client.post(
            "/api/v1/eval/compare",
            json={"mode": "isolated_model", "preset_suite": "exim-demo", "models": ["Qwen3-1.7B-Q4_K_M.gguf"]},
            headers={"Authorization": f"Bearer {tok_client}"},
        ).status_code
        == 403
    )

    # 2. Evaluator gets presets for both exim-demo and bench-a CLI suites, while client never sees bench-a docs
    presets_resp = client.get("/api/v1/eval/presets", headers={"Authorization": f"Bearer {tok_eval}"})
    assert presets_resp.status_code == 200
    suites = presets_resp.json()["suites"]
    assert "exim-demo" in suites and "bench-a" in suites
    exim_questions = suites["exim-demo"]["questions"]
    assert len(exim_questions) >= 4

    client_docs = client.get("/api/v1/documents", headers={"Authorization": f"Bearer {tok_client}"}).json()["documents"]
    assert all("ARSIP-MERAH" not in d["filename"] for d in client_docs)

    # 3. Isolated model mode supplies 100% identical evidence chunks to 1.7B and 4B sequentially
    sample_subset = exim_questions[:2]
    comp_iso = client.post(
        "/api/v1/eval/compare",
        json={
            "mode": "isolated_model",
            "preset_suite": "exim-demo",
            "models": ["Qwen3-1.7B-Q4_K_M.gguf", "Qwen3-4B-Q4_K_M.gguf", "Qwen3-Unmounted-Test.gguf"],
            "retrieval_mode": "hybrid",
            "context_reduction": "full",
            "auto_spawn_gpu": False,
            "samples": sample_subset,
        },
        headers={"Authorization": f"Bearer {tok_eval}"},
    )
    assert comp_iso.status_code == 200
    iso_data = comp_iso.json()
    assert iso_data["run_id"]
    assert len(iso_data["configurations"]) == 3
    unmounted_cfg = next(c for c in iso_data["configurations"] if c["model"] == "Qwen3-Unmounted-Test.gguf")
    assert unmounted_cfg["status_label"] == "BELUM DIUJI"

    # First question's evidence block IDs must match identically across 1.7B and 4B
    c_17b = [ids for tag, ids in seen_contexts if tag == "Qwen3-1.7B-Q4_K_M.gguf"]
    c_4b = [ids for tag, ids in seen_contexts if tag == "Qwen3-4B-Q4_K_M.gguf"]
    assert c_17b and c_17b == c_4b

    # 4. Manual grading persists under RLS
    first_cfg_id = iso_data["configurations"][0]["configuration_id"]
    grade_resp = client.patch(
        f"/api/v1/eval/runs/{iso_data['run_id']}/manual-grade",
        json={
            "sample_index": 0,
            "configuration_id": first_cfg_id,
            "answer_correct": True,
            "citation_supported": True,
            "abstention_correct": None,
            "notes": "Sesuai klausul L/C halaman 1",
        },
        headers={"Authorization": f"Bearer {tok_eval}"},
    )
    assert grade_resp.status_code == 200
    runs_list = client.get("/api/v1/eval/runs", headers={"Authorization": f"Bearer {tok_eval}"}).json()["runs"]
    saved_run = next(r for r in runs_list if r["run_id"] == iso_data["run_id"])
    graded_item = saved_run["items"][0]["outputs"][first_cfg_id]["manual_grade"]
    assert graded_item["answer_correct"] is True
    assert graded_item["citation_supported"] is True

    # 5. End-to-end mode compares two retrieval + context configurations
    comp_e2e = client.post(
        "/api/v1/eval/compare",
        json={
            "mode": "end_to_end",
            "preset_suite": "exim-demo",
            "models": ["Qwen3-4B-Q4_K_M.gguf"],
            "retrieval_mode": "hybrid",
            "compare_retrieval_modes": ["keyword", "hybrid"],
            "context_reduction": "scr_medium",
            "samples": sample_subset[:1],
        },
        headers={"Authorization": f"Bearer {tok_eval}"},
    )
    assert comp_e2e.status_code == 200
    assert len(comp_e2e.json()["configurations"]) == 2

    # 6. Exclusive 4 GB GPU swap lock rejects concurrent /chat cleanly with HTTP 503
    with mgr.exclusive_eval_lock():
        busy_resp = client.post(
            "/api/v1/query",
            json={"question": "Apa batas SLA pemeriksaan L/C?"},
            headers={"Authorization": f"Bearer {tok_client}"},
        )
        assert busy_resp.status_code == 503
