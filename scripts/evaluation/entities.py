"""Levels 5 to 8: family members, cross-table links, member exact match and document exact match.

Members are matched by source geometry only, never by the field values under evaluation:
a predicted member's table-A row box is matched to a physical ground-truth row of table A
(same page, vertical IoU >= 0.5). The ground-truth member that owns that row is its match. The
table-B row box is matched the same way to a table-B row, which gives the predicted link. So a
reader that copies the right text onto the wrong person cannot get credit for it.

A member predicted without row geometry falls back to its member box on table A. A member with no
table-B geometry has no predicted link: its link counts as missing.
"""

from __future__ import annotations

from scripts.evaluation import fields as F
from scripts.evaluation.geometry import row_overlap
from scripts.evaluation.records import Metric, proportion, value
from scripts.evaluation.text import normalise

LEVELS = ("L5 repeating entities", "L6 cross-table linking", "L7 member exact match", "L8 document exact match")
MEMBER_FIELDS = ("nama_lengkap", "nik", "jenis_kelamin", "tempat_lahir", "tanggal_lahir", "agama", "pendidikan",
                 "jenis_pekerjaan", "golongan_darah", "status_perkawinan", "tanggal_perkawinan", "status_hubungan",
                 "kewarganegaraan", "no_paspor", "no_kitap", "nama_ayah", "nama_ibu")
TABLE_A_FIELDS, TABLE_B_FIELDS = MEMBER_FIELDS[:9], MEMBER_FIELDS[9:]
RELATIONSHIP_FIELDS = ("status_hubungan", "nama_ayah", "nama_ibu")
CRITICAL_MEMBER_FIELDS = ("nik", "nama_lengkap", "tanggal_lahir", "status_hubungan")  # configurable
CRITICAL_HEADER_FIELDS = ("nomor_kk",)  # configurable
ROW_IOU = 0.5


def _gt_rows(truth: dict, table_id: str) -> list[dict]:
    return [dict(r, page=t["page"]) for t in truth.get("tables", []) if t["table_id"] == table_id for r in t["rows"]]


def _locate(box: dict | None, rows: list[dict]) -> dict | None:
    """The physical ground-truth row a predicted row box sits on, or None."""
    if not box or not box.get("bbox"):
        return None
    best = max(((row_overlap(box["bbox"], r["bbox"]), r) for r in rows if r["page"] == box["page"]),
               key=lambda x: x[0], default=(0.0, None))
    return best[1] if best[0] >= ROW_IOU else None


def _attributed_elsewhere(field: str, got: str | None, own: str | None, others: list[str | None]) -> bool:
    """Diagnostic attribution: the value is another member's value (or contains it) and not this member's."""
    if not got or F.is_correct(field, own, got):
        return False
    g, mine = normalise(got), normalise(own or "")
    if mine and mine in g:  # the member's own value plus spill from a neighbouring column of the same row
        return False
    for other in others:
        o = normalise(other or "")
        if o == mine:
            continue
        if len(o) >= 3 and (g == o or (len(o) >= 4 and o in g)):
            return True
    return False


