"""Build `canon-1` canonical pages and documents from `PageInspectionResult` outputs."""

from __future__ import annotations

from typing import Sequence

from app.canonical.models import (
    BBox,
    CanonicalBlock,
    CanonicalDocument,
    CanonicalLine,
    CanonicalPage,
    CanonicalToken,
)
from app.canonical.tables import extract_tables_from_words, group_words_into_rows
from app.ocr import PageInspectionResult


def _box_inside(inner: BBox, outer: BBox, pad: float = 4.0) -> bool:
    cx = 0.5 * (inner.x1 + inner.x2)
    cy = 0.5 * (inner.y1 + inner.y2)
    return (outer.x1 - pad) <= cx <= (outer.x2 + pad) and (outer.y1 - pad) <= cy <= (outer.y2 + pad)


def build_canonical_page(
    inspection: PageInspectionResult,
    *,
    ocr_engine: str,
) -> CanonicalPage:
    """Convert one `PageInspectionResult` into a vendor-neutral `CanonicalPage`."""
    width, height = inspection.page_size if inspection.page_size is not None else (0.0, 0.0)
    row_bands = group_words_into_rows(inspection.words)

    lines: list[CanonicalLine] = []
    for idx, band in enumerate(row_bands):
        tokens = [
            CanonicalToken(
                text=w.text,
                bbox=BBox.from_list(w.bbox),
                confidence=round(min(max(float(w.confidence), 0.0), 1.0), 4),
            )
            for w in band.words
        ]
        lx1 = min(t.bbox.x1 for t in tokens)
        ly1 = min(t.bbox.y1 for t in tokens)
        lx2 = max(t.bbox.x2 for t in tokens)
        ly2 = max(t.bbox.y2 for t in tokens)
        avg_conf = sum(t.confidence for t in tokens) / max(len(tokens), 1)
        lines.append(
            CanonicalLine(
                line_index=idx,
                text=" ".join(t.text for t in tokens),
                bbox=BBox.from_list([lx1, ly1, lx2, ly2]),
                confidence=round(avg_conf, 4),
                tokens=tokens,
            )
        )

    tables = extract_tables_from_words(inspection.words, page_num=inspection.page_num)

    blocks: list[CanonicalBlock] = []
    emitted_tables: set[str] = set()
    median_line_h = (
        sorted(line.bbox.height for line in lines)[len(lines) // 2] if lines else 12.0
    )

    for line in lines:
        owner_table = next((t for t in tables if _box_inside(line.bbox, t.bbox)), None)
        if owner_table is not None:
            if owner_table.table_id not in emitted_tables:
                emitted_tables.add(owner_table.table_id)
                table_text = "\n".join(" | ".join(r) for r in owner_table.to_matrix())
                blocks.append(
                    CanonicalBlock(
                        block_id=f"p{inspection.page_num}_b{len(blocks) + 1}",
                        kind="table",
                        bbox=owner_table.bbox,
                        text=table_text,
                        table_id=owner_table.table_id,
                    )
                )
            continue

        if ":" in line.text and len(line.text.split(":", 1)[0].strip()) <= 36:
            kind = "key_value"
        elif line.line_index <= 2 and line.bbox.height >= 1.25 * median_line_h:
            kind = "heading"
        elif height > 0 and line.bbox.y1 >= 0.92 * height:
            kind = "footer"
        else:
            kind = "paragraph"

        blocks.append(
            CanonicalBlock(
                block_id=f"p{inspection.page_num}_b{len(blocks) + 1}",
                kind=kind,
                bbox=line.bbox,
                text=line.text,
            )
        )

    return CanonicalPage(
        page_num=inspection.page_num,
        width=round(float(width), 1),
        height=round(float(height), 1),
        extraction_method=inspection.extraction_method,
        ocr_engine=ocr_engine if inspection.extraction_method != "digital_text" else "pdf_text_layer",
        rotation_deg=inspection.rotation_deg,
        skew_deg=inspection.skew_deg,
        perspective_corrected=inspection.perspective_corrected,
        low_resolution=inspection.low_resolution,
        quality_metrics=inspection.quality_metrics,
        applied_preprocess=list(inspection.applied_preprocess),
        transform_matrix=inspection.transform_matrix,
        lines=lines,
        blocks=blocks,
        tables=tables,
        full_text=inspection.full_text,
    )


def build_canonical_document(
    document_id: str,
    doc_type: str,
    pages: Sequence[PageInspectionResult],
    *,
    ocr_engine: str,
) -> CanonicalDocument:
    return CanonicalDocument(
        document_id=document_id,
        doc_type=doc_type,
        pages=[build_canonical_page(p, ocr_engine=ocr_engine) for p in pages],
    )
