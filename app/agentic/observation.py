"""Project private worker inputs to safe observations and evaluate mandatory gates."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import math

from app.agentic.contracts import Code, PageObservation
from app.agentic.language import detect_language
from app.agentic.normalization import ProtectedCandidate, canonical_fields
from app.canonical.builder import build_canonical_page
from app.extractors import ExtractedFieldCandidate, is_valid_indonesian_nik_format, nik_matches_birthdate
from app.ingest_pipeline import ExtractedVersion
from app.ocr import PageInspectionResult
from app.ocr_engines import active_engine
from app.readers.dynamic import OPEN_PREFIXES
from app.structured.v2 import ALL_REQUIRED as REQUIRED


def valid_box(page: PageInspectionResult, box: list[float] | None) -> bool:
    if not box or len(box) != 4 or not all(map(math.isfinite, box)):
        return False
    width, height = page.page_size or (0, 0)
    return 0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height


def nik_problem(value: str | None, birthday: str | None) -> Code | None:
    if not value or len(value) != 16 or not value.isascii() or not is_valid_indonesian_nik_format(value):
        return "invalid_nik"
    day = int(value[6:8])
    try:
        # Use a leap year to reject impossible day/month combinations without inferring a century.
        date(2000, int(value[8:10]), day - 40 if day > 40 else day)
    except ValueError:
        return "invalid_nik"
    try:
        if birthday and not nik_matches_birthdate(value, date.fromisoformat(birthday).isoformat()):
            return "date_mismatch"
    except ValueError:
        return "date_mismatch"
    return None


@dataclass(repr=False)
class Workspace:
    """Private per-run values. LangGraph sees none of this object."""

    document: ExtractedVersion
    pages: dict[int, PageInspectionResult]
    observations: tuple[PageObservation, ...] = ()
    candidates: list[ProtectedCandidate] = field(default_factory=list)
    best: ProtectedCandidate | None = None
    conflict: bool = False

    def get(self, name: str) -> ExtractedFieldCandidate | None:
        return self.document.fields[name][0] if name in self.document.fields else None

    @property
    def birthday(self) -> str | None:
        birthday, nik = self.get("tanggal_lahir"), self.get("nik")
        if birthday and nik and birthday.page_num == nik.page_num:
            return birthday.field_value
        return None

    def observe(self) -> tuple[PageObservation, ...]:
        if self.observations:
            return self.observations
        observations = []
        for num, page in sorted(self.pages.items()):
            native = page.extraction_method == "digital_text"
            missing = page.extraction_method == "unavailable"
            engine = "unavailable" if missing else "pdf_text_layer" if native else active_engine().key
            canonical = build_canonical_page(page, ocr_engine=engine)
            self.candidates.extend(canonical_fields(canonical))
            metrics = page.quality_metrics or {}
            problems = []
            if missing:
                problems.append("model_missing")
            if page.low_resolution:
                problems.append("low_resolution")
            if metrics.get("needs_clahe"):
                problems.append("low_contrast")
            if metrics.get("is_blank") or not page.words:
                problems.append("blank")
            prior = sum(item.region_reads for item, _ in self.document.fields.values() if item.page_num == num)
            observations.append(PageObservation(
                baseline_region_reads=prior,
                page=num, page_type="unreadable" if missing else "digital" if native else "scan",
                document_type=self.document.page_types.get(num, "unrecognized"), engine=engine,
                language=detect_language(page.full_text), native_quality=page.text_quality_score,
                width=canonical.width or None, height=canonical.height or None, words=len(page.words),
                contrast=metrics.get("contrast_p95_p05"), blur=metrics.get("blur_laplacian"),
                ink_ratio=metrics.get("ink_ratio"), orientation=page.rotation_deg, skew=page.skew_deg,
                perspective_corrected=page.perspective_corrected, tables=len(canonical.tables),
                processing_ms=page.processing_ms, problems=tuple(problems),
            ))
        self.observations = tuple(observations)
        return self.observations

    def counts(self) -> tuple[int, int]:
        valid = missing = 0
        for fc, _ in self.document.fields.values():
            if fc.identifier_inferred or fc.identifier_conflict or (
                fc.field_name == "nik" and nik_problem(fc.field_value, self.birthday)
            ):
                missing += 1
            elif fc.field_value and fc.status == "ditemukan":
                valid += 1
            elif fc.status == "perlu_verifikasi" or fc.field_name in REQUIRED.get(self.document.classification.doc_type, ()):
                missing += 1
        for row, _ in self.document.members:
            if row.row_valid and not row.identifier_inferred and row.status == "ditemukan":
                valid += 1
            else:
                missing += 1
        return valid, missing

    def diagnose(self) -> tuple[Code, ...]:
        doc = self.document
        kind = doc.classification.doc_type
        failures: list[Code] = []
        if not self.pages:
            failures.append("no_pages")
        if doc.status != "ready":
            failures.append("baseline_review")
        if any("model_missing" in p.problems for p in self.observations):
            failures.append("model_missing")
        if any("blank" in p.problems for p in self.observations):
            failures.append("blank")
        types = set(doc.page_types.values()) | {kind}
        if types - {*REQUIRED, "kk", "dokumen_umum", "dilewati"}:
            failures.append("unsupported_schema")
        if kind == "dokumen_umum":
            # Open fields alone (lain.*, tabel.*) are read by heuristics: a person checks such a document.
            if not any(not name.startswith(OPEN_PREFIXES) for name in doc.fields):
                failures.append("missing_evidence")
            for item, _ in doc.fields.values():
                if item.status == "perlu_verifikasi":
                    failures.append("unverified_candidate")
                if item.page_num not in self.pages or not valid_box(self.pages[item.page_num], item.bbox):
                    failures.append("missing_evidence")
        if list(doc.page_types.values()).count("ktp") > 1:
            failures.append("multiple_identities")
        for target in types:
            for name in REQUIRED.get(target, ()):
                item = self.get(name)
                if not item or not item.field_value:
                    failures.append("required_missing")
                if not item or item.page_num not in self.pages or not valid_box(self.pages[item.page_num], item.bbox):
                    failures.append("missing_evidence")
                if item and item.status != "ditemukan":
                    failures.append("baseline_review")
        if "kk" in types and (
            not doc.members or len({row.nik for row, _ in doc.members}) != len(doc.members)
            or any(row.identifier_inferred or not row.row_valid or row.status != "ditemukan" or not row.nama_lengkap or
                   not row.tanggal_lahir or row.page_num not in self.pages or
                   not valid_box(self.pages[row.page_num], row.bbox) or nik_problem(row.nik, row.tanggal_lahir)
                   for row, _ in doc.members)
        ):
            failures.append("invalid_row")
        nik = self.get("nik")
        if nik and (problem := nik_problem(nik.field_value, self.birthday)):
            failures.append(problem)
        for item, _ in doc.fields.values():
            if item.identifier_inferred:
                failures.append("invalid_nik" if item.field_name == "nik" else "invalid_value")
            if item.identifier_conflict:
                failures.append("conflict")
        if self.conflict or any(c.status == "conflicting" for c in self.candidates):
            failures.append("conflict")
        if any(c.status == "ambiguous" and c.field_name != "nik" for c in self.candidates):
            failures.append("ambiguous_value")
        if nik and nik.field_value and not nik_problem(nik.field_value, None):
            if any(c.field_name == "nik" and c.normalized and c.normalized != nik.field_value
                   for c in self.candidates):
                failures.append("conflict")
        if self.best:
            failures.append("unverified_candidate")
        return tuple(dict.fromkeys(failures))