def match_members(truth: dict, prediction: dict) -> dict:
    rows_a, rows_b = _gt_rows(truth, "A"), _gt_rows(truth, "B")
    owner_a = {m["rows"]["A"]: m["member_id"] for m in truth["members"] if m["rows"].get("A")}
    owner_b = {m["rows"].get("B"): m["member_id"] for m in truth["members"] if m["rows"].get("B")}
    index_b = {r["row_id"]: r["physical_index"] for r in rows_b}
    placed = []
    for pred in prediction.get("members", []):
        anchor = (pred.get("rows") or {}).get("A") or ({"page": pred.get("page"), "bbox": pred.get("bbox")} if pred.get("bbox") else None)
        row_a = _locate(anchor, rows_a)
        row_b = _locate((pred.get("rows") or {}).get("B"), rows_b)
        overlap = row_overlap(anchor["bbox"], row_a["bbox"]) if row_a and anchor else 0.0
        placed.append({"pred": pred, "row_a": row_a, "row_b": row_b, "overlap": overlap,
                       "has_b": bool((pred.get("rows") or {}).get("B"))})
    matched: dict[str, dict] = {}
    for item in sorted(placed, key=lambda x: -x["overlap"]):
        row = item["row_a"]
        if row is None:
            item["kind"] = "false"
        elif row["empty"]:
            item["kind"] = "empty_row"
        elif owner_a.get(row["row_id"]) in matched:
            item["kind"] = "duplicate"
        else:
            item["kind"] = "match"
            item["member_id"] = owner_a[row["row_id"]]
            matched[item["member_id"]] = item
    links = []
    for item in placed:
        if not item["has_b"]:
            continue
        a_id = item["row_a"]["row_id"] if item["row_a"] and not item["row_a"]["empty"] else None
        b_id = item["row_b"]["row_id"] if item["row_b"] and not item["row_b"]["empty"] else None
        links.append({"A": a_id, "B": b_id, "pred_id": item["pred"].get("pred_id")})
    gt_links = {(a, b) for a, b in truth.get("links", [])}
    true_b_of = dict(gt_links)
    a_use: dict[str | None, int] = {}
    b_use: dict[str | None, int] = {}
    for link in links:
        a_use[link["A"]] = a_use.get(link["A"], 0) + 1
        b_use[link["B"]] = b_use.get(link["B"], 0) + 1
    for link in links:
        if link["A"] is None or link["B"] is None:
            link["kind"] = "unmatched"
        elif (link["A"], link["B"]) in gt_links:
            link["kind"] = "correct"
        else:
            link["kind"] = "wrong"
        link["ambiguous"] = (link["A"] is not None and a_use[link["A"]] > 1) or (link["B"] is not None and b_use[link["B"]] > 1)
        right = true_b_of.get(link["A"])
        link["row_shift"] = (link["kind"] == "wrong" and right in index_b and link["B"] in index_b
                             and abs(index_b[right] - index_b[link["B"]]) == 1)
    return {"placed": placed, "matched": matched, "links": links, "gt_links": gt_links,
            "owner_b": owner_b, "empty_slots": sum(1 for r in rows_a if r["empty"])}


def member_records(truth: dict, prediction: dict, match: dict) -> tuple[list[dict], list[dict]]:
    """Field records for member fields, and one summary row per ground-truth member."""
    doc = truth["document_id"]
    correct_link = {link["A"] for link in match["links"] if link["kind"] == "correct"}
    field_recs, member_rows = [], []
    for member in truth["members"]:
        item = match["matched"].get(member["member_id"])
        pred_fields = item["pred"].get("fields", {}) if item else {}
        others = [m for m in truth["members"] if m["member_id"] != member["member_id"]]
        recs = [F.record(doc, "member", member["member_id"], f, member["fields"].get(f), pred_fields.get(f)) for f in MEMBER_FIELDS]
        contaminated = False
        if item:
            b_owner = match["owner_b"].get(item["row_b"]["row_id"]) if item["row_b"] else None
            for rec in recs:
                if not rec["predicted"]:
                    continue
                wrong_source = rec["source"] == "B" and item["row_b"] is not None and b_owner != member["member_id"]
                wrong_value = _attributed_elsewhere(rec["field"], rec["pred"], rec["truth"], [o["fields"].get(rec["field"]) for o in others])
                rec["attributed_elsewhere"] = wrong_source or wrong_value
                contaminated = contaminated or rec["attributed_elsewhere"]
        field_recs += recs
        if member["rows"].get("B") is None:  # no table-B row printed: a predicted link is wrong
            link_ok = not (item and item["row_b"])
        else:
            link_ok = member["rows"]["A"] in correct_link
        all_ok = bool(item) and link_ok and all(r["correct"] for r in recs)
        critical_ok = bool(item) and link_ok and all(r["correct"] for r in recs if r["field"] in CRITICAL_MEMBER_FIELDS)
        member_rows.append({
            "document_id": doc, "member_id": member["member_id"], "detected": bool(item), "link_correct": bool(item) and link_ok,
            "fields_correct": sum(r["correct"] for r in recs), "fields": len(recs), "contaminated": contaminated,
            "a_fields_ok": bool(item) and all(r["correct"] for r in recs if r["field"] in TABLE_A_FIELDS),
            "b_fields_ok": bool(item) and all(r["correct"] for r in recs if r["field"] in TABLE_B_FIELDS),
            "relationship_ok": bool(item) and all(r["correct"] for r in recs if r["field"] in RELATIONSHIP_FIELDS),
            "member_exact": all_ok, "critical_exact": critical_ok,
            "unsupported": sum(1 for r in recs if r["predicted"] and not r["populated"]),
        })
    for item in match["placed"]:  # values on false, duplicate or empty-row members are all spurious
        if item.get("kind") != "match":
            for f in MEMBER_FIELDS:
                entry = item["pred"].get("fields", {}).get(f)
                if entry and entry.get("value") not in (None, ""):
                    field_recs.append(F.record(doc, "member", None, f, None, entry))
    return field_recs, member_rows


