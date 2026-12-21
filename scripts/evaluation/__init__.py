"""Document intelligence evaluation: predictions against labelled ground truth, levels 1 to 11.

Pure metric modules (text, layout, tables, fields, entities, risk, records) take plain dicts in the
formats below and never load a model or a database. `predict` runs the pipeline, `dataset` builds the
fictional KK fixtures and `report` writes a run folder. Ground truth is read only after a prediction
exists: no module here passes ground truth to the pipeline.

Ground truth (one document, schema GT_SCHEMA): boxes are [x1, y1, x2, y2] normalised to the page
the pipeline receives (0..1, top-left origin).
  document_id, source_document_id, household_id, document_type, template_version, input_source,
  document_quality, split, scenarios[], page_count, expected_member_count,
  header{field: value|None}, footer{field: value|None}, evidence{"header.f" | "M1.f": {page, bbox}},
  regions[{class, page, bbox}], text_lines[{page, bbox, text}],
  tables[{table_id: "A"|"B", page, bbox, columns{n: field}, rows[{row_id, physical_index,
          printed_number, empty, bbox, cells[{column, field, bbox, text, row_span, col_span}]}]}],
  members[{member_id, rows{"A": row_id, "B": row_id|None}, fields{f: value|None}}],
  links[[A row_id, B row_id]]

Prediction (one document, schema PRED_SCHEMA):
  document_id, configuration, status ("ready" | "needs_review"), confidence (0..1 or None),
  words[{page, bbox, text, confidence}], regions[{class, page, bbox, score|None}],
  header{f: {value, status, confidence, evidence{page, bbox}|None}},
  members[{pred_id, page, bbox, status, rows{"A": {page, bbox, printed_number}|None, "B": ...},
           fields{f: {value, status, source "A"|"B"|None, evidence{page, bbox}|None}}}],
  recovery{targeted[str], retries, vlm_calls, seconds} | None, timings{stage: seconds}, failed, error
"""

GT_SCHEMA = "kk-ground-truth-1"
PRED_SCHEMA = "kk-prediction-1"
EVALUATION_VERSION = "1.0.0"
