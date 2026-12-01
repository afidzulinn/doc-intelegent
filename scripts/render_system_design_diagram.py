"""Render a clean, deterministic SVG + 300-DPI PNG system design diagram for DocIntel Lokal.

Follows corporate banking editorial styling (#F7F6F2 paper, #0F2942 deep navy, #9A4406 copper trust
boundary, #14532D verified green) with strict coordinate geometry so labels never collide.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.render_system_design_diagram
"""

from __future__ import annotations

from html import escape
from pathlib import Path
import shutil

import fitz

from app.config import REPO_ROOT

WIDTH = 1640
HEIGHT = 1080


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
    tip_x, tip_y = x2, y2
    base_x, base_y = x2 - ux * 9.5, y2 - uy * 9.5
    left = f"{base_x + px * 4.6:.1f},{base_y + py * 4.6:.1f}"
    right = f"{base_x - px * 4.6:.1f},{base_y - py * 4.6:.1f}"
    return f'<polygon points="{tip_x:.1f},{tip_y:.1f} {left} {right}" fill="{color}"/>'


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
    pill_w = max(76, len(label) * 7.2 + 16)
    pill = _rect(lx - pill_w / 2, ly - 13, pill_w, 20, fill="#FDFCFA", stroke=color, stroke_width=1.2, rx=4)
    txt = _text_lines(lx, ly + 1, [label], size=11, weight="700", fill=color, anchor="middle")
    return line_svg, f"{pill}\n{txt}"


