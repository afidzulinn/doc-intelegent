"""Fetch and build the 61-document baseline dataset package in `dataset/`:

1. 30 synthetic KTP PNGs + 30 paired JSONs streamed from `ktp_flat_v1.tar.gz`
   (`cloverxion/KTP-INDONESIA-INDONESIAN-ID-CARD-DUMMY-24K` on Hugging Face).
2. 10 fictional KK PDFs + 10 JSONs modeled on official Blanko F-1.09 (printed page 42
   of Lampiran Permendagri 109/2019), featuring varying member counts, long wrapped names,
   empty optional columns, and adjacent similar-name pairs to test OCR row-swap errors.
3. 20 synthetic certificates from QVISTA (`data.mendeley.com/datasets/wfgsjhsnwn/1`):
   2 distinct `1500 x 1060` PNGs from each of `Template01`..`Template10`.
4. 1 public Standar Pelayanan PDF (`dukcapil.slemankab.go.id`).

Total baseline documents = 30 + 10 + 20 + 1 = 61 documents.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import fitz
from huggingface_hub import hf_hub_url
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = REPO_ROOT / "dataset"
KTP_DIR = DATASET_DIR / "ktp"
KK_DIR = DATASET_DIR / "kk"
CERT_DIR = DATASET_DIR / "sertifikat"
SP_DIR = DATASET_DIR / "standar_pelayanan"
REF_DIR = DATASET_DIR / "_references"

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) docintel-baseline61/1.0"}

SUMEDANG_PERMENDAGRI_URL = (
    "https://disdukcapil.sumedangkab.go.id/public/index.php/regulasi/downloadreg/"
    "eyJpdiI6IjhDU1ZOMzNUemg1ZktmdmptU0lHK0E9PSIsInZhbHVlIjoiR1E1VFJQZDJReUxLMkhiK1ZvOHhEUT09Iiwi"
    "bWFjIjoiMjJjMzE0MGZhNTc5YTc1MTJhNWE0NTM4YjNjZmJlNTlhMGQxMTUzMjc0NDI5ZjQ4ZjliYzdhNzBlNzAzMzk5OCIsInRhZyI6IiJ9"
)
BPK_PERMENDAGRI_URL = "https://peraturan.bpk.go.id/Download/129842/Permendagri%20109%20Tahun%202019.pdf"
QVISTA_META_URL = "https://data.mendeley.com/public-api/datasets/wfgsjhsnwn/files?folder_id=root&version=1"
STANDAR_PELAYANAN_URL = "https://dukcapil.slemankab.go.id/wp-content/uploads/2023/06/PANDUAN-SP-pdf.pdf"
SEVEN_ZIP = Path("C:/Program Files/7-Zip/7z.exe")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _download_bytes(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _download_to_file_resumable(url: str, dest: Path, expected_size: int | None = None, timeout: int = 600) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    existing = dest.stat().st_size if dest.exists() else 0
    if expected_size and existing == expected_size:
        print(f"[ok] Cached archive already complete ({existing / 1e6:.1f} MB): {dest}", flush=True)
        return

    req_headers = dict(HEADERS)
    mode = "wb"
    if existing > 0 and (expected_size is None or existing < expected_size):
        req_headers["Range"] = f"bytes={existing}-"
        mode = "ab"
        print(f"[..] Resuming download from {existing / 1e6:.1f} MB -> {dest} ...", flush=True)
    else:
        print(f"[..] Downloading to {dest} ...", flush=True)

    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if mode == "ab" and getattr(resp, "status", 200) != 206:
            # Server ignored Range header; restart cleanly
            mode = "wb"
        with open(dest, mode) as out:
            shutil.copyfileobj(resp, out, length=1024 * 1024)


def _extract_ktp_truth_fields(raw_json: dict[str, Any]) -> dict[str, Any]:
    """Normalize ground-truth NIK, nama, and tanggal_lahir from cloverxion KTP JSON annotations."""
    tf = raw_json.get("text_fields") or {}

    def pick(*keys: str) -> str | None:
        for k, v in tf.items():
            k_low = k.lower()
            if any(cand in k_low for cand in keys):
                txt = (v.get("text") if isinstance(v, dict) else str(v)).strip()
                txt = txt.lstrip(":").strip()
                if txt:
                    return txt
        return None

    nik = pick("nik_value", "nik")
    nama = pick("nama_value", "nama")
    ttl = pick("ttl_value", "tempat_tgl_lahir", "lahir_value", "lahir")
    tgl_iso = None
    if ttl:
        m = re.search(r"(\d{2})[-/](\d{2})[-/](\d{4})", ttl)
        if m:
            tgl_iso = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return {
        "nik": nik,
        "nama": nama,
        "tempat_tgl_lahir_raw": ttl,
        "tanggal_lahir": tgl_iso,
    }


def prepare_30_ktp() -> list[dict[str, Any]]:
    KTP_DIR.mkdir(parents=True, exist_ok=True)
    existing_pngs = sorted(KTP_DIR.glob("*.png"))
    if len(existing_pngs) == 30 and all((KTP_DIR / f"{p.stem}.json").exists() for p in existing_pngs):
        print("[ok] 30 KTP PNG + 30 JSON already present in dataset/ktp/")
    else:
        for old in KTP_DIR.glob("*"):
            old.unlink()
        url = hf_hub_url(
            repo_id="cloverxion/KTP-INDONESIA-INDONESIAN-ID-CARD-DUMMY-24K",
            filename="ktp_flat_v1.tar.gz",
            repo_type="dataset",
        )
        print("[..] Streaming 30 distinct PNG + JSON pairs from ktp_flat_v1.tar.gz ...")
        labels_by_img: dict[str, bytes] = {}
        saved_pairs = 0
        seen_hashes: set[str] = set()

        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=180) as resp:
            with tarfile.open(fileobj=resp, mode="r|gz") as tf:
                for member in tf:
                    if not member.isfile():
                        continue
                    fname = Path(member.name).name
                    if fname.endswith(".json"):
                        fobj = tf.extractfile(member)
                        if fobj is not None:
                            raw_b = fobj.read()
                            try:
                                meta = json.loads(raw_b.decode("utf-8"))
                                img_name = meta.get("image_name") or (Path(fname).stem + ".png")
                                labels_by_img[img_name] = raw_b
                            except Exception:
                                pass
                    elif fname.endswith(".png") and fname in labels_by_img:
                        fobj = tf.extractfile(member)
                        if fobj is None:
                            continue
                        png_bytes = fobj.read()
                        digest = _sha256(png_bytes)
                        if digest in seen_hashes:
                            continue
                        seen_hashes.add(digest)
                        stem = Path(fname).stem
                        (KTP_DIR / f"{stem}.png").write_bytes(png_bytes)
                        (KTP_DIR / f"{stem}.json").write_bytes(labels_by_img[fname])
                        saved_pairs += 1
                        if saved_pairs >= 30:
                            break

        if saved_pairs != 30:
            raise RuntimeError(f"Expected 30 KTP pairs, got {saved_pairs}")
        print(f"[ok] Saved {saved_pairs} KTP PNG+JSON pairs -> {KTP_DIR}")

    records = []
    for png_path in sorted(KTP_DIR.glob("*.png")):
        json_path = KTP_DIR / f"{png_path.stem}.json"
        raw_json = json.loads(json_path.read_text(encoding="utf-8"))
        norm = _extract_ktp_truth_fields(raw_json)
        records.append(
            {
                "category": "ktp",
                "file": str(png_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "annotation_file": str(json_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "sha256": _sha256(png_path.read_bytes()),
                "source": "https://huggingface.co/datasets/cloverxion/KTP-INDONESIA-INDONESIAN-ID-CARD-DUMMY-24K",
                "ground_truth": norm,
            }
        )
    return records


def _fetch_blanko_f109() -> tuple[Path, dict[str, Any]]:
    REF_DIR.mkdir(parents=True, exist_ok=True)
    blanko_out = REF_DIR / "blanko_f109_page42.pdf"
    meta_out = REF_DIR / "blanko_f109_source.json"
    if blanko_out.exists() and meta_out.exists():
        cached_meta = json.loads(meta_out.read_text(encoding="utf-8"))
        if cached_meta.get("extracted_pdf_page_number_1based") == 42:
            return blanko_out, cached_meta

    pdf_bytes = None
    used_url = ""
    sumedang_note = None
    try:
        print("[..] Trying Disdukcapil Sumedang Lampiran Permendagri 109/2019 URL ...", flush=True)
        pdf_bytes = _download_bytes(SUMEDANG_PERMENDAGRI_URL, timeout=30)
        if not pdf_bytes.startswith(b"%PDF-"):
            raise ValueError("Response is not a PDF")
        used_url = SUMEDANG_PERMENDAGRI_URL
    except Exception as exc:
        sumedang_note = f"{type(exc).__name__}: {exc}"
        print(
            f"[warn] Sumedang URL unavailable ({sumedang_note}); falling back to official JDIH BPK RI Permendagri 109/2019 PDF ...",
            flush=True,
        )
        pdf_bytes = _download_bytes(BPK_PERMENDAGRI_URL, timeout=120)
        used_url = BPK_PERMENDAGRI_URL

    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    # Printed page 42 in Berita Negara RI 2019 No. 1790 corresponds to 1-based page 42 (0-based index 41).
    # Verify "-42-" or F-1.09 on pages 39..46 first before falling back to index 41.
    chosen_idx = min(41, doc.page_count - 1)
    for idx in range(max(0, 38), min(doc.page_count, 48)):
        txt = doc[idx].get_text("text").upper()
        if "-42-" in txt or "- 42 -" in txt or ("F-1.09" in txt and idx >= 35):
            chosen_idx = idx
            break

    single = fitz.open()
    single.insert_pdf(doc, from_page=chosen_idx, to_page=chosen_idx)
    page_text_sample = doc[chosen_idx].get_text("text")[:600]
    embedded_images = len(doc[chosen_idx].get_images(full=True))
    rect = doc[chosen_idx].rect
    single.save(str(blanko_out))
    single.close()
    total_pages = doc.page_count
    doc.close()

    source_meta = {
        "requested_url": SUMEDANG_PERMENDAGRI_URL,
        "sumedang_status_note": sumedang_note,
        "resolved_url": used_url,
        "regulation_sha256": _sha256(pdf_bytes),
        "regulation_total_pages": total_pages,
        "extracted_pdf_page_index_0based": chosen_idx,
        "extracted_pdf_page_number_1based": chosen_idx + 1,
        "embedded_image_count": embedded_images,
        "page_size_pt": [round(rect.width, 1), round(rect.height, 1)],
        "page_text_excerpt": page_text_sample,
    }
    meta_out.write_text(json.dumps(source_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[ok] Extracted Blanko F-1.09 (printed page {chosen_idx + 1}/{total_pages}, images={embedded_images}) -> {blanko_out}", flush=True)
    return blanko_out, source_meta


SIMILAR_NAME_PAIRS = [
    ("AHMAD FAUZAN PRATAMA", "AHMAD FAUZI PRATAMA"),
    ("SITI NURHALIZA PUTRI", "SITI NURHASANAH PUTRI"),
    ("MUHAMMAD RIZKY SAPUTRA", "MUHAMMAD RIZQI SAPUTRA"),
    ("DEWI KARTIKA WULANDARI", "DEWI SARTIKA WULANDARI"),
    ("BAGUS ADITYA NUGROHO", "BAGAS ADITYA NUGROHO"),
    ("RATNA PERMATA SARI", "RATIH PERMATA SARI"),
    ("HENDRA WIJAYA KUSUMA", "HENDRI WIJAYA KUSUMA"),
    ("PUTRI AYU LESTARI", "PUTRI ANGGUN LESTARI"),
    ("FAJAR RAMADHAN HIDAYAT", "FAJRI RAMADHAN HIDAYAT"),
    ("DIAN KUSUMA WARDHANI", "DINA KUSUMA WARDHANI"),
]

LONG_WRAPPED_NAMES = [
    "RADEN MUHAMMAD ADITYA KUSUMAWARDHANA PRATAMA",
    "ANAK AGUNG GEDE SURYA PRATAMA KUSUMA",
    "SITI FATIMAH AZZAHRA PERMATASARI NUGROHO",
    "TENGKU SYARIFAH AULIA RAHMAWATI PUTRI",
    "GREGORIUS ALEXANDER HENDRAWAN WIBISONO",
    "MUHAMMAD ZULFIKAR ALFARIZI HIDAYATULLAH",
    "NI LUH PUTU MAHARANI KUSUMA DEWI",
    "CHRISTOPHER JONATHAN HALOMOAN SIMANJUNTAK",
    "ANDI TENRI PADAUNGI SULolipu MAPPANYUKKI".upper(),
    "DYAH AYU PRAMESWARI KUSUMANINGRUM UTAMI",
]


def prepare_10_kk_f109() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    KK_DIR.mkdir(parents=True, exist_ok=True)
    blanko_path, blanko_meta = _fetch_blanko_f109()

    member_counts = [2, 3, 4, 4, 5, 5, 6, 6, 7, 8]
    cities = ["BANDUNG", "SUMEDANG", "JAKARTA", "SEMARANG", "SURABAYA", "YOGYAKARTA", "BOGOR", "MALANG", "SOLO", "MEDAN"]
    records = []

    for kk_idx in range(10):
        rng = random.Random(900 + kk_idx)
        m_count = member_counts[kk_idx]
        no_kk = f"3211{rng.randint(10, 26):02d}{rng.randint(1, 28):02d}{rng.randint(1, 12):02d}20{1001 + kk_idx:04d}"
        sim_a, sim_b = SIMILAR_NAME_PAIRS[kk_idx]
        long_name = LONG_WRAPPED_NAMES[kk_idx]
        city = cities[kk_idx]

        members: list[dict[str, Any]] = []
        for r_i in range(m_count):
            # Ensure adjacent similar names on rows 1 & 2 (or 2 & 3 when >=3 members), plus 1 long wrapped name
            if m_count == 2:
                nama = sim_a if r_i == 0 else sim_b
            else:
                if r_i == 0:
                    nama = long_name
                elif r_i == 1:
                    nama = sim_a
                elif r_i == 2:
                    nama = sim_b
                else:
                    nama = f"{rng.choice(['DIMAS', 'LESTARI', 'WAHYU', 'INDAH', 'AGUS', 'NURUL'])} {rng.choice(['SETIAWAN', 'UTAMI', 'HANDAYANI', 'WIBOWO'])}"

            female = any(tok in nama for tok in ("SITI", "DEWI", "RATNA", "RATIH", "PUTRI", "DIAN", "DINA", "NI", "DYAH", "SYARIFAH", "LESTARI", "INDAH", "NURUL"))
            day = rng.randint(1, 28)
            month = rng.randint(1, 12)
            year = (1975 + r_i * 2) if r_i < 2 else (2001 + r_i * 2)
            dd_nik = day + (40 if female else 0)
            nik = f"321101{dd_nik:02d}{month:02d}{year % 100:02d}{10 + r_i + kk_idx * 10:04d}"
            tgl_disp = f"{day:02d}-{month:02d}-{year:04d}"
            tgl_iso = f"{year:04d}-{month:02d}-{day:02d}"

            # Optional columns deliberately empty ("-" / "") per F-1.09 spec
            gelar_depan = "" if r_i != 0 or kk_idx % 3 != 0 else "Drs."
            gelar_belakang = ""
            no_paspor = "-" if r_i % 2 == 0 else ""
            no_kitap = ""

            members.append(
                {
                    "row_index": r_i + 1,
                    "nama_lengkap": nama,
                    "gelar_depan": gelar_depan,
                    "gelar_belakang": gelar_belakang,
                    "nik": nik,
                    "jenis_kelamin": "PEREMPUAN" if female else "LAKI-LAKI",
                    "tempat_lahir": city,
                    "tanggal_lahir": tgl_iso,
                    "tanggal_lahir_display": tgl_disp,
                    "agama": "ISLAM",
                    "pendidikan": "SLTA/SEDERAJAT" if r_i >= 2 else "DIPLOMA IV/STRATA I",
                    "jenis_pekerjaan": "PELAJAR/MAHASISWA" if r_i >= 2 else "KARYAWAN SWASTA",
                    "golongan_darah": "-" if r_i % 2 == 1 else "O",
                    "status_perkawinan": "KAWIN TERCATAT" if r_i < 2 and m_count > 2 else "BELUM KAWIN",
                    "tanggal_perkawinan": "12-06-2000" if r_i < 2 and m_count > 2 else "-",
                    "status_hubungan": "KEPALA KELUARGA" if r_i == 0 else ("ISTRI" if r_i == 1 and m_count > 2 and female else "ANAK"),
                    "kewarganegaraan": "WNI",
                    "no_paspor": no_paspor,
                    "no_kitap": no_kitap,
                    "nama_ayah": "SUDIRMAN HADI",
                    "nama_ibu": "AMINAH SARI",
                }
            )

        # Render faithful F-1.09 A4 Landscape Kartu Keluarga document (Permendagri 109/2019)
        pdf_path = KK_DIR / f"kk_f109_{kk_idx + 1:02d}.pdf"
        json_path = KK_DIR / f"kk_f109_{kk_idx + 1:02d}.json"

        buf = io.BytesIO()
        page_w, page_h = landscape(A4)
        c = canvas.Canvas(buf, pagesize=(page_w, page_h))

        # Code F-1.09 box in top-right per Permendagri 109/2019
        c.setFont("Helvetica-Bold", 9)
        c.rect(page_w - 88, page_h - 34, 52, 16, stroke=1, fill=0)
        c.drawCentredString(page_w - 62, page_h - 29, "F-1.09")

        c.setFont("Helvetica-Bold", 16)
        c.drawCentredString(page_w / 2, page_h - 38, "KARTU KELUARGA")
        c.setFont("Helvetica-Bold", 12)
        c.drawCentredString(page_w / 2, page_h - 54, f"No. {no_kk}")

        c.setFont("Helvetica", 8.5)
        c.drawString(35, page_h - 74, f"Nama Kepala Keluarga : {members[0]['nama_lengkap']}")
        c.drawString(35, page_h - 86, f"Alamat               : JL. PRABU GEUSAN ULUN NO. {10 + kk_idx}")
        c.drawString(35, page_h - 98, "RT/RW                : 002/005")
        c.drawString(520, page_h - 74, f"Desa/Kelurahan : KOTA KULON")
        c.drawString(520, page_h - 86, f"Kecamatan      : SUMEDANG SELATAN")
        c.drawString(520, page_h - 98, f"Kabupaten/Kota : {city}")

        # Upper Table (F-1.09 columns: No, Nama Lengkap, NIK, Jenis Kelamin, Tempat Lahir, Tanggal Lahir, Agama, Pendidikan, Jenis Pekerjaan, Gol. Darah)
        col_x = [35, 56, 245, 360, 435, 520, 595, 650, 745, 812]
        headers_top = [
            "No",
            "Nama Lengkap",
            "NIK",
            "Jenis Kelamin",
            "Tempat Lahir",
            "Tanggal Lahir",
            "Agama",
            "Pendidikan",
            "Jenis Pekerjaan",
        ]
        top_y = page_h - 112
        c.setFillColor(colors.HexColor("#EFEFEF"))
        c.rect(col_x[0], top_y - 18, col_x[-1] - col_x[0], 18, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 7.8)
        for hx, htitle in zip(col_x[:-1], headers_top):
            c.drawString(hx + 2, top_y - 12, htitle)

        cur_y = top_y - 18
        c.setFont("Helvetica", 7.8)
        for m in members:
            words = m["nama_lengkap"].split()
            if len(words) > 3:
                line1 = " ".join(words[:3])
                line2 = " ".join(words[3:])
                row_h = 24
            else:
                line1 = m["nama_lengkap"]
                line2 = ""
                row_h = 17

            bottom_y = cur_y - row_h
            c.rect(col_x[0], bottom_y, col_x[-1] - col_x[0], row_h, fill=0, stroke=1)
            for vx in col_x[1:-1]:
                c.line(vx, bottom_y, vx, cur_y)

            ty = cur_y - 11
            c.drawString(col_x[0] + 3, ty, str(m["row_index"]))
            c.drawString(col_x[1] + 3, ty, line1)
            if line2:
                c.drawString(col_x[1] + 3, ty - 9, line2)
            c.drawString(col_x[2] + 3, ty, m["nik"])
            c.drawString(col_x[3] + 3, ty, m["jenis_kelamin"])
            c.drawString(col_x[4] + 3, ty, m["tempat_lahir"])
            c.drawString(col_x[5] + 3, ty, m["tanggal_lahir_display"])
            c.drawString(col_x[6] + 3, ty, m["agama"])
            c.drawString(col_x[7] + 3, ty, m["pendidikan"][:16])
            c.drawString(col_x[8] + 3, ty, m["jenis_pekerjaan"][:14])
            cur_y = bottom_y

        # Lower Table (F-1.09 optional/civil columns: No, Status Perkawinan, Tanggal Perkawinan, Status Hubungan, Kewarganegaraan, No. Paspor [empty], No. KITAP [empty], Ayah, Ibu)
        low_top = cur_y - 12
        low_x = [35, 56, 155, 240, 355, 425, 505, 585, 698, 812]
        low_headers = [
            "No",
            "Status Kawin",
            "Tgl Kawin",
            "Status Hubungan",
            "WN",
            "No. Paspor",
            "No. KITAP",
            "Nama Ayah",
            "Nama Ibu",
        ]
        c.setFillColor(colors.HexColor("#EFEFEF"))
        c.rect(low_x[0], low_top - 16, low_x[-1] - low_x[0], 16, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 7.5)
        for hx, htitle in zip(low_x[:-1], low_headers):
            c.drawString(hx + 2, low_top - 11, htitle)

        ly = low_top - 16
        c.setFont("Helvetica", 7.5)
        for m in members:
            by = ly - 15
            c.rect(low_x[0], by, low_x[-1] - low_x[0], 15, fill=0, stroke=1)
            for vx in low_x[1:-1]:
                c.line(vx, by, vx, ly)
            ty = ly - 10
            c.drawString(low_x[0] + 3, ty, str(m["row_index"]))
            c.drawString(low_x[1] + 3, ty, m["status_perkawinan"])
            c.drawString(low_x[2] + 3, ty, m["tanggal_perkawinan"])
            c.drawString(low_x[3] + 3, ty, m["status_hubungan"])
            c.drawString(low_x[4] + 3, ty, m["kewarganegaraan"])
            c.drawString(low_x[5] + 3, ty, m["no_paspor"])
            c.drawString(low_x[6] + 3, ty, m["no_kitap"])
            c.drawString(low_x[7] + 3, ty, m["nama_ayah"])
            c.drawString(low_x[8] + 3, ty, m["nama_ibu"])
            ly = by

        c.save()
        pdf_bytes = buf.getvalue()
        pdf_path.write_bytes(pdf_bytes)
        gt = {
            "form_code": "F-1.09",
            "reference_blanko": str(blanko_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "no_kk": no_kk,
            "member_count": m_count,
            "similar_name_pair": [sim_a, sim_b],
            "long_wrapped_name": long_name,
            "members": members,
        }
        json_path.write_text(json.dumps(gt, indent=2, ensure_ascii=False), encoding="utf-8")
        records.append(
            {
                "category": "kk",
                "file": str(pdf_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "annotation_file": str(json_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                "sha256": _sha256(pdf_bytes),
                "member_count": m_count,
                "source": blanko_meta["resolved_url"],
            }
        )

    print(f"[ok] Generated 10 F-1.09 dummy KK PDFs (members={member_counts}) -> {KK_DIR}")
    return records, blanko_meta


def prepare_20_qvista_certificates() -> list[dict[str, Any]]:
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    existing = sorted(CERT_DIR.glob("*.png"))
    if len(existing) == 20:
        valid_dims = True
        for p in existing:
            with Image.open(p) as im:
                if im.size != (1500, 1060):
                    valid_dims = False
                    break
        if valid_dims:
            print("[ok] 20 QVISTA 1500x1060 PNG certificates already present in dataset/sertifikat/")
            return [
                {
                    "category": "sertifikat",
                    "file": str(p.relative_to(REPO_ROOT)).replace("\\", "/"),
                    "sha256": _sha256(p.read_bytes()),
                    "dimensions": [1500, 1060],
                    "template": p.name.split("__")[0],
                    "source": "https://data.mendeley.com/datasets/wfgsjhsnwn/1",
                }
                for p in existing
            ]

    if not SEVEN_ZIP.exists():
        raise FileNotFoundError(f"7-Zip not found at {SEVEN_ZIP}")

    for old in CERT_DIR.glob("*"):
        old.unlink()

    meta_raw = json.loads(_download_bytes(QVISTA_META_URL, timeout=45).decode("utf-8"))
    dl_url = meta_raw[0]["content_details"]["download_url"]
    expected_size = int(meta_raw[0].get("size") or 0) or None

    cache_dir = DATASET_DIR / "_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    rar_path = cache_dir / "CertificateDataset.rar"

    # Adopt any interrupted partial RAR from previous temp dirs so we don't re-download 400+ MB
    for leftover in sorted(DATASET_DIR.glob("tmp*")):
        if not leftover.is_dir():
            continue
        cand = leftover / "CertificateDataset.rar"
        if cand.exists() and (not rar_path.exists() or cand.stat().st_size > rar_path.stat().st_size):
            shutil.move(str(cand), str(rar_path))
        shutil.rmtree(leftover, ignore_errors=True)

    _download_to_file_resumable(dl_url, rar_path, expected_size=expected_size, timeout=900)
    print(f"[ok] Ready RAR ({rar_path.stat().st_size / 1e6:.1f} MB). Listing archive entries ...", flush=True)

    with tempfile.TemporaryDirectory(dir=str(cache_dir)) as tmpdir:
        proc = subprocess.run(
            [str(SEVEN_ZIP), "l", "-slt", str(rar_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        entries_by_tpl: dict[str, list[str]] = {f"Template{i:02d}": [] for i in range(1, 11)}
        all_pngs: list[str] = []
        for line in proc.stdout.splitlines():
            if line.startswith("Path = "):
                rel = line[len("Path = ") :].strip()
                if not rel.lower().endswith(".png"):
                    continue
                all_pngs.append(rel)
                norm_rel = rel.replace("\\", "/")
                for idx in range(1, 11):
                    t_key = f"Template{idx:02d}"
                    if re.search(rf"(?i)(?:^|/|_|-|\b)template[_ -]?0?{idx}(?:\b|_|/|\.)", norm_rel):
                        entries_by_tpl[t_key].append(rel)
                        break

        if any(len(v) == 0 for v in entries_by_tpl.values()):
            print(f"[warn] Sample PNG paths in RAR: {all_pngs[:15]}", flush=True)

        records: list[dict[str, Any]] = []
        probe_dir = Path(tmpdir) / "probe"
        probe_dir.mkdir(exist_ok=True)

        for idx in range(1, 11):
            t_key = f"Template{idx:02d}"
            candidates = sorted(entries_by_tpl[t_key])
            candidates.sort(key=lambda p: (0 if "1500" in p else 1, p))
            picked_for_tpl = 0
            seen_hashes: set[str] = set()

            batch_size = 12
            for start in range(0, len(candidates), batch_size):
                if picked_for_tpl >= 2:
                    break
                batch = candidates[start : start + batch_size]
                for f in probe_dir.glob("*"):
                    if f.is_file():
                        f.unlink()
                subprocess.run(
                    [str(SEVEN_ZIP), "e", "-y", f"-o{probe_dir}", str(rar_path), *batch],
                    capture_output=True,
                    check=True,
                )
                for extracted in sorted(probe_dir.glob("*.png")):
                    with Image.open(extracted) as im:
                        dims = im.size
                    if dims != (1500, 1060):
                        continue
                    raw_b = extracted.read_bytes()
                    digest = _sha256(raw_b)
                    if digest in seen_hashes:
                        continue
                    seen_hashes.add(digest)
                    dest_name = f"{t_key}__{picked_for_tpl + 1:02d}__{extracted.name}"
                    dest_path = CERT_DIR / dest_name
                    dest_path.write_bytes(raw_b)
                    records.append(
                        {
                            "category": "sertifikat",
                            "file": str(dest_path.relative_to(REPO_ROOT)).replace("\\", "/"),
                            "sha256": digest,
                            "dimensions": [1500, 1060],
                            "template": t_key,
                            "source": "https://data.mendeley.com/datasets/wfgsjhsnwn/1",
                        }
                    )
                    picked_for_tpl += 1
                    if picked_for_tpl >= 2:
                        break

            if picked_for_tpl != 2:
                raise RuntimeError(f"Could only find {picked_for_tpl}/2 1500x1060 PNGs for {t_key}")

        print(f"[ok] Extracted 20 QVISTA 1500x1060 certificates (Template01..Template10 x 2) -> {CERT_DIR}", flush=True)

    shutil.rmtree(cache_dir, ignore_errors=True)
    return records


def prepare_1_standar_pelayanan() -> dict[str, Any]:
    SP_DIR.mkdir(parents=True, exist_ok=True)
    dest = SP_DIR / "standar_pelayanan_publik.pdf"
    if not dest.exists():
        print("[..] Downloading public Standar Pelayanan PDF ...")
        raw = _download_bytes(STANDAR_PELAYANAN_URL, timeout=90)
        if not raw.startswith(b"%PDF-"):
            raise RuntimeError("Downloaded Standar Pelayanan file is not a valid PDF")
        dest.write_bytes(raw)
        print(f"[ok] Saved Standar Pelayanan PDF ({len(raw) / 1024:.1f} KB) -> {dest}")

    raw_bytes = dest.read_bytes()
    doc = fitz.open(stream=raw_bytes, filetype="pdf")
    pages = doc.page_count
    doc.close()
    return {
        "category": "standar_pelayanan",
        "file": str(dest.relative_to(REPO_ROOT)).replace("\\", "/"),
        "sha256": _sha256(raw_bytes),
        "page_count": pages,
        "source": STANDAR_PELAYANAN_URL,
    }


def main() -> None:
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    ktp_records = prepare_30_ktp()
    kk_records, blanko_meta = prepare_10_kk_f109()
    cert_records = prepare_20_qvista_certificates()
    sp_record = prepare_1_standar_pelayanan()

    all_docs = [*ktp_records, *kk_records, *cert_records, sp_record]
    assert len(all_docs) == 61, f"Expected 61 baseline documents, got {len(all_docs)}"

    manifest = {
        "package_name": "baseline-61-indonesia-docintel",
        "total_documents": len(all_docs),
        "counts_by_category": {
            "ktp": len(ktp_records),
            "kk": len(kk_records),
            "sertifikat": len(cert_records),
            "standar_pelayanan": 1,
        },
        "blanko_f109_reference": blanko_meta,
        "documents": all_docs,
    }
    manifest_path = DATASET_DIR / "manifest_61.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[done] Baseline package verified: {len(all_docs)} documents indexed in {manifest_path}")


if __name__ == "__main__":
    main()