def document_row(truth: dict, prediction: dict, match: dict, header_recs: list[dict], member_recs: list[dict],
                 member_rows: list[dict]) -> dict:
    kinds = [p["kind"] for p in match["placed"]]
    links = match["links"]
    gt = len(truth["members"])
    predicted = len(match["placed"])
    header_ok = all(r["correct"] for r in header_recs if r["scope"] == "header")
    footer_ok = all(r["correct"] for r in header_recs if r["scope"] == "footer")
    no_false = all(k == "match" for k in kinds)
    all_found = len(match["matched"]) == gt
    links_ok = (sum(link["kind"] == "correct" for link in links) == len(match["gt_links"])
                and all(link["kind"] == "correct" for link in links))
    members_ok = all(r["member_exact"] for r in member_rows)
    every = header_recs + member_recs
    critical_header = all(r["correct"] for r in header_recs if r["field"] in CRITICAL_HEADER_FIELDS)
    return {
        "document_id": truth["document_id"], "source_document_id": truth["source_document_id"],
        "template_version": truth.get("template_version"), "input_source": truth.get("input_source"),
        "document_quality": truth.get("document_quality"), "members_truth": gt, "members_predicted": predicted,
        "status": prediction.get("status"), "confidence": prediction.get("confidence"), "failed": bool(prediction.get("failed")),
        "member_tp": len(match["matched"]), "duplicates": kinds.count("duplicate"), "false_members": kinds.count("false"),
        "empty_row_members": kinds.count("empty_row"), "empty_slots": match["empty_slots"],
        "links_truth": len(match["gt_links"]), "links_predicted": len(links),
        "links_correct": sum(link["kind"] == "correct" for link in links),
        "links_wrong": sum(link["kind"] == "wrong" for link in links),
        "links_unmatched": sum(link["kind"] == "unmatched" for link in links),
        "links_ambiguous": sum(link["ambiguous"] for link in links),
        "links_row_shift": sum(link["row_shift"] for link in links),
        "contaminated": sum(r["contaminated"] for r in member_rows),
        "member_exact": sum(r["member_exact"] for r in member_rows),
        "critical_member_exact": sum(r["critical_exact"] for r in member_rows),
        "header_exact": header_ok, "footer_exact": footer_ok,
        "identity_table_exact": all_found and no_false and all(r["a_fields_ok"] for r in member_rows),
        "relationship_table_exact": all_found and links_ok and all(r["b_fields_ok"] for r in member_rows),
        "document_exact": header_ok and footer_ok and all_found and no_false and members_ok and links_ok,
        "critical_document_exact": critical_header and all_found and no_false and links_ok and all(r["critical_exact"] for r in member_rows),
        "complete": all_found and all(r["predicted"] for r in every if r["populated"]),
        "critical_errors": sum(1 for r in every if r["populated"] and not r["correct"]
                               and r["field"] in (*CRITICAL_MEMBER_FIELDS, *CRITICAL_HEADER_FIELDS)),
    }


def evaluate_document(truth: dict, prediction: dict) -> dict:
    match = match_members(truth, prediction)
    header = F.header_records(truth, prediction)
    member_fields, members = member_records(truth, prediction, match)
    return {"match": match, "fields": header + member_fields, "members": members,
            "document": document_row(truth, prediction, match, header, member_fields, members)}