def build_svg() -> str:
    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
        """
        <defs>
          <marker id="arrow-navy" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#0F2942"/>
          </marker>
          <marker id="arrow-copper" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#9A4406"/>
          </marker>
          <marker id="arrow-green" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#14532D"/>
          </marker>
        </defs>
        """,
        _rect(0, 0, WIDTH, HEIGHT, fill="#F7F6F2", stroke="none", rx=0),
        # Title banner
        _rect(28, 22, WIDTH - 56, 76, fill="#0F2942", stroke="#0F2942", rx=8),
        _text_lines(
            52,
            52,
            ["ARSITEKTUR SISTEM DOCINTEL LOKAL DAN PIPELINE RAG TERISOLASI (INDONESIA EXIMBANK)"],
            size=20,
            weight="700",
            fill="#FFFFFF",
        ),
        _text_lines(
            52,
            77,
            [
                "100% Loopback On-Premise (127.0.0.1)  |  Enkripsi Fernet AES-128-CBC + HMAC  |  PostgreSQL 16 NOBYPASSRLS  |  Silsilah Versi 0007"
            ],
            size=12.5,
            weight="400",
            fill="#D5E4F2",
            mono=True,
        ),
        # Outer Air-Gap Boundary
        _rect(
            28,
            114,
            WIDTH - 56,
            888,
            fill="#FDFCFA",
            stroke="#9A4406",
            stroke_width=2.2,
            rx=10,
            dash="9,6",
        ),
        _rect(48, 103, 624, 24, fill="#FEF3C7", stroke="#9A4406", stroke_width=1.3, rx=4),
        _text_lines(
            62,
            119,
            ["BATAS ISOLASI JARINGAN LOKAL: enable_offline_network_guard() memblokir soket non-loopback"],
            size=11,
            weight="700",
            fill="#78350F",
        ),
    ]

    # Column Swimlanes
    lanes = [
        (48, 142, 310, 840, "1. ANTARMUKA & GERBANG API", "#EEF2F6"),
        (386, 142, 376, 840, "2. INGEST CPU & EKSTRAKSI BERVERSI", "#EEF2F6"),
        (790, 142, 404, 840, "3. PENYIMPANAN RLS & BRANKAS", "#F3EFE6"),
        (1222, 142, 366, 840, "4. RETRIEVAL, GPU 4 GB, & EVALUASI", "#EEF2F6"),
    ]
    for lx, ly, lw, lh, ltitle, lfill in lanes:
        parts.append(_rect(lx, ly, lw, lh, fill=lfill, stroke="#CBD5E1", stroke_width=1.2, rx=8))
        parts.append(_text_lines(lx + 16, ly + 26, [ltitle], size=12, weight="700", fill="#0F2942"))

    # Column 1 Nodes
    parts.append(
        _node(
            64,
            182,
            278,
            154,
            "WEB SPA (app/web_static)",
            "Portal React + TypeScript",
            [
                "- 4 halaman: Dokumen, Chat SSE,",
                "  Evaluasi 1.7B/4B, Kalkulator Sizing",
                "- Satu akun demo (admin); izin",
                "  tetap dicek per permintaan",
                "- Aset disajikan lokal tanpa CDN luar",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            64,
            380,
            278,
            174,
            "FASTAPI + KEAMANAN (app/api.py)",
            "Gerbang Autentikasi & PII",
            [
                "- Validasi magic-byte PDF/PNG/JPEG",
                "- JWT + cek ulang izin saat streaming",
                "- mask_sensitive_field() menyamarkan",
                "  NIK & NPWP tanpa pii:read_unmasked",
                "- Cache-Control: no-store pada /api/v1",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            64,
            598,
            278,
            168,
            "PANEL KUALITAS & REVIEW",
            "Verifikasi Bukti & Interval Beta",
            [
                "- Buka crop terenkripsi sesuai hak akses",
                "- Tandai pemeriksaan sampel audit acak",
                "- Hitung batas bawah 95% Beta(1+s,1+f)",
                "- Pilah akurasi per versi skema & OCR",
                "- Ekspor dataset kurasi teredaksi PII",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            64,
            806,
            278,
            152,
            "KALKULATOR KAPASITAS A8",
            "Matriks Terukur vs Proyeksi",
            [
                "- Baca JSON/CSV benchmark yang sama",
                "  dengan laporan LaTeX & PDF",
                "- Label jujur: TERUKUR, PROYEKSI,",
                "  dan BELUM DIUJI (tanpa tebakan rasio)",
            ],
            accent="#0F2942",
        )
    )

    # Column 2 Nodes
    parts.append(
        _node(
            404,
            182,
            340,
            148,
            "ANTREAN WORKER (app/ingest_worker.py)",
            "Klaim Job & Batas Memori",
            [
                "- Klaim job via FOR UPDATE SKIP LOCKED",
                "- Batas waktu per halaman & pagar RSS",
                "- Checkpoint OCR per halaman (.ocr.enc)",
                "  agar retry idempoten tidak ulang dari 1",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            404,
            368,
            340,
            178,
            "INSPEKSI HALAMAN & OCR (app/ocr.py)",
            "Lapisan Teks PDF vs PP-OCRv5",
            [
                "- PDF digital diekstrak langsung (~5 ms)",
                "- Pindaian/foto: koreksi orientasi, skew,",
                "  dan PP-OCRv5 mobile di CPU (~6,15 dtk)",
                "- Baca ulang crop 2,5x pada field angka",
                "  wajib; selisih kirim ke perlu_verifikasi",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            404,
            584,
            340,
            182,
            "KLASIFIKASI & 14 SKEMA SERTIFIKAT",
            "Ekstraksi Terstruktur Berversi",
            [
                "- KTP (validasi NIK 16 digit) & tabel KK",
                "- 14 skema sertifikat Eximbank: SKA, CoA,",
                "  Inspeksi, Fitosanitari, Fumigasi, Kargo,",
                "  NIB, Halal, SNI, ISO, SVLK, RSPO, SHM,",
                "  dan Polis Penjaminan LPEI (0 salah_lolos)",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            404,
            804,
            340,
            154,
            "PEMOTONGAN & EMBEDDING CPU",
            "Chunker 384/48 + E5 Thread-Safe",
            [
                "- RecursiveCharacterTextSplitter 384 tok",
                "  dengan overlap 48 token + judul seksi",
                "- multilingual-e5-small (384 dimensi) CPU",
                "- Kunci tokenizer Rust aman konkurensi",
            ],
            accent="#0F2942",
        )
    )

    # Column 3 Nodes
    parts.append(
        _node(
            808,
            182,
            368,
            154,
            "BRANKAS BERKAS (EncryptedFileStore)",
            "Penyimpanan Terenkripsi Fernet",
            [
                "- AES-128-CBC + HMAC-SHA256 di disk lokal",
                "- Menyimpan berkas asli, checkpoint OCR,",
                "  dan gambar crop bukti per field/baris KK",
                "- Penghapusan menimpa byte nol sebelum",
                "  unlink berkas dari brankas",
            ],
            accent="#9A4406",
            bg="#FFFFFF",
        )
    )
    parts.append(
        _node(
            808,
            374,
            368,
            222,
            "POSTGRESQL 16 + FORCE RLS (docintel_app)",
            "Isolasi Tenant & Sensitivitas Data",
            [
                "- Koneksi runtime memakai peran NOBYPASSRLS",
                "- SET LOCAL app.tenant_id, allow_confidential,",
                "  dan allow_sensitive_pii di setiap sesi",
                "- Tabel: documents, document_versions,",
                "  extracted_fields, kk_members,",
                "  document_chunks (vector(384) + tsvector)",
                "- Publikasi versi baru bersifat atomik",
            ],
            accent="#0F2942",
            bg="#FFFFFF",
        )
    )
    parts.append(
        _node(
            808,
            632,
            368,
            172,
            "SILSILAH VERSI 0007 & JEJAK AUDIT",
            "Akuntabilitas Lintas Versi Aturan",
            [
                "- Mencatat schema_version, ocr_engine,",
                "  embedding_model, dan chunker_version",
                "- review_history menyimpan old_status,",
                "  value_changed, document_type_snapshot,",
                "  dan is_audit_sample (NIK/NPWP disamar)",
            ],
            accent="#14532D",
            bg="#FFFFFF",
        )
    )
    parts.append(
        _node(
            808,
            838,
            368,
            120,
            "AUDIT LOG & KURASI PELATIHAN",
            "audit_logs & rag_feedback",
            [
                "- Mencatat login, baca dokumen, buka crop,",
                "  kutipan RAG, cabut izin, dan hapus berkas",
                "- Redaksi log otomatis untuk NIK & NPWP",
            ],
            accent="#9A4406",
            bg="#FFFFFF",
        )
    )

    # Column 4 Nodes
    parts.append(
        _node(
            1240,
            182,
            330,
            174,
            "PENCARIAN HYBRID (app/retrieval.py)",
            "Lookup Field & RRF k=60",
            [
                "- Deteksi intent terstruktur menjawab",
                "  langsung dari field terverifikasi",
                "- Hybrid RAG menggabungkan kemiripan",
                "  kosinus pgvector + ts_rank_cd FTS",
                "- Reduksi konteks scr_medium hemat token",
            ],
            accent="#0F2942",
        )
    )
    parts.append(
        _node(
            1240,
            396,
            330,
            188,
            "SLOT TUNGGAL GPU 4 GB (llama-server)",
            "Inferensi Qwen3 Terikat Bukti",
            [
                "- Qwen3-4B-Q4_K_M (~2,5 GB) atau 1.7B",
                "  berjalan lokal via llama.cpp HTTP",
                "- Kapasitas terukur RTX 3050 4 GB:",
                "  0,58 req/dtk (~35 req/mnt) p95 <= 3 dtk",
                "- exclusive_eval_lock mengatur tukar",
                "  model berurutan tanpa tabrakan VRAM",
            ],
            accent="#9A4406",
        )
    )
    parts.append(
        _node(
            1240,
            624,
            330,
            168,
            "GERBANG BUKTI & STREAMING SSE",
            "Anti-Halusinasi & Cek Ulang Izin",
            [
                "- Alirkan delta token selama generasi",
                "- Verifikasi ID kutipan & overlap isi;",
                "  bila gagal kirim event reset + status",
                "  bukti_tidak_cukup tanpa menebak",
                "- Tolak hasil jika izin dicabut saat jalan",
            ],
            accent="#14532D",
        )
    )
    parts.append(
        _node(
            1240,
            828,
            330,
            130,
            "EVALUASI DATA DEMO (eval_runs)",
            "Perbandingan Terisolasi & E2E",
            [
                "- Mode model (bukti identik) vs end-to-end",
                "- Filter demo_only=True mencegah dokumen",
                "  nasabah masuk ke ringkasan ground truth",
            ],
            accent="#0F2942",
        )
    )

    # Arrows connecting the components cleanly along lane gutters with zero crossings
    arrow_specs = [
        # Browser -> FastAPI
        _arrow([(203, 336), (203, 378)], color="#0F2942", label="HTTP / SSE", lx=203, ly=357),
        # FastAPI -> Review/Quality
        _arrow([(203, 554), (203, 596)], color="#14532D", label="PATCH review", lx=203, ly=575),
        # FastAPI -> Queue (upload)
        _arrow([(342, 430), (372, 430), (372, 240), (402, 240)], color="#0F2942", label="Unggah", lx=372, ly=320),
        # Worker -> OCR -> Extract -> Embed
        _arrow([(574, 330), (574, 366)], color="#0F2942"),
        _arrow([(574, 546), (574, 582)], color="#9A4406"),
        _arrow([(574, 766), (574, 802)], color="#14532D"),
        # OCR/Extract -> Vault (crops & checkpoints)
        _arrow([(744, 256), (806, 256)], color="#9A4406", label=".enc", lx=775, ly=256),
        # Extract & Embed -> PostgreSQL RLS publish_version
        _arrow([(744, 650), (775, 650), (775, 480), (806, 480)], color="#0F2942", label="Publikasi", lx=775, ly=568),
        _arrow([(744, 880), (775, 880), (775, 520), (806, 520)], color="#0F2942"),
        # Review Panel -> review_history (0007) routed cleanly via dedicated bottom gutter y=970
        _arrow(
            [(342, 710), (366, 710), (366, 970), (796, 970), (796, 720), (806, 720)],
            color="#14532D",
            dash="6,4",
            label="Jejak review 0007",
            lx=580,
            ly=970,
        ),
        # PostgreSQL RLS -> Hybrid Retrieval
        _arrow([(1176, 460), (1208, 460), (1208, 270), (1238, 270)], color="#0F2942", label="RLS SQL", lx=1208, ly=365),
        # Hybrid Retrieval -> GPU 4 GB -> Evidence Gate -> Eval/Client
        _arrow([(1405, 356), (1405, 394)], color="#0F2942"),
        _arrow([(1405, 584), (1405, 622)], color="#9A4406"),
        _arrow([(1405, 792), (1405, 826)], color="#14532D", dash="6,4"),
    ]
    parts.extend(line_svg for line_svg, _ in arrow_specs)
    parts.extend(pill_svg for _, pill_svg in arrow_specs if pill_svg)

    # Bottom Legend
    parts.append(_rect(28, 1016, WIDTH - 56, 44, fill="#FFFFFF", stroke="#CBD5E1", stroke_width=1.2, rx=6))
    parts.append(
        _text_lines(
            48,
            1043,
            [
                "Legenda Alur:   Garis Biru Tua = Alur Data Dokumen & Query Utama   |   Garis Tembaga = Batas Keamanan, Enkripsi Fernet & Slot GPU   |   Garis Hijau Putus = Verifikasi & Umpan Balik Audit"
            ],
            size=12,
            weight="600",
            fill="#1E293B",
        )
    )

    parts.append("</svg>")
    return "\n".join(parts)


def render_diagram(
    svg_path: Path | None = None,
    png_path: Path | None = None,
    artifact_copy_path: Path | None = None,
) -> tuple[Path, Path]:
    docs_dir = REPO_ROOT / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_svg = svg_path or (docs_dir / "system-design-arsitektur.svg")
    out_png = png_path or (docs_dir / "system-design-arsitektur.png")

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
    svg_f, png_f = render_diagram()
    print(f"Saved SVG -> {svg_f}")
    print(f"Saved PNG -> {png_f}")
