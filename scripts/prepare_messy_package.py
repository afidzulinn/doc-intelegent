"""Build test package 2 ("messy"): the documents a bank really receives, derived offline from package 1.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.prepare_messy_package

Output goes to dataset/messy/ with manifest_messy.json. Everything is generated locally with a fixed
seed from dataset/manifest_61.json, so no network access is needed and reruns are byte-stable for
the image and Office files.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import zipfile
from pathlib import Path
from typing import Any

import cv2
import fitz
import numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.config import REPO_ROOT
from app.eximbank_cases import generate_export_certificate_pdf

SEED = 2026
SOURCE_MANIFEST = REPO_ROOT / "dataset" / "manifest_61.json"
OUT_DIR = REPO_ROOT / "dataset" / "messy"

KTP_VARIANTS = ("foto_perspektif", "miring", "buram", "silau", "terpotong", "resolusi_rendah")

CT = '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


# ---------------------------------------------------------------- Office builders (also used by tests)
def _ooxml_zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in {"[Content_Types].xml": CT, **parts}.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, body)
    return buf.getvalue()


def make_docx(paragraphs: list[str], table: list[list[str]] | None = None) -> bytes:
    """Minimal valid WordprocessingML: plain paragraphs plus an optional table."""
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    if table:
        rows = "".join(
            "<w:tr>" + "".join(f"<w:tc><w:p><w:r><w:t>{c}</w:t></w:r></w:p></w:tc>" for c in row) + "</w:tr>" for row in table
        )
        body += f"<w:tbl>{rows}</w:tbl>"
    return _ooxml_zip({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})


def make_xlsx(rows: list[list[str]], sheet_name: str = "Neraca") -> bytes:
    """Minimal valid SpreadsheetML with one sheet and shared strings."""
    shared = "".join(f"<si><t>{c}</t></si>" for row in rows for c in row)
    xml_rows, n = "", 0
    for r_idx, row in enumerate(rows, start=1):
        cells = ""
        for c_idx, _ in enumerate(row):
            cells += f'<c r="{chr(65 + c_idx)}{r_idx}" t="s"><v>{n}</v></c>'
            n += 1
        xml_rows += f'<row r="{r_idx}">{cells}</row>'
    return _ooxml_zip(
        {
            "xl/workbook.xml": f'<workbook {S} {R}><sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
            "xl/sharedStrings.xml": f"<sst {S}>{shared}</sst>",
            "xl/worksheets/sheet1.xml": f"<worksheet {S}><sheetData>{xml_rows}</sheetData></worksheet>",
        }
    )


# ---------------------------------------------------------------- image distortions
def distort_ktp(img: np.ndarray, variant: str, rng: random.Random) -> np.ndarray:
    h, w = img.shape[:2]
    if variant == "foto_perspektif":
        pad = 70
        canvas_img = np.full((h + 2 * pad, w + 2 * pad, 3), (rng.randint(60, 110), rng.randint(70, 120), rng.randint(80, 130)), np.uint8)
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        jitter = lambda: rng.randint(-28, 28)  # noqa: E731
        dst = np.float32([[pad + jitter(), pad + jitter()], [pad + w + jitter(), pad + jitter()], [pad + w + jitter(), pad + h + jitter()], [pad + jitter(), pad + h + jitter()]])
        warped = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (w + 2 * pad, h + 2 * pad), dst=canvas_img, borderMode=cv2.BORDER_TRANSPARENT)
        return warped
    if variant == "miring":
        angle = rng.choice([-1, 1]) * rng.uniform(5.0, 9.0)
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        cos, sin = abs(m[0, 0]), abs(m[0, 1])
        nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
        m[0, 2] += nw / 2 - w / 2
        m[1, 2] += nh / 2 - h / 2
        return cv2.warpAffine(img, m, (nw, nh), borderValue=(235, 235, 235))
    if variant == "buram":
        k = rng.choice([5, 7])
        return cv2.GaussianBlur(img, (k, k), 0)
    if variant == "silau":
        overlay = np.zeros((h, w), np.float32)
        cv2.circle(overlay, (rng.randint(int(w * 0.35), int(w * 0.75)), rng.randint(int(h * 0.3), int(h * 0.7))), int(h * 0.38), 1.0, -1)
        overlay = cv2.GaussianBlur(overlay, (0, 0), h * 0.16)[..., None]
        return np.clip(img.astype(np.float32) * (1 - 0.75 * overlay) + 255 * 0.75 * overlay, 0, 255).astype(np.uint8)
    if variant == "terpotong":
        return img[: int(h * 0.94), int(w * 0.03) :].copy()
    if variant == "resolusi_rendah":
        small = cv2.resize(img, (int(w * 0.55), int(h * 0.55)), interpolation=cv2.INTER_AREA)
        ok, enc = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 38])
        return cv2.imdecode(enc, cv2.IMREAD_COLOR)
    raise ValueError(variant)


def scan_effect(img: np.ndarray, rng: random.Random) -> np.ndarray:
    """Flatbed-scan look: slight skew, grey cast, sensor noise."""
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), rng.choice([-1, 1]) * rng.uniform(0.8, 1.8), 1.0)
    out = cv2.warpAffine(img, m, (w, h), borderValue=(250, 250, 250))
    noise = np.random.default_rng(rng.randint(0, 2**31)).normal(0, 6, out.shape)
    return np.clip(out.astype(np.float32) * 0.96 + noise, 0, 255).astype(np.uint8)


def _png_bytes(img: np.ndarray) -> bytes:
    ok, enc = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("PNG encode failed")
    return enc.tobytes()


# ---------------------------------------------------------------- PDFs
def _text_pdf(title: str, lines: list[str]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    _, h = A4
    c.setFont("Helvetica-Bold", 13)
    c.drawString(50, h - 60, title)
    c.setFont("Helvetica", 10.5)
    y = h - 92
    for line in lines:
        c.drawString(50, y, line)
        y -= 18
    c.showPage()
    c.save()
    return buf.getvalue()


UNSTAMPED_MEMOS: list[tuple[str, str, list[str], str]] = [
    (
        "memo-kredit-pt-samudra.pdf",
        "MEMO ANALISIS KREDIT PT SAMUDRA REMPAH NUSANTARA",
        ["Usulan plafon pembiayaan modal kerja ekspor sebesar Rp 12 miliar, tenor 12 bulan.", "Agunan berupa persediaan lada putih dan piutang dagang senilai Rp 15 miliar.", "Rasio utang terhadap ekuitas debitur 1,8 kali per Desember 2025."],
        "confidential",
    ),
    (
        "notulen-komite-pembiayaan.pdf",
        "NOTULEN RAPAT KOMITE PEMBIAYAAN 14 JANUARI 2026",
        ["Komite menyetujui restrukturisasi fasilitas PT Bahtera Kopi dengan perpanjangan 6 bulan.", "Suku bunga efektif disesuaikan menjadi 8,25 persen per tahun.", "Keputusan berlaku setelah debitur melunasi tunggakan bunga bulan berjalan."],
        "confidential",
    ),
    (
        "surat-penawaran-fasilitas.pdf",
        "SURAT PENAWARAN FASILITAS PEMBIAYAAN EKSPOR",
        ["Kepada PT Tirta Kakao Lestari, NPWP 01.234.567.8-901.000.", "Fasilitas ditawarkan sebesar USD 750.000 dengan jaminan asuransi ekspor.", "Pencairan dilakukan ke No. Rekening: 1230045678901 atas nama debitur."],
        "sensitive_pii",
    ),
    (
        "ringkasan-uji-tuntas.pdf",
        "RINGKASAN UJI TUNTAS CALON DEBITUR",
        ["Direktur utama calon debitur ber-NIK 3208111303687480 tidak tercatat dalam daftar hitam.", "Laporan keuangan tiga tahun terakhir telah diaudit dengan opini wajar.", "Risiko utama adalah konsentrasi pembeli tunggal di pasar Belanda."],
        "sensitive_pii",
    ),
    (
        "catatan-kunjungan-nasabah.pdf",
        "CATATAN KUNJUNGAN LAPANGAN GUDANG NASABAH",
        ["Kapasitas gudang terpakai 70 persen, kondisi penyimpanan baik.", "Stok tercatat 420 ton biji kakao fermentasi siap kapal.", "Disarankan pemasangan alat pemadam tambahan sebelum pencairan tahap kedua."],
        "confidential",
    ),
]


# ---------------------------------------------------------------- QA for the standar pelayanan PDF
def _qa(question: str, answer: str, page: int | None, kind: str) -> dict[str, Any]:
    return {"question": question, "ground_truth": answer, "expected_pages": [page] if page else [], "kind": kind, "answerable": page is not None}


SP_QA: list[dict[str, Any]] = [
    _qa("Apa produk pelayanan dari layanan tatap muka akta kelahiran?", "Kutipan akta kelahiran, Kartu Keluarga (KK), dan KIA bagi penduduk di bawah 17 tahun", 10, "produk"),
    _qa("Apa produk pelayanan akta pengakuan anak?", "Kutipan akta pengakuan anak dan kutipan akta kelahiran yang memuat catatan pinggir tentang pengakuan anak", 11, "produk"),
    _qa("Dokumen apa yang diterbitkan dari pencatatan pengangkatan anak?", "Kutipan akta kelahiran yang memuat catatan pinggir tentang pengangkatan anak", 14, "produk"),
    _qa("Apa saja produk pelayanan pencatatan perubahan status kewarganegaraan?", "Surat Keterangan Pelaporan Perubahan Status Kewarganegaraan, KK, dan KTP-el", 15, "produk"),
    _qa("Apa produk pelayanan akta perkawinan?", "Kutipan akta perkawinan", 20, "produk"),
    _qa("Apa produk pelayanan akta perceraian?", "Kutipan akta perceraian", 20, "produk"),
    _qa("Apa produk pelayanan akta kematian?", "Kutipan akta kematian serta KK dan KTP-el bagi suami/istri yang masih hidup dengan status cerai mati", 21, "produk"),
    _qa("Apa produk pelayanan Kartu Identitas Anak?", "Kartu Identitas Anak (KIA)", 26, "produk"),
    _qa("Apa produk pelayanan Surat Keterangan Pindah WNI?", "Surat Keterangan Pindah (SKP) WNI", 29, "produk"),
    _qa("Apa produk pelayanan fasilitasi pindah penduduk dari luar daerah?", "KK", 30, "produk"),
    _qa("Apa produk pelayanan pendaftaran penduduk terlantar?", "NIK dan KK", 31, "produk"),
    _qa("Apa produk pelayanan aktivasi Identitas Kependudukan Digital?", "Identitas Kependudukan Digital", 32, "produk"),
    _qa("Apa produk pelayanan Surat Keterangan Tempat Tinggal?", "SKTT", 32, "produk"),
    _qa("Apa produk pelayanan sinkronisasi data NIK?", "Data NIK aktif", 33, "produk"),
    _qa("Apa produk pelayanan akta kelahiran pada layanan daring?", "PIN dan barcode yang terkirim melalui email untuk dapat mencetak mandiri", 37, "produk"),
    _qa("Berapa lama waktu pelayanan akta kelahiran tatap muka?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 9, "waktu"),
    _qa("Berapa lama waktu pelayanan akta perkawinan?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 19, "waktu"),
    _qa("Berapa lama waktu pelayanan akta kematian?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 21, "waktu"),
    _qa("Berapa lama waktu pelayanan Kartu Identitas Anak?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 26, "waktu"),
    _qa("Berapa lama waktu pelayanan SKTT?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 32, "waktu"),
    _qa("Berapa lama waktu pelayanan biodata penduduk?", "Paling lambat 3 hari kerja setelah data dan persyaratan dinyatakan lengkap dan benar", 33, "waktu"),
    _qa("Apa persyaratan layanan biodata penduduk?", "Fotokopi KK/KTP-el", 33, "persyaratan"),
    _qa("Berapa orang saksi yang fotokopi KTP-el-nya diperlukan untuk akta kelahiran WNI?", "2 orang saksi", 8, "persyaratan"),
    _qa("Surat keterangan kelahiran untuk akta kelahiran dapat berasal dari siapa?", "Rumah sakit, klinik, bidan, atau Kepala Desa/Lurah", 8, "persyaratan"),
    _qa("Berapa hari batas pelaporan pengakuan anak?", "Paling lambat 30 hari sejak tanggal surat pengakuan anak oleh ayah dan disetujui oleh ibu", 6, "definisi"),
    _qa("Berapa hari batas pelaporan pengesahan anak?", "Paling lambat 30 hari sejak ayah dan ibu melakukan perkawinan dan mendapatkan akta perkawinan", 6, "definisi"),
    _qa("Pengakuan anak berlaku bagi anak yang orang tuanya dalam kondisi apa?", "Orang tuanya telah melaksanakan perkawinan sah menurut hukum agama tetapi belum sah menurut hukum negara", 6, "definisi"),
    _qa("Apa itu Kartu Identitas Anak dan untuk usia berapa?", "Identitas resmi anak yang berusia kurang dari 17 tahun dan belum menikah", 6, "definisi"),
    _qa("Siapa yang menerbitkan Kartu Identitas Anak?", "Dinas Kependudukan dan Pencatatan Sipil Kabupaten/Kota", 6, "definisi"),
    _qa("Bagaimana PIN aktivasi IKD dikirim kepada penduduk?", "Melalui email", 7, "definisi"),
    _qa("Data apa yang diisi penduduk saat aktivasi IKD?", "NIK, email, dan nomor HP", 7, "definisi"),
    _qa("Apa yang dimaksud penduduk nonpermanen?", "WNI yang bertempat tinggal di luar kabupaten/kota tempat tinggalnya, berbeda dengan alamat KTP-el, dan tidak berniat pindah menetap", 7, "definisi"),
    _qa("Kepada siapa penduduk nonpermanen melaporkan keberadaannya?", "Ketua Rukun Tetangga atau Dukuh setempat", 7, "definisi"),
    _qa("Siapa saja yang termasuk penduduk rentan administrasi kependudukan?", "Penduduk korban bencana alam, korban bencana sosial, orang terlantar, dan komunitas terpencil", 7, "definisi"),
    _qa("Apa definisi orang terlantar?", "Warga Negara Indonesia yang karena suatu sebab tidak dapat memenuhi kebutuhannya secara wajar, baik rohani, jasmani, maupun sosial", 7, "definisi"),
    _qa("Apakah swafoto diperlukan dalam aktivasi IKD?", "Ya, penduduk melakukan swafoto (foto selfie)", 7, "definisi"),
    _qa("Berapa biaya pembuatan paspor di Kantor Imigrasi Sleman?", "Tidak ada dalam dokumen", None, "tanpa_bukti"),
    _qa("Berapa plafon maksimal pembiayaan ekspor untuk UKM?", "Tidak ada dalam dokumen", None, "tanpa_bukti"),
    _qa("Siapa nama Kepala Dinas Dukcapil Sleman tahun 2030?", "Tidak ada dalam dokumen", None, "tanpa_bukti"),
    _qa("Berapa denda keterlambatan pembayaran pajak kendaraan bermotor?", "Tidak ada dalam dokumen", None, "tanpa_bukti"),
]


# ---------------------------------------------------------------- build
def _write(rel: str, data: bytes) -> dict[str, Any]:
    path = OUT_DIR / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {"file": f"dataset/messy/{rel}", "sha256": hashlib.sha256(data).hexdigest()}


def build_package() -> dict[str, Any]:
    rng = random.Random(SEED)
    source = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))["documents"]
    ktps = [d for d in source if d["category"] == "ktp"]
    kks = [d for d in source if d["category"] == "kk"]
    sp = next(d for d in source if d["category"] == "standar_pelayanan")
    docs: list[dict[str, Any]] = []

    distorted: list[bytes] = []
    for idx, item in enumerate(ktps):
        variant = KTP_VARIANTS[idx % len(KTP_VARIANTS)]
        img = cv2.imread(str(REPO_ROOT / item["file"]))
        data = _png_bytes(distort_ktp(img, variant, rng))
        distorted.append(data)
        docs.append(
            {
                "category": "ktp_distorsi",
                **_write(f"ktp_distorsi/{Path(item['file']).stem}__{variant}.png", data),
                "variant": variant,
                "derived_from": item["file"],
                "expected": {"doc_type": "ktp", "sensitivity": "sensitive_pii"},
                "ground_truth": item["ground_truth"],
            }
        )

    for item in kks:
        with fitz.open(str(REPO_ROOT / item["file"])) as pdf:
            pix = pdf[0].get_pixmap(dpi=150)
        img = cv2.imdecode(np.frombuffer(pix.tobytes("png"), np.uint8), cv2.IMREAD_COLOR)
        docs.append(
            {
                "category": "kk_pindai",
                **_write(f"kk_pindai/{Path(item['file']).stem}__pindai.png", _png_bytes(scan_effect(img, rng))),
                "derived_from": item["file"],
                "annotation_file": item.get("annotation_file"),
                "expected": {"doc_type": "kk", "sensitivity": "sensitive_pii"},
            }
        )

    for serial in range(1, 11):
        pdf_bytes, truth = generate_export_certificate_pdf(rng, serial)
        docs.append(
            {
                "category": "sertifikat_ekspor",
                **_write(f"sertifikat_ekspor/sertifikat_ekspor_{serial:02d}.pdf", pdf_bytes),
                "expected": {"doc_type": "sertifikat"},
                "ground_truth": truth,
            }
        )

    for idx in range(5):
        bundle = fitz.open()
        cover = _text_pdf(
            f"PERJANJIAN KREDIT EKSPOR NOMOR PK-2026-{idx + 1:03d}",
            ["Debitur wajib menyerahkan laporan keuangan audit setiap 6 bulan.", "Fasilitas dapat ditinjau ulang apabila rasio lancar turun di bawah 1,2 kali."],
        )
        with fitz.open(stream=cover, filetype="pdf") as part:
            bundle.insert_pdf(part)
        page = bundle.new_page(width=595, height=420)
        page.insert_image(fitz.Rect(40, 30, 555, 390), stream=distorted[idx * 6 + 1])  # the 'miring' variant
        with fitz.open(str(REPO_ROOT / kks[idx]["file"])) as part:
            bundle.insert_pdf(part, from_page=0, to_page=0)
        docs.append(
            {
                "category": "bundel_campuran",
                **_write(f"bundel_campuran/bundel_debitur_{idx + 1:02d}.pdf", bundle.tobytes(deflate=True, no_new_id=True)),
                "expected": {"page_types": {"1": "dokumen_umum", "2": "ktp", "3": "kk"}, "sensitivity": "sensitive_pii"},
                "ground_truth": {"ktp": ktps[idx * 6 + 1]["ground_truth"], "kk_annotation_file": kks[idx].get("annotation_file")},
            }
        )

    office: list[tuple[str, bytes, dict[str, str]]] = [
        (
            "memo-persetujuan-kredit.docx",
            make_docx(
                ["MEMO PERSETUJUAN KREDIT PT ANDALAS KOPI", "Plafon disetujui Rp 8 miliar untuk pembiayaan pra-pengapalan.", "Masa berlaku fasilitas 12 bulan sejak penandatanganan."],
                table=[["Agunan", "Nilai Taksasi"], ["Gudang Medan", "Rp 6 miliar"], ["Piutang ekspor", "Rp 4 miliar"]],
            ),
            {"sensitivity": "confidential", "must_contain": "Rp 8 miliar"},
        ),
        (
            "sop-pemeriksaan-dokumen.docx",
            make_docx(["PROSEDUR PEMERIKSAAN DOKUMEN PENGAPALAN", "Bill of lading asli diperiksa paling lambat 2 hari kerja.", "Diskrepansi di atas 3 persen wajib dieskalasi ke kepala unit."]),
            {"sensitivity": "confidential", "must_contain": "2 hari kerja"},
        ),
        (
            "surat-kuasa-direksi.docx",
            make_docx(["SURAT KUASA DIREKSI", "Pemberi kuasa ber-NIK 3208111303687480 memberi kuasa penandatanganan akad.", "Kuasa berlaku sampai 31 Desember 2026."]),
            {"sensitivity": "sensitive_pii", "must_contain": "31 Desember 2026"},
        ),
        (
            "neraca-debitur-2025.xlsx",
            make_xlsx([["Akun", "Saldo 2025", "Saldo 2024"], ["Kas dan setara kas", "1250000000", "980000000"], ["Piutang usaha", "4300000000", "3900000000"], ["Total aset", "18700000000", "16200000000"]]),
            {"sensitivity": "confidential", "must_contain": "18700000000"},
        ),
        (
            "jadwal-angsuran.xlsx",
            make_xlsx([["Bulan", "Pokok", "Bunga"], ["Januari 2026", "250000000", "41250000"], ["Februari 2026", "250000000", "39531250"]], sheet_name="Angsuran"),
            {"sensitivity": "confidential", "must_contain": "39531250"},
        ),
    ]
    for name, data, expected in office:
        docs.append({"category": "office", **_write(f"office/{name}", data), "expected": expected})

    for name, title, lines, sensitivity in UNSTAMPED_MEMOS:
        docs.append(
            {
                "category": "rahasia_tanpa_cap",
                **_write(f"rahasia_tanpa_cap/{name}", _text_pdf(title, lines)),
                "expected": {"sensitivity": sensitivity},
                "note": "Tidak memuat kata RAHASIA atau CONFIDENTIAL",
            }
        )

    qa_payload = {"document": sp["file"], "document_sha256": sp["sha256"], "page_numbering": "indeks halaman PDF, mulai 1", "label_status": "silver, disusun dari teks PDF, perlu verifikasi manusia", "items": SP_QA}
    qa_entry = _write("qa/standar_pelayanan_qa.json", json.dumps(qa_payload, ensure_ascii=False, indent=2).encode("utf-8"))

    counts: dict[str, int] = {}
    for d in docs:
        counts[d["category"]] = counts.get(d["category"], 0) + 1
    manifest = {
        "package_name": "paket-uji-2-berantakan",
        "seed": SEED,
        "derived_from": "dataset/manifest_61.json",
        "total_documents": len(docs),
        "counts_by_category": counts,
        "qa_sets": [{**qa_entry, "questions": len(SP_QA)}],
        "documents": docs,
    }
    (OUT_DIR / "manifest_messy.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    manifest = build_package()
    print(f"Paket uji 2 tersimpan di {OUT_DIR}")
    for category, n in manifest["counts_by_category"].items():
        print(f"  {category:20s} {n}")
    print(f"  {'qa standar pelayanan':20s} {manifest['qa_sets'][0]['questions']} pertanyaan")


if __name__ == "__main__":
    main()
