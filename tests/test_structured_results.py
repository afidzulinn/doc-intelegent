"""Offline synthetic contract tests. No private data or dependence on a model installation."""
import json

import numpy as np
import pytest
from sqlalchemy import text

from app.config import settings
from app.extractors import ClassificationResult, KKMemberCandidate
from app.ingest_pipeline import ExtractedVersion, publish_version
from app.ocr import OCRWord, PageInspectionResult
from app.structured.evidence import labelled, locate
from app.structured.planner import apply_plan, plan_pages
from app.structured.qwen import InvalidResponse, decode, output_keys
from app.structured.v1 import COLUMNS, MEMBER_COLUMNS
from app.workflow.actions import dispatch
from app.workflow.manager import Outcome
from test_local_workflow import enter, upload, workspace  # noqa: F401


def example():
    words = [OCRWord(w, [i * 70 + 1, 10, i * 70 + 61, 25], .91)
             for i, w in enumerate(("Departemen:", "Operasi", "Perihal:", "Inventaris"))]
    return PageInspectionResult(1, "paddleocr_ppocrv5", 0, words=words, full_text="Departemen: Operasi\nPerihal: Inventaris",
                                page_size=(340, 140), rendered_image=np.zeros((140, 340, 3), dtype=np.uint8))


def test_qwen_output_is_grounded_and_fails_closed(monkeypatch, tmp_path):
    from app.security import EncryptedFileStore
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    page = example()
    suggestions = [("departemen", "Operasi"), ("perihal", "Karangan"), ("wrong", "Inventaris")]
    plan = plan_pages([page], settings, lambda: False, lambda *_: suggestions)
    doc = ExtractedVersion(ClassificationResult("dokumen_umum", "confidential", .5), {}, [], "ready", {1: "dokumen_umum"})
    apply_plan(plan, doc, [page], EncryptedFileStore(tmp_path / "vault"), "synthetic")
    assert set(doc.fields) == {"departemen"} and plan.rejected == 2 and plan.added == 1
    assert plan.report(True)["qwen_added"] == 1
    value, crop = doc.fields["departemen"]
    assert crop and value.bbox == page.words[1].bbox and value.confidence == .91
    assert value.status == "perlu_verifikasi" and doc.status == "needs_review"
    assert "Operasi" not in json.dumps(plan.report(True))
    assert "nik" not in output_keys("ktp") and "anggota.nik" not in output_keys("kk")
    page.words.append(page.words[1])
    assert locate(page, "Operasi") is None
    assert locate(page, "Oper") is None
    assert not plan_pages([page], settings, lambda: True).calls


def test_qwen_timeout_blocks_followup_calls_and_invalid_json_is_rejected(monkeypatch):
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)

    def unavailable(*_):
        raise TimeoutError

    plan = plan_pages([example(), example()], settings, lambda: False, unavailable)
    assert [x["state"] for x in plan.calls] == ["timeout", "skipped"]
    for content in ('{"fields":[],"fields":[]}', '{"fields":[{"field":"nik","value":"anything"}]}',
                    '{"fields":[],"sql":"blocked"}', '{"fields":[{"field":"nama","value":123}]}'):
        with pytest.raises(InvalidResponse):
            decode({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}, ["nama"])


def test_kk_header_preserves_leading_zero_and_no_blind_guess():
    identifier = "00" * 8
    page = example()
    page.full_text = "No. " + identifier
    page.words = [OCRWord("No.", [1, 1, 10, 10]), OCRWord(identifier, [12, 1, 64, 10])]
    assert labelled(page, "kk")["nomor_kk"].value == identifier
    page.full_text = page.full_text[:-1] + "O"
    assert "nomor_kk" not in labelled(page, "kk")


def test_all_contracts_match_postgres_and_rule_metadata(workspace, pg_db):
    client, _ = workspace
    enter(client)
    for kind, columns in COLUMNS.items():
        payload = client.get("/api/v1/workflow/rules/" + kind).json()["mapping"]
        assert tuple(payload["columns"]) == columns
        with pg_db.app_session("operator", "local") as session:
            assert set(columns) <= set(session.execute(text(f"SELECT * FROM hasil_{kind} LIMIT 0")).keys())
            if kind == "kk":
                assert set(MEMBER_COLUMNS) <= set(session.execute(text("SELECT * FROM hasil_kk_anggota LIMIT 0")).keys())
    assert client.get("/api/v1/workflow/rules/unrecognized").json()["mapping"] is None


def test_family_head_occurs_in_header_and_member_table():
    page = example()
    page.full_text = "Nama Kepala Keluarga : SUBJEK\nAnggota SUBJEK"
    page.words = [OCRWord("Nama Kepala Keluarga :", [1, 1, 150, 18]), OCRWord("SUBJEK", [160, 1, 220, 18]),
                  OCRWord("Anggota", [1, 40, 100, 58]), OCRWord("SUBJEK", [110, 40, 160, 58])]
    assert locate(page, "SUBJEK") is None
    assert labelled(page, "kk")["nama_kepala_keluarga"].box == [160, 1, 220, 18]


