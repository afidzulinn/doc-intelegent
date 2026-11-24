"""Deterministic synthetic Indonesian document generator for fixtures, calibration, RBAC canaries, EnronQA twins, and benchmarks.

Zero real citizen PII is ever used: all NIKs, KK numbers, names, addresses, and corporate policies are 100% synthetic.
"""

from __future__ import annotations

import io
import random
from typing import Any

import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas


FIRST_NAMES = [
    "BUDI", "SITI", "AHMAD", "DEWI", "RIZKY", "PUTRI", "HENDRA", "LESTARI",
    "FAJAR", "NURUL", "DIMAS", "KARTIKA", "AGUS", "RATNA", "WAHYU", "INDAH",
]
LAST_NAMES = [
    "SANTOSO", "WULANDARI", "PRATAMA", "KUSUMA", "SAPUTRA", "HANDAYANI",
    "WIBOWO", "PERMATASARI", "HIDAYAT", "SETIAWAN", "NUGROHO", "UTAMI",
]
CITIES = ["JAKARTA", "BANDUNG", "SURABAYA", "SEMARANG", "YOGYAKARTA", "MEDAN"]
STREETS = ["JL. MERDEKA", "JL. SUDIRMAN", "JL. DIPONEGORO", "JL. GATOT SUBROTO", "JL. PEMUDA"]


def _load_pil_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/consola.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _make_synthetic_nik(rng: random.Random, birth_day: int, birth_month: int, birth_year: int, female: bool = False) -> str:
    prov_kab_kec = rng.choice(["317101", "327302", "357804", "337401", "347105"])
    dd = birth_day + (40 if female else 0)
    yy = birth_year % 100
    seq = rng.randint(1, 99)
    return f"{prov_kab_kec}{dd:02d}{birth_month:02d}{yy:02d}{seq:04d}"


