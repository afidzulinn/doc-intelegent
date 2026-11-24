"""Orchestrate structured lookup, evidence selection, inference, and citations."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Any

from app.config import settings
from app.db import DatabaseManager
from app.embeddings import EmbeddingEngine as EmbeddingEngine
from app.evidence import (
    RetrievedChunk as RetrievedChunk,
    answer_supported_by_evidence,
    apply_context_reduction as apply_context_reduction,
    content_tokens,
)
from app.inference import (
    DeterministicTestLLMClient as DeterministicTestLLMClient,
    LlamaCppServerClient as LlamaCppServerClient,
    LLMClientProtocol as LLMClientProtocol,
    LLMGenerationOutput as LLMGenerationOutput,
)
from app.retrieval import lookup_verified_fields, retrieve_chunks as retrieve_document_chunks
from app.security import Principal, enable_offline_network_guard, mask_nik


def detect_structured_field_intent(question: str) -> str | None:
    q = question.lower()
    if any(p in q for p in ("nomor sertifikat", "no sertifikat", "no. sertifikat")):
        return "nomor_sertifikat"
    if any(p in q for p in ("penerbit sertifikat", "siapa penerbit", "diterbitkan oleh siapa")):
        return "penerbit"
    if "jenis sertifikat" in q:
        return "jenis_sertifikat"
    if "tanggal terbit" in q and "sertifikat" in q:
        return "tanggal_terbit"
    if any(p in q for p in ("berapa nik", "nomor nik", "nik pada ktp")):
        return "nik"
    return None


class SearchAndRAGService:
    """Executes RLS-enforced structured field lookups and hybrid keyword + exact vector RAG."""

    def __init__(
        self,
        db: DatabaseManager,
        llm_client: LLMClientProtocol | None = None,
        embedder: EmbeddingEngine | None = None,
    ) -> None:
        self.db = db
        self.llm_client = llm_client or LlamaCppServerClient()
        self.embedder = embedder or EmbeddingEngine.shared()

    def structured_lookup(
        self,
        principal: Principal,
        field_name: str,
        document_id: str | None = None,
    ) -> dict[str, Any]:
        rows = lookup_verified_fields(self.db, principal, field_name, document_id)

        if not rows:
            return {
                "mode": "structured_lookup",
                "status": "bukti_tidak_cukup",
                "answer": None,
                "document_options": [],
                "citations": [],
            }

        if len(rows) > 1 and not document_id:
            return {
                "mode": "structured_lookup",
                "status": "pilihan_dokumen",
                "answer": None,
                "message": "Beberapa dokumen cocok dengan permintaan Anda. Pilih salah satu document_id.",
                "document_options": [
                    {
                        "document_id": r.document_id,
                        "filename": r.filename,
                        "doc_type": r.doc_type,
                    }
                    for r in rows
                ],
                "citations": [],
            }

        chosen = rows[0]
        val = chosen.field_value
        if chosen.field_name == "nik":
            val = mask_nik(val, allow_unmasked=principal.allow_unmasked_nik)

        self.db.record_audit_event(
            actor_id=principal.user_id,
            action="query.structured_lookup",
            tenant_id=principal.tenant_id,
            document_id=chosen.document_id,
            metadata={"field_name": field_name},
        )
        return {
            "mode": "structured_lookup",
            "status": "ok",
            "field_name": chosen.field_name,
            "field_status": chosen.status,
            "answer": val,
            "document_options": [],
            "citations": [
                {
                    "evidence_id": chosen.field_id,
                    "document_id": chosen.document_id,
                    "filename": chosen.filename,
                    "page_num": chosen.page_num,
                    "bbox": chosen.bbox_json,
                }
            ],
        }

    def retrieve_chunks(
        self,
        principal: Principal,
        question: str,
        top_k: int = 5,
        document_id: str | None = None,
        retrieval_mode: str = "hybrid",  # 'keyword' | 'dense' | 'hybrid'
        force_exact_scan: bool = True,
    ) -> list[RetrievedChunk]:
        return retrieve_document_chunks(
            self.db, self.embedder, principal, question, top_k, document_id, retrieval_mode, force_exact_scan,
        )

    def answer_question(
        self,
        principal: Principal,
        question: str,
        document_id: str | None = None,
        top_k: int = 4,
        retrieval_mode: str = "hybrid",
        context_reduction: str = "full",
    ) -> dict[str, Any]:
        with enable_offline_network_guard() if settings.offline_mode else nullcontext():
            field_intent = detect_structured_field_intent(question)
            if field_intent is not None:
                return self.structured_lookup(principal, field_intent, document_id=document_id)

            retrieved = self.retrieve_chunks(
                principal=principal,
                question=question,
                top_k=top_k,
                document_id=document_id,
                retrieval_mode=retrieval_mode,
            )

            return self._answer_with_evidence(principal, question, retrieved, context_reduction)

    def _answer_with_evidence(
        self,
        principal: Principal,
        question: str,
        retrieved: list[RetrievedChunk],
        context_reduction: str,
    ) -> dict[str, Any]:
        # Relevance gate: reject clearly unrelated queries before or after generation
        q_terms = content_tokens(question)
        has_lexical_hit = any(len(q_terms & content_tokens(c.content)) >= 1 for c in retrieved)
        top_dense = max((c.dense_score for c in retrieved), default=0.0)
        if not retrieved or (not has_lexical_hit and top_dense < 0.80):
            return {
                "mode": "rag",
                "status": "bukti_tidak_cukup",
                "answer": None,
                "citations": [],
                "retrieved_count": len(retrieved),
            }

        context_blocks = apply_context_reduction(retrieved, question, mode=context_reduction)
        gen = self.llm_client.generate_grounded(question, context_blocks)

        context_by_id = {block["evidence_id"]: block for block in context_blocks}
        cited_ids = set(gen.evidence_ids)
        valid_cited = [c for c in retrieved if c.evidence_id in cited_ids]
        cited_text = [context_by_id[c.evidence_id]["content"] for c in valid_cited if c.evidence_id in context_by_id]

        if (
            gen.status != "ok"
            or not cited_ids <= context_by_id.keys()
            or not answer_supported_by_evidence(gen.answer, cited_text)
        ):
            return {
                "mode": "rag",
                "status": "bukti_tidak_cukup",
                "answer": None,
                "citations": [],
                "retrieved_count": len(retrieved),
                "llm_latency_ms": gen.latency_ms,
            }

        for cited_doc_id in {c.document_id for c in valid_cited}:
            self.db.record_audit_event(
                actor_id=principal.user_id,
                action="query.rag_citation",
                tenant_id=principal.tenant_id,
                document_id=cited_doc_id,
                metadata={"page_nums": sorted({c.page_num for c in valid_cited if c.document_id == cited_doc_id})},
            )

        return {
            "mode": "rag",
            "status": "ok",
            "answer": gen.answer,
            "citations": [
                {
                    "evidence_id": c.evidence_id,
                    "document_id": c.document_id,
                    "filename": c.filename,
                    "page_num": c.page_num,
                    "section_title": c.section_title,
                    "bbox": c.bbox,
                    "excerpt": c.content[:240],
                }
                for c in valid_cited
            ],
            "retrieved_count": len(retrieved),
            "llm_latency_ms": gen.latency_ms,
            "prompt_tokens_est": gen.prompt_tokens_est,
        }
