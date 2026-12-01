"""Versioned Pydantic v2 models for the vendor-neutral canonical document representation (`canon-1`).

Every OCR reader (PP-OCRv5, PP-OCRv6, OCRia-nano-1, PDF text layer, future VLM/Docling adapters)
emits the same `CanonicalDocument` structure so classification, field extraction, table export,
and audit provenance never depend on a single vendor's raw output format.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CANONICAL_SCHEMA_VERSION = "canon-1"


class BBox(BaseModel):
    x1: float
    y1: float
    x2: float
    y2: float

    @classmethod
    def from_list(cls, coords: list[float]) -> "BBox":
        x1, y1, x2, y2 = [float(v) for v in coords[:4]]
        return cls(
            x1=round(min(x1, x2), 1),
            y1=round(min(y1, y2), 1),
            x2=round(max(x1, x2), 1),
            y2=round(max(y1, y2), 1),
        )

    def as_list(self) -> list[float]:
        return [self.x1, self.y1, self.x2, self.y2]

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)


class CanonicalToken(BaseModel):
    text: str
    bbox: BBox
    confidence: float = Field(ge=0.0, le=1.0)


class CanonicalLine(BaseModel):
    line_index: int
    text: str
    bbox: BBox
    confidence: float = Field(ge=0.0, le=1.0)
    tokens: list[CanonicalToken] = Field(default_factory=list)


class CanonicalTableCell(BaseModel):
    row: int = Field(ge=0)
    col: int = Field(ge=0)
    row_span: int = Field(default=1, ge=1)
    col_span: int = Field(default=1, ge=1)
    text: str
    bbox: BBox
    confidence: float = Field(ge=0.0, le=1.0)
    is_header: bool = False


class CanonicalTable(BaseModel):
    table_id: str
    page_num: int = Field(ge=1)
    bbox: BBox
    n_rows: int = Field(ge=1)
    n_cols: int = Field(ge=1)
    cells: list[CanonicalTableCell] = Field(default_factory=list)
    headers: list[str] = Field(default_factory=list)

    def to_matrix(self) -> list[list[str]]:
        grid = [["" for _ in range(self.n_cols)] for _ in range(self.n_rows)]
        for cell in self.cells:
            if 0 <= cell.row < self.n_rows and 0 <= cell.col < self.n_cols:
                grid[cell.row][cell.col] = cell.text
        return grid


class CanonicalBlock(BaseModel):
    block_id: str
    kind: Literal["heading", "paragraph", "table", "key_value", "footer"]
    bbox: BBox
    text: str
    table_id: str | None = None


class CanonicalPage(BaseModel):
    page_num: int = Field(ge=1)
    width: float = Field(ge=0.0)
    height: float = Field(ge=0.0)
    extraction_method: str
    ocr_engine: str
    rotation_deg: int = 0
    skew_deg: float = 0.0
    perspective_corrected: bool = False
    low_resolution: bool = False
    quality_metrics: dict[str, Any] | None = None
    applied_preprocess: list[str] = Field(default_factory=list)
    transform_matrix: list[list[float]] | None = None
    lines: list[CanonicalLine] = Field(default_factory=list)
    blocks: list[CanonicalBlock] = Field(default_factory=list)
    tables: list[CanonicalTable] = Field(default_factory=list)
    full_text: str = ""


class CanonicalDocument(BaseModel):
    schema_version: str = CANONICAL_SCHEMA_VERSION
    document_id: str
    doc_type: str = "unrecognized"
    pages: list[CanonicalPage] = Field(default_factory=list)