def generate_blurry_glare_skewed_ktp_image(
    seed: int = 42,
    skew_deg: float = 4.0,
    blurry: bool = True,
    glare: bool = True,
    ambiguous_nik: bool = False,
    canary_marker: str | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Generate a synthetic Indonesian e-KTP photo with optional camera skew, defocus blur, and specular glare."""
    rng = random.Random(seed)
    female = (seed % 2) == 1
    day = rng.randint(1, 28)
    month = rng.randint(1, 12)
    year = rng.randint(1975, 2003)
    nik = _make_synthetic_nik(rng, day, month, year, female=female)
    nama = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
    city = rng.choice(CITIES)
    tgl_display = f"{day:02d}-{month:02d}-{year:04d}"
    tgl_iso = f"{year:04d}-{month:02d}-{day:02d}"
    alamat = f"{rng.choice(STREETS)} NO. {rng.randint(1, 150)}"
    if canary_marker:
        alamat = f"{alamat} {canary_marker}"
    jenis_kelamin = "PEREMPUAN" if female else "LAKI-LAKI"
    agama = rng.choice(["ISLAM", "KRISTEN", "KATOLIK", "HINDU", "BUDDHA"])
    pekerjaan = rng.choice(["KARYAWAN SWASTA", "WIRASWASTA", "PEGAWAI NEGERI", "DOSEN"])

    width, height = 1000, 630
    card = Image.new("RGB", (width, height), color=(214, 234, 248))
    draw = ImageDraw.Draw(card)

    font_header = _load_pil_font(28)
    font_nik = _load_pil_font(32)
    font_body = _load_pil_font(22)

    draw.rectangle([12, 12, width - 12, height - 12], outline=(40, 80, 120), width=3)
    draw.text((310, 26), "PROVINSI DKI JAKARTA", fill=(15, 20, 30), font=font_header)
    draw.text((330, 62), f"KOTA {city}", fill=(15, 20, 30), font=font_header)

    draw.text((45, 118), "NIK", fill=(10, 10, 10), font=font_nik)
    draw.text((235, 118), f": {nik}", fill=(10, 10, 10), font=font_nik)

    rows = [
        ("Nama", nama),
        ("Tempat/Tgl Lahir", f"{city}, {tgl_display}"),
        ("Jenis Kelamin", jenis_kelamin),
        ("Alamat", alamat),
        ("    RT/RW", "004/008"),
        ("    Kel/Desa", "MENTENG"),
        ("    Kecamatan", "MENTENG"),
        ("Agama", agama),
        ("Status Perkawinan", "KAWIN"),
        ("Pekerjaan", pekerjaan),
        ("Kewarganegaraan", "WNI"),
        ("Berlaku Hingga", "SEUMUR HIDUP"),
    ]
    y = 172
    for label, val in rows:
        draw.text((45, y), label, fill=(20, 20, 20), font=font_body)
        draw.text((255, y), f": {val}", fill=(20, 20, 20), font=font_body)
        y += 35

    # Synthetic portrait placeholder box (geometric silhouette, never a real person)
    draw.rectangle([745, 150, 945, 410], fill=(180, 205, 225), outline=(60, 90, 120), width=2)
    draw.ellipse([805, 190, 885, 275], fill=(120, 145, 170))
    draw.rectangle([775, 290, 915, 395], fill=(120, 145, 170))
    draw.text((790, 425), city, fill=(20, 20, 20), font=font_body)

    if ambiguous_nik:
        # Add localized smudge/low-contrast band across the middle of the NIK digits to trigger crop review
        overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.rectangle([380, 116, 485, 155], fill=(214, 234, 248, 215))
        odraw.line([385, 136, 480, 136], fill=(30, 30, 30, 190), width=3)
        card = Image.alpha_composite(card.convert("RGBA"), overlay).convert("RGB")

    if glare:
        overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.ellipse([540, 60, 830, 290], fill=(255, 255, 255, 105))
        card = Image.alpha_composite(card.convert("RGBA"), overlay).convert("RGB")

    if blurry:
        card = card.filter(ImageFilter.GaussianBlur(radius=1.15))

    if abs(skew_deg) > 0.05:
        bg = Image.new("RGB", (width + 120, height + 120), color=(48, 52, 58))
        bg.paste(card, (60, 60))
        card = bg.rotate(skew_deg, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(48, 52, 58))

    buf = io.BytesIO()
    card.save(buf, format="PNG")
    truth = {
        "doc_type": "ktp",
        "nik": nik,
        "nama": nama,
        "tempat_lahir": city,
        "tanggal_lahir": tgl_iso,
        "jenis_kelamin": jenis_kelamin,
        "alamat": alamat,
        "agama": agama,
        "pekerjaan": pekerjaan,
        "kewarganegaraan": "WNI",
    }
    return buf.getvalue(), truth


def generate_dense_wrapped_kk_pdf(
    seed: int = 11,
    member_count: int = 4,
    multi_page: bool = False,
    canary_marker: str | None = None,
) -> tuple[bytes, list[dict[str, Any]]]:
    """Generate a synthetic Kartu Keluarga (KK) PDF with closely spaced rows, wrapped long names, and optional page break."""
    rng = random.Random(seed)
    no_kk = f"317101{rng.randint(10, 28):02d}{rng.randint(1, 12):02d}20{rng.randint(1000, 9999):04d}"
    members: list[dict[str, Any]] = []
    relations = ["KEPALA KELUARGA", "ISTRI", "ANAK", "ANAK", "ANAK", "FAMILI LAIN", "ORANG TUA"]

    for idx in range(member_count):
        female = idx == 1 or (idx > 1 and idx % 2 == 0)
        day = rng.randint(1, 28)
        month = rng.randint(1, 12)
        year = 1980 + idx * 6 if idx >= 2 else 1978 + idx * 2
        nik = _make_synthetic_nik(rng, day, month, year, female=female)
        if idx == 2:
            # Deliberately wrapped multi-word Indonesian name to test row association
            nama = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)} KUSUMAWARDHANA PUTRA"
        else:
            nama = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        city = rng.choice(CITIES)
        tgl_display = f"{day:02d}-{month:02d}-{year:04d}"
        tgl_iso = f"{year:04d}-{month:02d}-{day:02d}"
        members.append(
            {
                "row_index": idx + 1,
                "nama_lengkap": nama,
                "nik": nik,
                "jenis_kelamin": "PEREMPUAN" if female else "LAKI-LAKI",
                "tempat_lahir": city,
                "tanggal_lahir": tgl_iso,
                "tanggal_lahir_display": tgl_display,
                "agama": "ISLAM",
                "pendidikan": "SLTA/SEDERAJAT" if idx >= 2 else "DIPLOMA IV/STRATA I",
                "jenis_pekerjaan": "PELAJAR/MAHASISWA" if idx >= 2 else "KARYAWAN SWASTA",
                "status_hubungan": relations[min(idx, len(relations) - 1)],
            }
        )

    buf = io.BytesIO()
    page_w, page_h = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))

    chunks = [members] if not multi_page else [members[:3], members[3:]]
    for page_idx, page_members in enumerate(chunks):
        if page_idx > 0:
            c.showPage()
        c.setFont("Helvetica-Bold", 16)
        c.drawCentredString(page_w / 2, page_h - 40, "KARTU KELUARGA")
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(page_w / 2, page_h - 58, f"No. {no_kk}")

        c.setFont("Helvetica", 9)
        kepala = members[0]["nama_lengkap"]
        addr_text = f"Alamat: JL. MELATI RAYA NO. 12 {canary_marker or ''}".strip()
        c.drawString(40, page_h - 80, f"Nama Kepala Keluarga : {kepala}")
        c.drawString(40, page_h - 94, addr_text)
        c.drawString(450, page_h - 80, f"Susunan Keluarga Halaman {page_idx + 1}")

        # Table header
        col_x = [35, 60, 245, 365, 445, 535, 615, 685, 805]
        headers = [
            "No",
            "Nama Lengkap",
            "NIK",
            "Jenis Kelamin",
            "Tempat Lahir",
            "Tanggal Lahir",
            "Agama",
            "Jenis Pekerjaan",
        ]
        top_y = page_h - 118
        c.setFillColor(colors.HexColor("#E8EEF5"))
        c.rect(col_x[0], top_y - 20, col_x[-1] - col_x[0], 20, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 8.5)
        for hx, htitle in zip(col_x[:-1], headers):
            c.drawString(hx + 3, top_y - 14, htitle)

        cur_y = top_y - 20
        c.setFont("Helvetica", 8.5)
        for m in page_members:
            words = m["nama_lengkap"].split()
            if len(words) > 2:
                line1 = " ".join(words[:2])
                line2 = " ".join(words[2:])
                row_h = 26
            else:
                line1 = m["nama_lengkap"]
                line2 = ""
                row_h = 19

            bottom_y = cur_y - row_h
            c.rect(col_x[0], bottom_y, col_x[-1] - col_x[0], row_h, fill=0, stroke=1)
            for vx in col_x[1:-1]:
                c.line(vx, bottom_y, vx, cur_y)

            text_y = cur_y - 12
            c.drawString(col_x[0] + 4, text_y, str(m["row_index"]))
            c.drawString(col_x[1] + 4, text_y, line1)
            if line2:
                c.drawString(col_x[1] + 4, text_y - 10, line2)
            c.drawString(col_x[2] + 4, text_y, m["nik"])
            c.drawString(col_x[3] + 4, text_y, m["jenis_kelamin"])
            c.drawString(col_x[4] + 4, text_y, m["tempat_lahir"])
            c.drawString(col_x[5] + 4, text_y, m["tanggal_lahir_display"])
            c.drawString(col_x[6] + 4, text_y, m["agama"])
            c.drawString(col_x[7] + 4, text_y, m["jenis_pekerjaan"])
            cur_y = bottom_y

    c.save()
    return buf.getvalue(), members


def generate_digital_certificate_pdf(
    seed: int = 21,
    cert_no: str | None = None,
    issuer: str | None = None,
    cert_type: str | None = None,
    issue_date: str | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Generate a synthetic multi-section corporate certificate PDF with metadata labels and narrative sections."""
    rng = random.Random(seed)
    nomor = cert_no or f"CERT/ISO27001/2026/{rng.randint(100, 999)}"
    penerbit = issuer or "Lembaga Sertifikasi Sistem Informasi Nusantara (LSSIN)"
    jenis = cert_type or "Sertifikat Manajemen Keamanan Informasi"
    tanggal_iso = issue_date or f"2026-03-{rng.randint(10, 28):02d}"
    audit_cycle_months = rng.choice([6, 12])
    rpo_minutes = rng.choice([15, 30, 60])

    buf = io.BytesIO()
    w, h = A4
    c = canvas.Canvas(buf, pagesize=A4)

    # Page 1: Metadata + Section 1 & 2
    c.setFont("Helvetica-Bold", 18)
    c.drawCentredString(w / 2, h - 60, "SERTIFIKAT KOMPETENSI & KEPATUHAN")
    c.setFont("Helvetica", 11)
    c.drawString(60, h - 105, f"Jenis Sertifikat : {jenis}")
    c.drawString(60, h - 125, f"Nomor Sertifikat : {nomor}")
    c.drawString(60, h - 145, f"Penerbit : {penerbit}")
    c.drawString(60, h - 165, f"Tanggal Terbit : {tanggal_iso}")

    c.setFont("Helvetica-Bold", 12)
    c.drawString(60, h - 210, "1. Ruang Lingkup Sertifikasi")
    c.setFont("Helvetica", 10.5)
    sec1_lines = [
        "Dokumen sertifikat ini menyatakan bahwa unit Infrastruktur Dokumen Internal telah memenuhi",
        "persyaratan kontrol enkripsi penyimpanan privat, segregasi jaringan lokal tanpa akses internet",
        "keluar saat pemrosesan dokumen, serta pencatatan audit akses terpusat.",
    ]
    y = h - 230
    for ln in sec1_lines:
        c.drawString(60, y, ln)
        y -= 16

    c.setFont("Helvetica-Bold", 12)
    c.drawString(60, y - 16, "2. Ketentuan Evaluasi Berkala")
    c.setFont("Helvetica", 10.5)
    y -= 36
    sec2_lines = [
        f"Audit pengawasan wajib dilaksanakan setiap {audit_cycle_months} bulan sejak tanggal terbit {tanggal_iso}.",
        f"Target pemulihan data maksimum atau Recovery Point Objective (RPO) ditetapkan sebesar {rpo_minutes} menit",
        "dengan pencadangan terenkripsi lokal.",
    ]
    for ln in sec2_lines:
        c.drawString(60, y, ln)
        y -= 16

    # Page 2: Section 3 & 4 for multi-page citation verification
    c.showPage()
    c.setFont("Helvetica-Bold", 12)
    c.drawString(60, h - 65, "3. Persyaratan Penanganan Bukti Sumber")
    c.setFont("Helvetica", 10.5)
    y = h - 85
    for ln in [
        f"Setiap perubahan field hasil ekstraksi pada sertifikat bernomor {nomor} wajib melalui",
        "persetujuan peran Reviewer Kepatuhan dengan menyertakan alasan tertulis dan koordinat halaman.",
    ]:
        c.drawString(60, y, ln)
        y -= 16

    c.setFont("Helvetica-Bold", 12)
    c.drawString(60, y - 18, "4. Pembekuan dan Pencabutan")
    c.setFont("Helvetica", 10.5)
    y -= 38
    for ln in [
        "Sertifikat dapat dibekukan apabila ditemukan pelanggaran hak akses lintas divisi atau",
        "keterlambatan remediasi temuan kritikal lebih dari 14 hari kerja.",
    ]:
        c.drawString(60, y, ln)
        y -= 16

    c.save()
    truth = {
        "doc_type": "sertifikat",
        "jenis_sertifikat": jenis,
        "nomor_sertifikat": nomor,
        "penerbit": penerbit,
        "tanggal_terbit": tanggal_iso,
        "audit_cycle_months": audit_cycle_months,
        "rpo_minutes": rpo_minutes,
        "qa_pairs": [
            {
                "question": f"Berapa bulan siklus audit pengawasan untuk sertifikat {nomor}?",
                "expected_substring": f"{audit_cycle_months} bulan",
                "expected_page": 1,
            },
            {
                "question": f"Berapa hari batas remediasi temuan kritikal sebelum sertifikat {nomor} dibekukan?",
                "expected_substring": "14 hari kerja",
                "expected_page": 2,
            },
        ],
    }
    return buf.getvalue(), truth


def generate_mixed_digital_and_scan_pdf(seed: int = 7) -> tuple[bytes, dict[str, Any]]:
    """Create a 2-page hybrid PDF: Page 1 has a native digital text layer; Page 2 is a rasterized scanned image."""
    cert_bytes, cert_truth = generate_digital_certificate_pdf(seed=seed)
    ktp_png, ktp_truth = generate_blurry_glare_skewed_ktp_image(
        seed=seed + 100, skew_deg=2.0, blurry=False, glare=False
    )

    out_doc = fitz.open()
    cert_doc = fitz.open(stream=cert_bytes, filetype="pdf")
    out_doc.insert_pdf(cert_doc, from_page=0, to_page=0)
    cert_doc.close()

    # Page 2: pure image scan (zero text layer!)
    p2 = out_doc.new_page(width=595, height=842)
    p2.insert_image(fitz.Rect(40, 80, 555, 420), stream=ktp_png)

    raw = out_doc.tobytes()
    out_doc.close()
    return raw, {"cert_number": cert_truth["nomor_sertifikat"], "ktp_nik": ktp_truth["nik"]}


def generate_confidential_policy_pdf(
    seed: int = 9,
    workspace_label: str = "CORP-A",
    canary_code: str | None = None,
    sla_hours: int = 4,
) -> tuple[bytes, dict[str, Any]]:
    """Generate a synthetic CONFIDENTIAL internal SOP PDF (safe replacement for real confidential web docs)."""
    canary = canary_code or f"CANARY-{workspace_label}-SEC-{1000 + seed}"
    buf = io.BytesIO()
    w, h = A4
    c = canvas.Canvas(buf, pagesize=A4)

    c.setFont("Helvetica-Bold", 15)
    c.drawString(55, h - 55, f"DOKUMEN RAHASIA INTERNAL PERUSAHAAN ({workspace_label})")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(55, h - 75, "Klasifikasi: CONFIDENTIAL | Hanya untuk Peran Berizin Khusus")

    c.setFont("Helvetica-Bold", 12)
    c.drawString(55, h - 115, "1. Kebijakan Tanggap Insiden Keamanan Data")
    c.setFont("Helvetica", 10.5)
    lines = [
        f"Kode Referensi Internal: {canary}.",
        f"Seluruh insiden kebocoran kredensial pada ruang kerja {workspace_label} wajib dilaporkan",
        f"ke Tim Tanggap Insiden paling lambat dalam waktu {sla_hours} jam sejak terdeteksi.",
        "Kunci enkripsi cadangan dirotasi setiap 90 hari menggunakan modul kriptografi lokal.",
    ]
    y = h - 135
    for ln in lines:
        c.drawString(55, y, ln)
        y -= 16

    c.setFont("Helvetica-Bold", 12)
    c.drawString(55, y - 16, "2. Larangan Eksfiltrasi dan Retensi Cadangan")
    c.setFont("Helvetica", 10.5)
    y -= 36
    for ln in [
        "Dilarang keras mengirimkan salinan dokumen identitas karyawan ke layanan cloud eksternal.",
        "Arsip backup terenkripsi dimusnahkan otomatis setelah masa simpan 30 hari berakhir.",
    ]:
        c.drawString(55, y, ln)
        y -= 16

    c.save()
    return buf.getvalue(), {
        "doc_type": "dokumen_umum",
        "sensitivity": "confidential",
        "canary_code": canary,
        "sla_hours": sla_hours,
        "test_question": f"Berapa jam batas waktu pelaporan insiden kebocoran kredensial pada {workspace_label}?",
        "expected_answer_substring": f"{sla_hours} jam",
        "expected_page": 1,
    }


def generate_vidore_layout_pdf(
    seed: int = 33,
    *,
    max_vram_budget: str = "3584 MB",
    worker_timeout: int = 45,
) -> tuple[bytes, dict[str, Any]]:
    """Generate a ViDoRe-inspired visually structured PDF with multi-column callout boxes and a KPI matrix."""
    target_uptime = "99.95%"
    retention_days = 30

    buf = io.BytesIO()
    w, h = A4
    c = canvas.Canvas(buf, pagesize=A4)

    c.setFont("Helvetica-Bold", 15)
    c.drawString(50, h - 50, "LAPORAN ARSITEKTUR OPERASIONAL SISTEM LOKAL 2026")
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 68, "Dokumen Umum Teknis | Evaluasi Tata Letak Multi-Kolom dan Tabel")

    # Left callout box
    c.rect(50, h - 220, 235, 125, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(60, h - 115, "Kotak A: Anggaran Memori GPU")
    c.setFont("Helvetica", 9.5)
    c.drawString(60, h - 135, f"Batas alokasi VRAM produksi: {max_vram_budget}")
    c.drawString(60, h - 152, "Slot inferensi serentak: 1 slot aktif")
    c.drawString(60, h - 169, "Embedding dijalankan penuh pada CPU")

    # Right callout box
    c.rect(305, h - 220, 240, 125, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(315, h - 115, "Kotak B: Target Ketersediaan")
    c.setFont("Helvetica", 9.5)
    c.drawString(315, h - 135, f"Target SLA ketersediaan layanan: {target_uptime}")
    c.drawString(315, h - 152, f"Masa retensi backup terenkripsi: {retention_days} hari")
    c.drawString(315, h - 169, "Pemulihan indeks dilakukan per halaman")

    # Bottom KPI table on Page 2
    c.showPage()
    c.setFont("Helvetica-Bold", 12)
    c.drawString(50, h - 60, "Tabel Matriks Parameter Operasional")
    rows = [
        ("Komponen", "Konfigurasi Produksi", "Batas Ambang"),
        ("Antrean Worker", "PostgreSQL SKIP LOCKED", f"Timeout {worker_timeout} detik/halaman"),
        ("Pencarian Vektor", "Exact Cosine pgvector 384-dim", "Evaluasi HNSW bila p95 > 150 ms"),
        ("Penghapusan Data", "Wipe File + Crop + Chunk Aktif", f"Backup kedaluwarsa {retention_days} hari"),
    ]
    y = h - 90
    col_x = [50, 200, 390, 545]
    for r_idx, row in enumerate(rows):
        c.rect(col_x[0], y - 22, col_x[-1] - col_x[0], 22, stroke=1, fill=0)
        c.setFont("Helvetica-Bold" if r_idx == 0 else "Helvetica", 9.5)
        c.drawString(col_x[0] + 5, y - 15, row[0])
        c.drawString(col_x[1] + 5, y - 15, row[1])
        c.drawString(col_x[2] + 5, y - 15, row[2])
        y -= 22

    c.save()
    return buf.getvalue(), {
        "max_vram_budget": max_vram_budget,
        "target_uptime": target_uptime,
        "qa_pairs": [
            {
                "question": "Berapa batas alokasi VRAM produksi pada Kotak A laporan arsitektur?",
                "expected_substring": max_vram_budget,
                "expected_page": 1,
            },
            {
                "question": "Berapa detik batas ambang timeout per halaman pada antrean worker?",
                "expected_substring": f"{worker_timeout} detik",
                "expected_page": 2,
            },
        ],
    }


def generate_unrecognized_memo_pdf() -> bytes:
    """Generate an unstructured casual receipt/note that does not match KTP, KK, Certificate, or formal corporate SOP."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setFont("Helvetica", 11)
    c.drawString(72, 760, "Catatan Belanja Kantin Jumat Sore")
    c.drawString(72, 740, "2x Kopi Susu Gula Aren - Rp 36.000")
    c.drawString(72, 720, "1x Roti Bakar Cokelat - Rp 18.000")
    c.save()
    return buf.getvalue()