def test_row_assignment_rejects_ambiguous_repeated_or_unanchored_values(tmp_path):
    from app.security import EncryptedFileStore
    from app.structured.evidence import Evidence
    from app.structured.planner import Plan
    rows = [(KKMemberCandidate(i, None, None, None, None, None, None, None, None, None,
                               True, "ditemukan", .9, 1, bbox=[0, i*20, 300, i*20+24]), None) for i in (1, 2)]
    doc = ExtractedVersion(ClassificationResult("kk", "sensitive_pii", .9), {}, rows, "ready", {1: "kk"})
    plan = Plan()
    for y in (24, 40, 101):
        plan.proposals.append(("kk", "anggota.pendidikan", Evidence(1, "test", [1, y, 30, y+3], .9), "qwen-vl"))
    apply_plan(plan, doc, [example()], EncryptedFileStore(tmp_path / "vault"), "synthetic")
    assert plan.added == 1 and plan.rejected == 2
    assert rows[0][0].pendidikan == "test" and rows[0][0].status == "perlu_verifikasi"
    assert rows[1][0].pendidikan is None and rows[1][0].status == "ditemukan"


def test_mandatory_review_and_source_verification(workspace, monkeypatch, pg_db):
    from app.structured import planner
    monkeypatch.setattr(settings, "qwen_vl_enabled", True)
    monkeypatch.setattr(planner, "select_fields", lambda *_: [("departemen", "Operasi")])
    client, worker = workspace
    enter(client)
    rule = client.put("/api/v1/workflow/rules/dokumen_umum", json={"manual": False})
    assert rule.json()["policy"]["manual"]
    doc, vid = upload(client, worker)
    path = doc + "/structured/" + vid
    assert client.get(path).status_code == 409
    assert client.get(doc + "/export").status_code == 409
    run = client.get(doc + "/workflow").json()["run"]
    assert run["resolution"] == "pending" and run["structured"]["added"] == 1
    approve = doc + "/workflow/" + vid + "/approve"
    assert client.post(approve).status_code == 409
    field = next(x for x in client.get(doc).json()["fields"] if x["field_name"] == "departemen")
    body = {"target_type": "field", "target_id": field["id"], "new_value": "Operasi", "reason": "checked"}
    assert client.patch(doc + "/review", json=body).status_code == 200
    assert client.post(approve).status_code == 200
    assert client.get(doc + "/structured/stale").status_code == 409
    response = client.get(path)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    record = response.json()["record"]
    assert record["departemen"] == "Operasi" and record["total"] is None
    assert record["field_status"]["total"] == "tidak_ditemukan"
    for tenant, unmasked in (("local", False), ("other", True)):
        with pg_db.app_session("operator", tenant, True, True, allow_unmasked=unmasked) as s:
            assert s.scalar(text("SELECT count(*) FROM hasil_dokumen_umum")) == 0
    assert client.patch(doc + "/review", json=body).status_code == 200
    assert client.get(path).status_code == 409


def test_kk_members_have_distinct_rows_and_correction_revokes_approval(workspace, pg_db):
    client, worker = workspace
    enter(client)
    doc, vid = upload(client, worker)
    did = doc.rsplit("/", 1)[-1]
    rows = [
        (KKMemberCandidate(i, "synthetic", "00" * 3 + "010101" + str(i).zfill(4), None, None, "2001-01-01",
                           None, None, None, None, True, "ditemukan", .95, 1, nama_ibu="test"), None)
        for i in (1, 2)
    ]
    data = ExtractedVersion(ClassificationResult("kk", "sensitive_pii", 1), {}, rows, "needs_review", {1: "kk"})
    with pg_db.app_session("worker", "local", True, True, True) as s:
        s.execute(text("DELETE FROM workflow_runs WHERE version_id=:vid"), {"vid": vid})
        publish_version(s, did, vid, "local", data)
        summary = {"kind": "kk", "queue": "local", "team": None, "rule_revision": 0, "reasons": ["manual"]}
        dispatch(s, "local", did, vid, Outcome(data, None, summary, 0))
    approve = doc + "/workflow/" + vid + "/approve"
    path = doc + "/structured/" + vid
    assert client.post(approve).status_code == 200
    records = client.get(path).json()["members"]
    assert [r["row_index"] for r in records] == [1, 2]
    assert all(r["nama_ibu"] == "test" and r["nik"].startswith("00") for r in records)
    member_id = client.get(doc).json()["kk_members"][0]["id"]
    url = doc + "/workflow/" + vid + "/members/" + member_id
    assert client.patch(url, json={"column": "nik", "value": None}).status_code == 422
    assert client.patch(url, json={"column": "nama_ibu", "value": None}).status_code == 200
    assert client.get(path).status_code == 409 and client.post(approve).status_code == 409
    members = client.get(doc).json()["kk_members"]
    assert members[0]["member_fields"]["nama_ibu"] is None
    assert members[1]["member_fields"]["nama_ibu"] == "test"
    assert members[0]["status"] == "perlu_verifikasi" and members[1]["status"] == "ditemukan"
    review = {"target_type": "kk_member", "target_id": member_id, "new_value": rows[0][0].nik, "reason": "checked"}
    assert client.patch(doc + "/review", json=review).status_code == 200
    assert client.post(approve).status_code == 200
    updated = client.get(path).json()["members"]
    assert updated[0]["field_status"]["nama_ibu"] == "tidak_ditemukan"
    assert updated[1]["nama_ibu"] == "test"
