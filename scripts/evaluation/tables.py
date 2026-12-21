"""Level 3: table structure. Rows, columns and cells by geometry, and TEDS on a canonical tree.

Matching rules (documented in the report):
- a table matches when its box overlaps the ground-truth table box with IoU >= 0.5;
- a predicted row matches a ground-truth populated row when their vertical IoU is >= 0.5;
- a predicted cell or column matches when the centre of its text extent lies inside the ground-truth
  cell or column box (predicted boxes cover text, not printed borders).
Empty physical slots are excluded from row detection: the reader is not asked to report unused rows.
TEDS and TEDS-Struct compare table -> row -> cell trees of the populated rows with the Zhang-Shasha
tree edit distance. GriTS is not implemented and is reported as NOT_EVALUATED.
"""

from __future__ import annotations

from typing import Any

from rapidfuzz.distance import Levenshtein

from scripts.evaluation.geometry import centre_inside, greedy_match, iou, row_overlap, union
from scripts.evaluation.records import Metric, not_evaluated, proportion, value

LEVEL = "L3 table structure"
TABLE_IOU = 0.5
ROW_IOU = 0.5


# ---- tree edit distance -------------------------------------------------------------------------

def _postorder(tree: tuple) -> tuple[list[tuple], list[int]]:
    nodes: list[tuple] = []
    leftmost: list[int] = []

    def walk(node: tuple) -> int:
        first = None
        for child in node[1]:
            left = walk(child)
            first = left if first is None else first
        nodes.append(node)
        leftmost.append(first if first is not None else len(nodes) - 1)
        return leftmost[-1]

    walk(tree)
    return nodes, leftmost


def _keyroots(leftmost: list[int]) -> list[int]:
    last: dict[int, int] = {}
    for i, l in enumerate(leftmost):
        last[l] = i
    return sorted(last.values())


def tree_edit_distance(a: tuple, b: tuple, rename) -> float:
    """Zhang-Shasha with unit insert and delete. Trees are (label, [children])."""
    A, la = _postorder(a)
    B, lb = _postorder(b)
    td = [[0.0] * len(B) for _ in A]
    for i in _keyroots(la):
        for j in _keyroots(lb):
            ioff, joff = la[i] - 1, lb[j] - 1
            m, n = i - la[i] + 2, j - lb[j] + 2
            fd = [[0.0] * n for _ in range(m)]
            for x in range(1, m):
                fd[x][0] = fd[x - 1][0] + 1
            for y in range(1, n):
                fd[0][y] = fd[0][y - 1] + 1
            for x in range(1, m):
                for y in range(1, n):
                    xi, yj = x + ioff, y + joff
                    if la[xi] == la[i] and lb[yj] == lb[j]:
                        fd[x][y] = min(fd[x - 1][y] + 1, fd[x][y - 1] + 1, fd[x - 1][y - 1] + rename(A[xi][0], B[yj][0]))
                        td[xi][yj] = fd[x][y]
                    else:
                        p, q = la[xi] - 1 - ioff, lb[yj] - 1 - joff
                        fd[x][y] = min(fd[x - 1][y] + 1, fd[x][y - 1] + 1, fd[p][q] + td[xi][yj])
    return td[-1][-1]


def _size(tree: tuple) -> int:
    return 1 + sum(_size(c) for c in tree[1])


def table_tree(rows: list[list[str]]) -> tuple:
    return (("table", ""), [(("tr", ""), [(("td", cell), []) for cell in row]) for row in rows])


def teds(truth_rows: list[list[str]], pred_rows: list[list[str]], structure_only: bool = False) -> float:
    a, b = table_tree(truth_rows), table_tree(pred_rows)

    def rename(x: tuple, y: tuple) -> float:
        if x[0] != y[0]:
            return 1.0
        if x[0] != "td" or structure_only:
            return 0.0
        return Levenshtein.normalized_distance(x[1], y[1])

    return 1.0 - tree_edit_distance(a, b, rename) / max(_size(a), _size(b))


# ---- per document --------------------------------------------------------------------------------

def _grid(rows: list[dict], columns: list[int]) -> list[list[str]]:
    out = []
    for row in sorted(rows, key=lambda r: r["bbox"][1]):
        cells = {c["column"]: c.get("text") or "" for c in row["cells"]}
        out.append([cells.get(n, "") for n in columns])
    return out


