"""Export the approved SQL contract without connecting to any tenant or opening a document."""
import csv
from pathlib import Path

from app.structured import v2
from app.structured.v1 import COLUMNS, MEMBER_COLUMNS, MEMBER_VIEW, REQUIRED, VERSION

# Dynamic names stay rows of extracted_fields; no view column holds them.
DYNAMIC_NAMES = {"rincian.": "rincian.{n}.{kolom}", "ringkasan.": "ringkasan.{label}", "lain.": "lain.{label}"}
# Lines no reader placed: labelled values on every kind, header tables on general pages (app.readers.dynamic).
OPEN_NAMES = (("semua", "lain.{label}"), ("dokumen_umum", "tabel.{t}.{baris}.{kolom}"))


def rows():
    for kind, names in COLUMNS.items():
        for name in names:
            yield (VERSION, kind, "dokumen", "hasil_" + kind, name, "text", "extracted_fields",
                   name, "wajib" if name in REQUIRED.get(kind, ()) else "opsional", "field_status." + name)
        if kind == "kk":
            for name in MEMBER_COLUMNS:
                yield (VERSION, kind, "anggota", MEMBER_VIEW, name, "text", "kk_members", name,
                       "validasi baris", "field_status." + name)
    for kind, names in v2.COLUMNS.items():
        for name in names:
            yield (v2.VERSION, kind, "dokumen", "hasil_" + kind, name, "text", "extracted_fields",
                   name, "wajib" if name in v2.REQUIRED.get(kind, ()) else "opsional", "field_status." + name)
        for prefix in v2.DYNAMIC_PREFIXES.get(kind, ()):
            yield (v2.VERSION, kind, "isian", "", DYNAMIC_NAMES[prefix], "text", "extracted_fields",
                   DYNAMIC_NAMES[prefix], "opsional", "")
    for kind, name in OPEN_NAMES:
        yield (v2.VERSION, kind, "isian", "", name, "text", "extracted_fields", name, "opsional", "")


def main():
    path = Path(__file__).resolve().parents[1] / "docs" / "kolom-dokumen.csv"
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        table = csv.writer(stream, lineterminator="\n")
        table.writerow(("versi", "jenis_dokumen", "satu_baris_per", "view_postgresql", "kolom_tujuan",
                        "tipe_sql", "tabel_sumber", "nama_isian_sumber", "persetujuan", "status_json"))
        table.writerows(rows())


if __name__ == "__main__":
    main()