def metrics(docs: list[dict], members: list[dict], breakdown: str = "all") -> list[Metric]:
    n = len(docs)
    if not n:
        return []
    L5, L6, L7, L8 = LEVELS

    def total(key):
        return sum(d[key] for d in docs)

    def prop(name, level, definition, num, den, unit, cl=None):
        return proportion(name, level, definition, num, den, n, unit=unit, clusters=cl, breakdown=breakdown)

    tp, pred, truth = total("member_tp"), total("members_predicted"), total("members_truth")
    false_m = total("false_members")
    out = [
        prop("member_count_accuracy", L5, "documents whose predicted member count equals the ground truth / documents",
             sum(d["members_predicted"] == d["members_truth"] for d in docs), n, "document"),
        value("member_count_mae", L5, "mean |predicted members - ground-truth members| per document",
              sum(abs(d["members_predicted"] - d["members_truth"]) for d in docs) / n, n, breakdown=breakdown),
        prop("member_precision", L5, "ground-truth members matched by row geometry / predicted members", tp, pred, "member",
             [(d["member_tp"], d["members_predicted"]) for d in docs]),
        prop("member_recall", L5, "matched ground-truth members / ground-truth members", tp, truth, "member",
             [(d["member_tp"], d["members_truth"]) for d in docs]),
        prop("member_f1", L5, "2 TP / (predicted + ground truth)", 2 * tp, pred + truth, "member",
             [(2 * d["member_tp"], d["members_predicted"] + d["members_truth"]) for d in docs]),
        prop("missing_member_rate", L5, "unmatched ground-truth members / ground-truth members", truth - tp, truth, "member",
             [(d["members_truth"] - d["member_tp"], d["members_truth"]) for d in docs]),
        prop("false_member_rate", L5, "predicted members on no ground-truth table row / predicted members", false_m, pred, "member",
             [(d["false_members"], d["members_predicted"]) for d in docs]),
        prop("duplicate_member_rate", L5, "predicted members on a row already matched / predicted members",
             total("duplicates"), pred, "member", [(d["duplicates"], d["members_predicted"]) for d in docs]),
        prop("empty_row_false_positive_rate", L5, "predicted members on an unused physical slot / unused slots",
             total("empty_row_members"), total("empty_slots"), "slot", [(d["empty_row_members"], d["empty_slots"]) for d in docs]),
    ]
    lp, lt, lc = total("links_predicted"), total("links_truth"), total("links_correct")
    out += [
        prop("linking_precision", L6, "correct predicted links / predicted links", lc, lp, "link",
             [(d["links_correct"], d["links_predicted"]) for d in docs]),
        prop("linking_recall", L6, "correct predicted links / ground-truth links", lc, lt, "link",
             [(d["links_correct"], d["links_truth"]) for d in docs]),
        prop("linking_f1", L6, "2 correct / (predicted links + ground-truth links)", 2 * lc, lp + lt, "link",
             [(2 * d["links_correct"], d["links_predicted"] + d["links_truth"]) for d in docs]),
        prop("correct_link_rate", L6, "correct predicted links / ground-truth links", lc, lt, "link",
             [(d["links_correct"], d["links_truth"]) for d in docs]),
        prop("wrong_link_rate", L6, "links joining two ground-truth rows of different members / predicted links",
             total("links_wrong"), lp, "link", [(d["links_wrong"], d["links_predicted"]) for d in docs]),
        prop("unmatched_entity_rate", L6, "(unmatched ground-truth members + unmatched predicted members) / "
             "(ground-truth members + predicted members)", (truth - tp) + (pred - tp), truth + pred, "member",
             [((d["members_truth"] - d["member_tp"]) + (d["members_predicted"] - d["member_tp"]),
               d["members_truth"] + d["members_predicted"]) for d in docs]),
        prop("ambiguous_link_rate", L6, "predicted links sharing a row with another predicted link / predicted links",
             total("links_ambiguous"), lp, "link", [(d["links_ambiguous"], d["links_predicted"]) for d in docs]),
        prop("cross_member_contamination_rate", L6, "matched predicted members with a value sourced from another "
             "ground-truth member / matched predicted members", total("contaminated"), tp, "member",
             [(d["contaminated"], d["member_tp"]) for d in docs]),
        prop("row_shift_error_rate", L6, "wrong links to the row next to the right one / predicted links",
             total("links_row_shift"), lp, "link", [(d["links_row_shift"], d["links_predicted"]) for d in docs]),
        prop("member_exact_match", L7, "ground-truth members detected, linked to the right rows, with every member "
             "field correct and no unsupported value / ground-truth members", total("member_exact"), truth, "member",
             [(d["member_exact"], d["members_truth"]) for d in docs]),
        prop("critical_member_exact_match", L7, f"as member exact match, over the critical fields "
             f"{', '.join(CRITICAL_MEMBER_FIELDS)} and the row link", total("critical_member_exact"), truth, "member",
             [(d["critical_member_exact"], d["members_truth"]) for d in docs]),
    ]
    for name, key, definition in (
            ("document_exact_match", "document_exact", ("documents with every header, member, link and footer value "
                                                         "correct and no false member / documents")),
            ("critical_document_exact_match", "critical_document_exact", ("documents with the critical header fields, every "
             "member detected and linked and the critical member fields correct / documents")),
            ("header_exact_match", "header_exact", "documents with every header field correct / documents"),
            ("identity_table_exact_match", "identity_table_exact", ("documents with all members found, no false member "
             "and every table-A field correct / documents")),
            ("relationship_table_exact_match", "relationship_table_exact", ("documents with every link and table-B field "
             "correct / documents")),
            ("document_completeness_rate", "complete", ("documents with every member found and every populated field "
             "given a value / documents"))):
        out.append(prop(name, L8, definition, sum(bool(d[key]) for d in docs), n, "document"))
    return out