def document_tables(truth: dict, prediction: dict) -> dict:
    c: dict[str, Any] = dict.fromkeys(("tables", "tables_found", "row_tp", "row_fp", "row_fn", "col_tp", "col_fp", "col_fn",
                       "cell_tp_pred", "cell_pred", "cell_tp_truth", "cell_truth", "cell_exact", "row_aligned",
                       "col_aligned", "matched_cells", "empty_right", "empty_cells", "merged", "merged_right"), 0)
    c["teds"], c["teds_struct"] = [], []
    # A table box built from its rows is not a detection; table detection then cannot be scored.
    c["detector"] = any(p.get("detected", True) for p in prediction.get("tables", []))
    for table in truth.get("tables", []):
        c["tables"] += 1
        columns = sorted(int(k) for k in table["columns"])
        candidates = [p for p in prediction.get("tables", []) if p["table_id"] == table["table_id"] and p["page"] == table["page"]]
        pred = max(candidates, key=lambda p: iou(p["bbox"], table["bbox"]), default=None)
        if pred is not None and pred.get("detected", True) and iou(pred["bbox"], table["bbox"]) >= TABLE_IOU:
            c["tables_found"] += 1
        truth_rows = [r for r in table["rows"] if not r["empty"]]
        pred_rows = pred["rows"] if pred else []
        pairs = greedy_match(truth_rows, pred_rows, lambda t, p: row_overlap(t["bbox"], p["bbox"]), ROW_IOU)
        c["row_tp"] += len(pairs)
        c["row_fp"] += len(pred_rows) - len(pairs)
        c["row_fn"] += len(truth_rows) - len(pairs)
        row_of_pred = {j: i for i, j, _ in pairs}
        # Columns: ground-truth span = union of its cells; predicted span = union of its text extents.
        for n in columns:
            span = union([cell["bbox"] for r in table["rows"] for cell in r["cells"] if cell["column"] == n])
            pred_span = union([cell["bbox"] for r in pred_rows for cell in r["cells"] if cell["column"] == n and cell.get("text")])
            if pred_span is None:
                c["col_fn"] += 1
            elif span is not None and span[0] <= (pred_span[0] + pred_span[2]) / 2 <= span[2]:
                c["col_tp"] += 1
            else:
                c["col_fp"] += 1
                c["col_fn"] += 1
        c["col_fp"] += len({cell["column"] for r in pred_rows for cell in r["cells"] if cell.get("text")} - set(columns))
        # Cells.
        truth_cells = [(ri, cell) for ri, r in enumerate(truth_rows) for cell in r["cells"]]
        pred_cells = [(pj, cell) for pj, r in enumerate(pred_rows) for cell in r["cells"] if cell.get("text")]
        hit_truth: dict[int, tuple[int, dict]] = {}
        for pj, cell in pred_cells:
            c["cell_pred"] += 1
            for k, (ri, tcell) in enumerate(truth_cells):
                if k not in hit_truth and centre_inside(cell["bbox"], tcell["bbox"]):
                    hit_truth[k] = (pj, cell)
                    if tcell["text"]:
                        c["cell_tp_pred"] += 1
                    break
        for k, (ri, tcell) in enumerate(truth_cells):
            filled = k in hit_truth
            c["empty_cells"] += 1
            c["empty_right"] += int(filled == bool(tcell["text"]))
            if tcell.get("row_span", 1) > 1 or tcell.get("col_span", 1) > 1:
                c["merged"] += 1
                c["merged_right"] += int(filled and hit_truth[k][1].get("text") == tcell["text"])
            if not tcell["text"]:
                continue
            c["cell_truth"] += 1
            if filled:
                pj, cell = hit_truth[k]
                c["cell_tp_truth"] += 1
                c["matched_cells"] += 1
                c["cell_exact"] += cell["text"] == tcell["text"]
                c["row_aligned"] += row_of_pred.get(pj) == ri
                c["col_aligned"] += cell["column"] == tcell["column"]
        if truth_rows and pred_rows:
            truth_grid, pred_grid = _grid(truth_rows, columns), _grid(pred_rows, columns)
            c["teds"].append(teds(truth_grid, pred_grid))
            c["teds_struct"].append(teds(truth_grid, pred_grid, structure_only=True))
        elif truth_rows:
            c["teds"].append(0.0)
            c["teds_struct"].append(0.0)
    return c


