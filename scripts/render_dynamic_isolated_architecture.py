"""Render the target isolated, high-volume, dynamic scan architecture diagram for Eximbank.

Illustrates how the system scales cleanly inside an air-gapped bank network when thousands of dynamic
scanned PDFs and images arrive continuously (priority vs bulk queues, decoupled OCR worker pool vs
GPU LLM serving, object vault vs partitioned partial-HNSW PostgreSQL RLS, version superseding, and
strict PII boundary).

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.render_dynamic_isolated_architecture
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import shutil

import fitz

from app.config import REPO_ROOT

WIDTH = 1680
HEIGHT = 1120


def _rect(
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: str = "#FFFFFF",
    stroke: str = "#CBD5E1",
    stroke_width: float = 1.5,
    rx: float = 8,
    dash: str | None = None,
) -> str:
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{stroke_width}"{dash_attr}/>'
    )


def _text_lines(
    x: float,
    y: float,
    lines: list[str],
    *,
    size: float = 13,
    weight: str = "400",
    fill: str = "#14202E",
    line_height: float = 18,
    anchor: str = "start",
    mono: bool = False,
) -> str:
    family = "Consolas, 'Courier New', monospace" if mono else "'Segoe UI', Calibri, Arial, sans-serif"
    out = []
    for idx, line in enumerate(lines):
        yy = y + idx * line_height
        out.append(
            f'<text x="{x}" y="{yy}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{escape(line)}</text>'
        )
    return "\n".join(out)


def _node(
    x: float,
    y: float,
    w: float,
    h: float,
    tag: str,
    title: str,
    bullets: list[str],
    *,
    accent: str = "#0F2942",
    bg: str = "#FFFFFF",
) -> str:
    parts = [
        _rect(x, y, w, h, fill=bg, stroke="#94A3B8", stroke_width=1.4, rx=7),
        f'<rect x="{x}" y="{y}" width="{w}" height="6" rx="3" fill="{accent}"/>',
        _text_lines(x + 14, y + 24, [tag], size=10.5, weight="700", fill=accent, mono=True),
        _text_lines(x + 14, y + 43, [title], size=14.5, weight="700", fill="#0F2942"),
        _text_lines(x + 14, y + 65, bullets, size=12, weight="400", fill="#334155", line_height=17),
    ]
    return "\n".join(parts)


def _arrowhead_polygon(p_prev: tuple[float, float], p_end: tuple[float, float], color: str) -> str:
    x1, y1 = p_prev
    x2, y2 = p_end
    dx, dy = x2 - x1, y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length < 1e-6:
        return ""
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    base_x, base_y = x2 - ux * 9.5, y2 - uy * 9.5
    left = f"{base_x + px * 4.6:.1f},{base_y + py * 4.6:.1f}"
    right = f"{base_x - px * 4.6:.1f},{base_y - py * 4.6:.1f}"
    return f'<polygon points="{x2:.1f},{y2:.1f} {left} {right}" fill="{color}"/>'


def _arrow(
    points: list[tuple[float, float]],
    *,
    color: str = "#0F2942",
    width: float = 2.2,
    dash: str | None = None,
    label: str | None = None,
    lx: float = 0,
    ly: float = 0,
) -> tuple[str, str]:
    pts = " ".join(f"{px},{py}" for px, py in points)
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    poly = (
        f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{width}" '
        f'stroke-linejoin="round" stroke-linecap="round"{dash_attr}/>'
    )
    head = _arrowhead_polygon(points[-2], points[-1], color) if len(points) >= 2 else ""
    line_svg = f"{poly}\n{head}"
    if not label:
        return line_svg, ""
    pill_w = max(78, len(label) * 7.2 + 16)
    pill = _rect(lx - pill_w / 2, ly - 13, pill_w, 20, fill="#FDFCFA", stroke=color, stroke_width=1.2, rx=4)
    txt = _text_lines(lx, ly + 1, [label], size=11, weight="700", fill=color, anchor="middle")
    return line_svg, f"{pill}\n{txt}"


def build_svg() -> str:
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
        _rect(0, 0, WIDTH, HEIGHT, fill="#F7F6F2", stroke="none", rx=0),
        # Banner
        _rect(28, 22, WIDTH - 56, 76, fill="#0F2942", stroke="#0F2942", rx=8),
        _text_lines(
            52,
            52,
            ["ARSITEKTUR SKALA PRODUKSI TERISOLASI UNTUK DOKUMEN SCAN DINAMIS (EXIMBANK)"],
            size=20,
            weight="700",
            fill="#FFFFFF",
        ),
        _text_lines(
            52,
            77,
            [
                "Air-Gapped VLAN Internal  |  Antrean Prioritas vs Massal  |  Pool OCR Terpisah dari GPU Chat  |  Siklus Versi Dinamis & Pelindungan PII"
            ],
            size=12.2,
            weight="400",
            fill="#D5E4F2",
            mono=True,
        ),
        # Air-Gap Perimeter
        _rect(28, 114, WIDTH - 56, 926, fill="#FDFCFA", stroke="#9A4406", stroke_width=2.3, rx=10, dash="10,6"),
        _rect(48, 103, 772, 24, fill="#FEF3C7", stroke="#9A4406", stroke_width=1.3, rx=4),
        _text_lines(
            62,
            119,
            ["PERIMETER JARINGAN TERISOLASI BANK (TANPA INTERNET KELUAR; UPDATE MODEL VIA PAKET BERTANDA TANGAN)"],
            size=11,
            weight="700",
            fill="#78350F",
        ),
    ]

    lanes = [
        (48, 142, 336, 878, "1. SUMBER DINAMIS & ANTREAN", "#EEF2F6"),
        (416, 142, 382, 878, "2. POOL OCR & PEMECAH BUNDEL", "#EEF2F6"),
        (830, 142, 412, 878, "3. PENYIMPANAN SKALA BESAR & VERSI", "#F3EFE6"),
        (1274, 142, 358, 878, "4. GPU CHAT TERPISAH & PENJAGA PII", "#EEF2F6"),
    ]
    for lx, ly, lw, lh, ltitle, lfill in lanes:
        parts.append(_rect(lx, ly, lw, lh, fill=lfill, stroke="#CBD5E1", stroke_width=1.2, rx=8))
        parts.append(_text_lines(lx + 16, ly + 26, [ltitle], size=12, weight="700", fill="#0F2942"))

    # Lane 1
    parts.append(
        _node(
            64,
            182,
            304,
            168,
            "SUMBER BERKAS MASUK HARIAN",
            "PDF Scan, Foto, & Revisi Dokumen",
            [
                "- Unggahan langsung petugas di Portal Web",
                "- Mesin scanner cabang (bundel 50-200 hal)",
                "- Sinkronisasi DMS / Core Trade Finance",
                "  via Outbox / folder SFTP internal",
                "- Format: PDF teks, PDF scan, PNG, JPEG",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            64,
            390,
            304,
            174,
            "GERBANG MASUK & DEDUPLIKASI",
            "Validasi Magic-Byte & Sidik SHA-256",
            [
                "- Cek ukuran, batas halaman, & tipe asli",
                "- Hash SHA-256 cegah proses ulang berkas",
                "  identik yang dikirim dua kali",
                "- Tautkan revisi (adendum L/C, polis baru)",
                "  ke document_id induk sebagai v2, v3...",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            64,
            604,
            304,
            188,
            "DUA JALUR ANTREAN (PRIORITAS)",
            "Transaksi Aktif vs Backfill Arsip",
            [
                "- Jalur Cepat (P1): berkas L/C & klaim",
                "  hari itu langsung diambil worker utama",
                "- Jalur Massal (P2): ribuan scan historis",
                "  diproses tanpa memacetkan jalur P1",
                "- Dead-Letter Queue (DLQ) untuk scan rusak",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            64,
            830,
            304,
            166,
            "PEMBARUAN OFFLINE TERKENDALI",
            "Staging Paket Model & Aturan Skema",
            [
                "- Bobot model GGUF/OCR/E5 dibawa lewat",
                "  media internal bertanda tangan SHA-256",
                "- Versi aturan dicatat (0007) agar akurasi",
                "  sebelum & sesudah update terukur bersih",
            ],
            accent="#0F2942",
        )
    )

    # Lane 2
    parts.append(
        _node(
            434,
            182,
            346,
            174,
            "INSPEKSI & PEMECAH BUNDEL HALAMAN",
            "Router Halaman Cepat vs Halaman Scan",
            [
                "- Tiap halaman PDF diperiksa mandiri:",
                "  lapisan teks asli diekstrak ~5 ms/hal",
                "- Hanya halaman gambar/pindaian yang",
                "  dikirim ke Pool OCR (hemat CPU 60-80%)",
                "- Checkpoint terenkripsi per halaman",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            434,
            396,
            346,
            188,
            "POOL WORKER OCR HORIZONTAL (32-64 vCPU)",
            "PP-OCRv5 Paralel & Koreksi Gambar",
            [
                "- Skalakan jumlah worker CPU independen",
                "  sesuai target halaman scan per jam",
                "- Koreksi rotasi 90/180, kemiringan (skew),",
                "  dan silau sebelum pengenalan teks",
                "- Baca ulang crop 2,5x pada angka krusial",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            434,
            624,
            346,
            180,
            "DETEKTOR PII & 14 SKEMA SERTIFIKAT",
            "Klasifikasi Per Halaman & Penanda PII",
            [
                "- Kenali segmen KTP, KK, 14 jenis sertifikat,",
                "  SOP, dan perjanjian di dalam satu bundel",
                "- Satu halaman KTP/NPWP otomatis menaikkan",
                "  status berkas menjadi sensitive_pii",
                "- Nilai meragukan masuk perlu_verifikasi",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            434,
            840,
            346,
            156,
            "EMBEDDING & PENYEGARAN INDEKS",
            "Chunker 384/48 + E5 Multi-Worker",
            [
                "- Potong klausa naratif beserta judul bab",
                "- Vektor 384-dim dibuat di pool CPU worker",
                "  tanpa mengganggu kartu GPU untuk Chat",
            ],
            accent="#0F2942",
        )
    )

    # Lane 3
    parts.append(
        _node(
            848,
            182,
            376,
            178,
            "PENYIMPANAN OBJEK TERENKRIPSI (SAN / MINIO)",
            "Brankas Berkas Scan Ratusan GB - TB",
            [
                "- PDF scan besar & crop PNG disimpan di",
                "  luar tabel DB agar backup DB tetap cepat",
                "- Enkripsi AES/Fernet per objek; kunci",
                "  dikelola lewat KMS/HSM internal bank",
                "- Hapus permanen menimpa nol berkas fisik",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            848,
            398,
            376,
            214,
            "SIKLUS HIDUP VERSI DINAMIS (POSTGRESQL HA)",
            "Publikasi Atomik v1 -> v2 & Supersede",
            [
                "- Saat dokumen revisi selesai di-OCR:",
                "  v2 langsung aktif, v1 menjadi superseded",
                "  (is_active = false) dalam 1 transaksi",
                "- Chat hanya mengutip versi aktif terbaru;",
                "  versi lama tetap tersimpan untuk audit",
                "- RLS NOBYPASSRLS mengisolasi antar-unit",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            848,
            648,
            376,
            182,
            "INDEKS SKALA JUTAAN POTONGAN",
            "Partial HNSW + GIN FTS + Partisi",
            [
                "- Indeks HNSW pgvector & GIN tsvector",
                "  dipasang parsial (WHERE is_active = true)",
                "  agar revisi lama tidak memperlambat cari",
                "- Iterative HNSW scan menjaga hasil top-k",
                "  tetap utuh setelah disaring izin RLS",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            848,
            864,
            376,
            132,
            "AUDIT LOG, RETENSI, & SAMPEL BETA",
            "Jejak Kepatuhan OJK & UU PDP",
            [
                "- Catat siapa membuka dokumen/crop PII",
                "- Pantau batas bawah 95% Beta dari sampel",
                "  audit acak pada dokumen asli nasabah",
            ],
            accent="#9A4406",
        )
    )

    # Lane 4
    parts.append(
        _node(
            1292,
            182,
            322,
            182,
            "RETRIEVAL HYBRID CEPAT (< 50 MS)",
            "Lookup Terstruktur + RRF + Reranker",
            [
                "- Pertanyaan nomor/tanggal/plafon dijawab",
                "  langsung dari tabel field terverifikasi",
                "- Pertanyaan isi polis/SOP menggabungkan",
                "  vektor HNSW + kata kunci eksak (RRF)",
                "- Kebal dari antrean OCR yang sedang padat",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            1292,
            402,
            322,
            196,
            "POOL GPU CHAT DEDIKASI (L40S / H100)",
            "Runtime vLLM / SGLang Konkuren",
            [
                "- Kartu GPU khusus melayani pertanyaan",
                "  analis secara paralel (PagedAttention)",
                "- Prefix caching menghemat waktu baca",
                "  instruksi sistem berulang",
                "- Tetap responsif walau ribuan scan masuk",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            1292,
            636,
            322,
            188,
            "PELINDUNG PII & GERBANG ANTI-TEBAK",
            "Masking Otomatis & Kutipan Wajib",
            [
                "- Petugas biasa melihat NIK/NPWP disamar",
                "  (************0007) & crop KTP dikunci",
                "- Hanya peran pii:read_unmasked (KYC)",
                "  yang diizinkan membuka halaman PII asli",
                "- Tolak jawab bila bukti tidak mendukung",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            1292,
            860,
            322,
            136,
            "PENGGUNA INTERNAL EXIMBANK",
            "Analis Kredit, Reviewer KYC, & Risiko",
            [
                "- Klik kutipan langsung membuka halaman",
                "  dan kotak sumber sesuai hak akses",
                "- Pencabutan izin berlaku seketika",
            ],
            accent="#0F2942",
        )
    )

    arrow_specs = [
        # Lane 1 vertical
        _arrow([(216, 350), (216, 388)], color="#0F2942", label="Berkas baru", lx=216, ly=369),
        _arrow([(216, 564), (216, 602)], color="#9A4406", label="SHA-256 lolos", lx=216, ly=583),
        # Queue -> Inspector (Lane 1 -> Lane 2)
        _arrow([(368, 680), (400, 680), (400, 260), (432, 260)], color="#0F2942", label="P1 / P2", lx=400, ly=460),
        # Lane 2 vertical
        _arrow([(607, 356), (607, 394)], color="#9A4406", label="Halaman scan", lx=607, ly=375),
        _arrow([(607, 584), (607, 622)], color="#14532D"),
        _arrow([(607, 804), (607, 838)], color="#0F2942"),
        # Lane 2 -> Lane 3 (Vault & Atomic Publish)
        _arrow([(780, 260), (846, 260)], color="#9A4406", label=".enc", lx=813, ly=260),
        _arrow([(780, 710), (814, 710), (814, 505), (846, 505)], color="#0F2942", label="v2 aktif", lx=814, ly=605),
        _arrow([(780, 918), (814, 918), (814, 740), (846, 740)], color="#14532D"),
        # Lane 3 vertical (Versions -> Partial Index)
        _arrow([(1036, 612), (1036, 646)], color="#0F2942"),
        # Lane 3 -> Lane 4 (Index -> Hybrid Retrieval)
        _arrow([(1224, 730), (1258, 730), (1258, 270), (1290, 270)], color="#0F2942", label="Aktif + RLS", lx=1258, ly=500),
        # Lane 4 vertical
        _arrow([(1453, 364), (1453, 400)], color="#0F2942"),
        _arrow([(1453, 598), (1453, 634)], color="#9A4406"),
        _arrow([(1453, 824), (1453, 858)], color="#14532D"),
        # Audit trail feedback along bottom channel y=1004
        _arrow(
            [(1292, 930), (1264, 930), (1264, 1004), (1036, 1004), (1036, 998)],
            color="#9A4406",
            dash="6,4",
            label="Audit akses & review",
            lx=1150,
            ly=1004,
        ),
    ]
    parts.extend(line_svg for line_svg, _ in arrow_specs)
    parts.extend(pill_svg for _, pill_svg in arrow_specs if pill_svg)

    # Legend
    parts.append(_rect(28, 1054, WIDTH - 56, 44, fill="#FFFFFF", stroke="#CBD5E1", stroke_width=1.2, rx=6))
    parts.append(
        _text_lines(
            48,
            1081,
            [
                "Prinsip Kunci:  (1) Pool CPU OCR terpisah dari GPU Chat agar banjir scan tidak memperlambat tanya-jawab   |   (2) Indeks parsial is_active=true menjaga kecepatan saat revisi dinamis   |   (3) PII terkunci berlapis"
            ],
            size=11.8,
            weight="600",
            fill="#1E293B",
        )
    )
    parts.append("</svg>")
    return "\n".join(parts)


def render_dynamic_diagram(
    svg_path: Path | None = None,
    png_path: Path | None = None,
    artifact_copy_path: Path | None = None,
) -> tuple[Path, Path]:
    docs_dir = REPO_ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_svg = svg_path or (docs_dir / "arsitektur-skala-dinamis-terisolasi.svg")
    out_png = png_path or (docs_dir / "arsitektur-skala-dinamis-terisolasi.png")

    svg_content = build_svg()
    out_svg.write_text(svg_content, encoding="utf-8")

    with fitz.open(stream=svg_content.encode("utf-8"), filetype="svg") as doc:
        pix = doc[0].get_pixmap(dpi=216, alpha=False)
        out_png.write_bytes(pix.tobytes("png"))

    if artifact_copy_path is not None:
        artifact_copy_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(out_png, artifact_copy_path)

    return out_svg, out_png


if __name__ == "__main__":
    svg_f, png_f = render_dynamic_diagram()
    print(f"Saved SVG -> {svg_f}")
    print(f"Saved PNG -> {png_f}")
