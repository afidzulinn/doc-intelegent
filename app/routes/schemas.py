"""Request schemas for the public HTTP API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api_reference import DOCUMENT_ID, EVIDENCE_ID, FIELD_ID, USER_ID


class LoginRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"username": "editor-demo", "password": "PASSWORD_AKUN_ANDA"},
    ]})

    username: str = Field(description="Nama akun lokal.")
    password: str = Field(description="Password akun lokal.", json_schema_extra={"format": "password", "writeOnly": True})


class ReviewPatchRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"target_type": "field", "target_id": FIELD_ID, "new_value": "DEMO-001", "reason": "Cocok dengan sumber halaman 1"},
        {"target_type": "doc_type", "target_id": DOCUMENT_ID, "new_value": "sertifikat", "reason": "Sesuai jenis dokumen pada sumber"},
    ]})

    target_type: str = Field(..., pattern="^(field|kk_member|doc_type)$", description="Jenis target yang diverifikasi.")
    target_id: str = Field(description="ID field atau anggota. Untuk doc_type, gunakan ID dokumen.")
    new_value: str = Field(description="Nilai field atau klasifikasi baru. Untuk kk_member, nilai ini hanya memenuhi format request.")
    reason: str = Field(default="Verified against source document", min_length=3, description="Alasan verifikasi.")


class QueryRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"question": "Berapa bulan durasi siklus audit?", "document_id": DOCUMENT_ID},
        {"question": "Apa nomor sertifikat?", "document_id": DOCUMENT_ID},
    ]})

    question: str = Field(..., min_length=2, max_length=1000, description="Pertanyaan pengguna tentang dokumen.")
    document_id: str | None = Field(default=None, description="Batasi pencarian ke satu dokumen.")
    top_k: int = Field(default=4, ge=1, le=10, description="Jumlah kandidat chunk retrieval.")
    retrieval_mode: str = Field(default="hybrid", pattern="^(keyword|dense|hybrid)$", description="Pencarian keyword, vektor, atau gabungan.")
    context_reduction: str = Field(
        default="full", pattern="^(full|scr_medium|scr_minimal)$", description="Strategi pemilihan konteks untuk model lokal.",
    )
    model: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9._-]+\.gguf$",
        description="Nama berkas model LLM di models/llm. Kosong berarti model yang sedang aktif.",
    )


class RevokeAccessRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"user_id": USER_ID, "revoked_permissions": ["docs:edit"]},
    ]})

    user_id: str = Field(description="ID akun pada workspace yang sama.")
    revoked_permissions: list[str] | None = Field(default=None, description="Izin yang dicabut. Null menutup akses akun.")


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {
            "question": "Berapa hari batas remediasi temuan kritikal?",
            "system_answer": "14 hari kerja",
            "verdict": "approved",
            "verified_chunk_ids": [EVIDENCE_ID],
            "rejected_chunk_ids": [],
        },
        {
            "question": "Berapa bulan siklus audit?",
            "system_answer": "6 bulan",
            "verdict": "corrected",
            "corrected_answer": "12 bulan",
            "verified_chunk_ids": [EVIDENCE_ID],
            "notes": "Jawaban sistem mengutip paragraf yang salah",
        },
    ]})

    question: str = Field(..., min_length=2, max_length=1000, description="Pertanyaan yang diajukan ke RAG.")
    system_answer: str | None = Field(default=None, max_length=4000, description="Jawaban yang diberikan sistem.")
    verdict: Literal["approved", "corrected", "rejected"] = Field(description="Penilaian reviewer atas jawaban.")
    corrected_answer: str | None = Field(default=None, max_length=4000, description="Wajib bila verdict corrected.")
    verified_chunk_ids: list[str] = Field(
        default_factory=list, max_length=20, description="evidence_id chunk yang benar-benar mendukung jawaban.",
    )
    rejected_chunk_ids: list[str] = Field(
        default_factory=list, max_length=20, description="evidence_id chunk pengecoh (hard negative).",
    )
    notes: str | None = Field(default=None, max_length=1000, description="Catatan reviewer.")

    @model_validator(mode="after")
    def _check_consistency(self) -> "FeedbackRequest":
        if self.verdict == "corrected" and not (self.corrected_answer or "").strip():
            raise ValueError("corrected_answer wajib diisi untuk verdict corrected")
        if self.verdict in ("approved", "corrected") and not self.verified_chunk_ids:
            raise ValueError("verified_chunk_ids wajib diisi untuk verdict approved/corrected")
        if not self.verified_chunk_ids and not self.rejected_chunk_ids:
            raise ValueError("Minimal satu chunk bukti diperlukan")
        if set(self.verified_chunk_ids) & set(self.rejected_chunk_ids):
            raise ValueError("Chunk yang sama tidak boleh berada di verified dan rejected")
        return self


class RagasSampleRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000, description="Pertanyaan uji.")
    ground_truth: str | None = Field(
        default=None, max_length=4000, description="Jawaban acuan. Kosongkan bila sistem diharapkan menjawab bukti_tidak_cukup.",
    )
    document_id: str | None = Field(default=None, description="Dokumen sumber yang diharapkan dikutip.")


class RagasEvalRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {
            "samples": [
                {"question": "Berapa bulan siklus audit?", "ground_truth": "12 bulan", "document_id": DOCUMENT_ID},
                {"question": "Siapa gubernur Sulawesi pada tahun 2073?", "ground_truth": None},
            ],
            "use_llm_judge": True,
        },
    ]})

    samples: list[RagasSampleRequest] = Field(
        ..., min_length=1, max_length=10, description="Maksimal 10 sampel per request; batch besar lewat CLI.",
    )
    use_llm_judge: bool = Field(
        default=True, description="Gunakan Qwen3 lokal sebagai juri Ragas. False memakai metrik deterministik offline.",
    )
    top_k: int = Field(default=4, ge=1, le=10, description="Jumlah chunk yang diambil per pertanyaan.")


class DatasetExportRequest(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"format": "ragas_eval", "redact_pii": True},
        {"format": "embedding_triplets", "redact_pii": True},
    ]})

    format: Literal["ragas_eval", "embedding_triplets", "sft_qwen", "ocr_crops"] = Field(
        description="Jenis dataset kurasi yang diekspor.",
    )
    redact_pii: bool = Field(
        default=True,
        description="Samarkan NIK. Untuk ocr_crops, crop PII dikecualikan. False memerlukan pii:read_sensitive + pii:read_unmasked.",
    )


class EvalCompareSample(BaseModel):
    key: str | None = None
    category: str | None = None
    question: str = Field(..., min_length=2, max_length=1000)
    ground_truth: str | None = Field(default=None, max_length=4000)
    document_id: str | None = None
    expected_page: int | None = None


class EvalCompareRequest(BaseModel):
    mode: Literal["isolated_model", "end_to_end"] = Field(default="isolated_model")
    preset_suite: Literal["exim-demo", "bench-a"] = Field(default="exim-demo")
    models: list[str] = Field(
        default_factory=lambda: ["Qwen3-1.7B-Q4_K_M.gguf", "Qwen3-4B-Q4_K_M.gguf"],
        min_length=1,
        max_length=4,
    )
    retrieval_mode: Literal["keyword", "dense", "hybrid"] = Field(default="hybrid")
    compare_retrieval_modes: list[Literal["keyword", "dense", "hybrid"]] | None = Field(default=None)
    context_reduction: Literal["full", "scr_medium", "scr_minimal"] = Field(default="full")
    compare_context_modes: list[Literal["full", "scr_medium", "scr_minimal"]] | None = Field(default=None)
    top_k: int = Field(default=5, ge=1, le=10)
    auto_spawn_gpu: bool = Field(default=False)
    samples: list[EvalCompareSample] | None = Field(default=None, max_length=8)


class ManualGradePatchRequest(BaseModel):
    sample_index: int = Field(..., ge=0)
    configuration_id: str = Field(..., min_length=1)
    answer_correct: bool | None = None
    citation_supported: bool | None = None
    abstention_correct: bool | None = None
    notes: str | None = Field(default=None, max_length=1000)