def metrics(rows: list[dict], breakdown: str = "all") -> list[Metric]:
    if not rows or not any(r["tables"] for r in rows):
        return []
    n = len(rows)
    s = {k: sum(r[k] for r in rows) for k in rows[0] if not isinstance(rows[0][k], list)}

    def prop(name: str, definition: str, num: str | tuple, den: str | tuple, unit: str) -> Metric:
        get = (lambda r, k: sum(r[x] for x in k) if isinstance(k, tuple) else r[k])
        clusters = [(get(r, num), get(r, den)) for r in rows]
        return proportion(name, LEVEL, definition, sum(a for a, _ in clusters), sum(b for _, b in clusters), n,
                          unit=unit, clusters=clusters, breakdown=breakdown)

    teds_all = [t for r in rows for t in r["teds"]]
    struct_all = [t for r in rows for t in r["teds_struct"]]
    detection = (proportion("table_detection_accuracy", LEVEL, "ground-truth tables matched at IoU >= 0.5 / ground-truth tables",
                            s["tables_found"], s["tables"], n, unit="table", clusters=[(r["tables_found"], r["tables"]) for r in rows],
                            breakdown=breakdown) if any(r["detector"] for r in rows) else
                 not_evaluated("table_detection_accuracy", LEVEL, "ground-truth tables matched at IoU >= 0.5 / ground-truth "
                               "tables", "the predictor has no table detector; its table boxes are unions of member rows"))
    out = [
        detection,
        prop("row_detection_precision", "matched predicted rows / predicted rows (vertical IoU >= 0.5)",
             "row_tp", ("row_tp", "row_fp"), "row"),
        prop("row_detection_recall", "matched populated ground-truth rows / populated ground-truth rows",
             "row_tp", ("row_tp", "row_fn"), "row"),
        proportion("row_detection_f1", LEVEL, "2 TP / (2 TP + FP + FN) over populated rows", 2 * s["row_tp"],
                   2 * s["row_tp"] + s["row_fp"] + s["row_fn"], n, unit="row", breakdown=breakdown,
                   clusters=[(2 * r["row_tp"], 2 * r["row_tp"] + r["row_fp"] + r["row_fn"]) for r in rows]),
        proportion("column_detection_f1", LEVEL, "2 TP / (2 TP + FP + FN); TP = predicted column centre inside its ground-truth column",
                   2 * s["col_tp"], 2 * s["col_tp"] + s["col_fp"] + s["col_fn"], n, unit="column", breakdown=breakdown,
                   clusters=[(2 * r["col_tp"], 2 * r["col_tp"] + r["col_fp"] + r["col_fn"]) for r in rows]),
        proportion("cell_detection_f1", LEVEL, "F1 of non-empty cells; a cell matches when its text centre lies in the ground-truth cell",
                   s["cell_tp_pred"] + s["cell_tp_truth"], s["cell_pred"] + s["cell_truth"], n, unit="cell", breakdown=breakdown,
                   clusters=[(r["cell_tp_pred"] + r["cell_tp_truth"], r["cell_pred"] + r["cell_truth"]) for r in rows]),
        prop("cell_content_exact_match", "matched cells with identical text / non-empty ground-truth cells",
             "cell_exact", "cell_truth", "cell"),
        prop("row_alignment_accuracy", "matched cells whose predicted row matches the ground-truth row / matched cells",
             "row_aligned", "matched_cells", "cell"),
        prop("column_alignment_accuracy", "matched cells with the right column number / matched cells",
             "col_aligned", "matched_cells", "cell"),
        prop("empty_cell_classification_accuracy", "cells of populated rows classified empty or filled correctly / those cells",
             "empty_right", "empty_cells", "cell"),
        value("teds", LEVEL, "mean over ground-truth tables of 1 - TED / max nodes, cell text by normalised Levenshtein",
              sum(teds_all) / len(teds_all) if teds_all else None, n, unit="table", breakdown=breakdown),
        value("teds_struct", LEVEL, "TEDS with cell text ignored", sum(struct_all) / len(struct_all) if struct_all else None,
              n, unit="table", breakdown=breakdown),
        not_evaluated("grits", LEVEL, "grid table similarity", "GriTS is not implemented"),
    ]
    if s["merged"]:
        out.append(prop("merged_cell_accuracy", "merged ground-truth cells read with identical text / merged cells",
                        "merged_right", "merged", "cell"))
    else:
        out.append(not_evaluated("merged_cell_accuracy", LEVEL, "merged cells read correctly", "no merged cells in the ground truth"))
    return out
