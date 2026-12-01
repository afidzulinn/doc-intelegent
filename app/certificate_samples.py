"""Synthetic certificates, one per schema in two languages and two layouts, with the expected values.

Every name, number, and amount is invented. The samples exercise the schemas in
app/certificate_schemas.py: they show the plumbing works for each type and wording, and they are
the fixtures behind the certificate tests and scripts/evaluate_certificate_schemas.py. They say
nothing about accuracy on real certificates, whose layouts and print quality vary far more.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.certificate_schemas import SCHEMA_BY_KEY

# field -> (Indonesian label, English label, Indonesian value, English value, expected stored value)
Row = tuple[str, str, str, str, str, str]


def _same(field: str, label_id: str, label_en: str, value: str, expected: str | None = None) -> Row:
    return (field, label_id, label_en, value, value, expected if expected is not None else value)


def _text(field: str, label_id: str, label_en: str, value_id: str, value_en: str) -> Row:
    return (field, label_id, label_en, value_id, value_en, value_id)


def _date(field: str, label_id: str, label_en: str, iso: str) -> Row:
    months_id = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]
    months_en = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    year, month, day = (int(p) for p in iso.split("-"))
    return (field, label_id, label_en, f"{day} {months_id[month - 1]} {year}", f"{months_en[month - 1]} {day}, {year}", iso)


@dataclass(frozen=True)
class CertificateSample:
    schema_key: str
    language: str  # "id" | "en"
    layout: str  # "colon" | "stacked"
    title: str
    lines: tuple[tuple[str, str], ...]  # (label, value)
    expected: dict[str, str]

    @property
    def name(self) -> str:
        return f"{self.schema_key}-{self.language}-{self.layout}"


SPECS: dict[str, tuple[str, str, tuple[Row, ...]]] = {
    "coo_ska": ("SURAT KETERANGAN ASAL (SKA) FORM E", "CERTIFICATE OF ORIGIN", (
        _same("nomor_sertifikat", "Nomor SKA", "Reference No", "E-2026/ID/004417"),
        _date("tanggal_terbit", "Tanggal Terbit", "Date of Issue", "2026-03-14"),
        _same("penerbit", "Instansi Penerbit", "Issuing Authority", "Kementerian Perdagangan Republik Indonesia"),
        _same("eksportir", "Nama Eksportir", "Exporter", "PT Nusantara Kopi Ekspor"),
        _same("penerima_barang", "Penerima Barang", "Consignee", "Hamburg Coffee Trading GmbH"),
        _same("negara_asal", "Negara Asal", "Country of Origin", "Indonesia"),
        _text("negara_tujuan", "Negara Tujuan", "Country of Destination", "Jerman", "Germany"),
        _text("deskripsi_barang", "Deskripsi Barang", "Description of Goods", "Kopi arabika biji hijau 320 karung", "Green arabica coffee beans 320 bags"),
        _same("kode_hs", "Kode HS", "HS Code", "0901.11.10"),
        _same("nomor_invoice", "Nomor Invoice", "Invoice No", "INV/2026/0388"),
    )),
    "coa": ("SERTIFIKAT ANALISIS", "CERTIFICATE OF ANALYSIS", (
        _same("nomor_sertifikat", "Nomor Laporan", "Report No", "LHU/2026/00921"),
        _date("tanggal_terbit", "Tanggal Laporan", "Date of Report", "2026-04-20"),
        _same("penerbit", "Laboratorium", "Laboratory", "Laboratorium Uji Mutu Pangan Surabaya"),
        _text("produk", "Nama Produk", "Product", "Biji kakao fermentasi", "Fermented cocoa beans"),
        _same("nomor_batch", "Nomor Batch", "Batch No", "KKO-2026-118"),
        _same("pelanggan", "Pemohon", "Applicant", "PT Cakrawala Kakao"),
        _date("tanggal_sampel", "Tanggal Sampel", "Sampling Date", "2026-04-10"),
        _date("tanggal_analisis", "Tanggal Analisis", "Analysis Date", "2026-04-12"),
        _text("kesimpulan", "Kesimpulan", "Conclusion", "Memenuhi persyaratan mutu", "Meets the quality requirements"),
    )),
    "inspeksi": ("SERTIFIKAT INSPEKSI", "CERTIFICATE OF INSPECTION", (
        _same("nomor_sertifikat", "Nomor Inspeksi", "Inspection No", "INS-2026-05512"),
        _date("tanggal_terbit", "Tanggal Laporan", "Date of Report", "2026-05-05"),
        _same("penerbit", "Surveyor", "Surveyor", "PT Surveyor Mutu Nusantara"),
        _text("komoditas", "Komoditas", "Commodity", "Minyak kelapa sawit mentah", "Crude palm oil"),
        _text("jumlah_barang", "Jumlah", "Quantity", "2.500 ton", "2,500 MT"),
        _same("pelanggan", "Pemohon", "Applicant", "PT Sawit Makmur Sejahtera"),
        _date("tanggal_inspeksi", "Tanggal Inspeksi", "Date of Inspection", "2026-05-03"),
        _same("lokasi_inspeksi", "Lokasi Inspeksi", "Inspection Location", "Pelabuhan Dumai, Riau"),
        _same("kapal", "Nama Kapal", "Vessel", "MV Samudra Bahari"),
    )),
    "fitosanitari": ("SERTIFIKAT FITOSANITER", "PHYTOSANITARY CERTIFICATE", (
        _same("nomor_sertifikat", "Nomor Sertifikat Fitosanitari", "Phytosanitary Certificate No", "FITO/2026/118204"),
        _date("tanggal_terbit", "Tanggal Terbit", "Date of Issue", "2026-05-22"),
        _same("penerbit", "Balai Karantina", "Plant Protection Organization", "Balai Karantina Pertanian Tanjung Priok"),
        _text("komoditas", "Nama Komoditas", "Name of Produce", "Biji pala kering", "Dried nutmeg"),
        _same("eksportir", "Eksportir", "Exporter", "PT Rempah Nusantara Jaya"),
        _same("penerima_barang", "Penerima", "Consignee", "Spice Wholesale BV"),
        _same("negara_asal", "Negara Asal", "Country of Origin", "Indonesia"),
        _text("negara_tujuan", "Negara Tujuan", "Country of Destination", "Belanda", "Netherlands"),
        _same("nomor_kontainer", "Nomor Kontainer", "Container No", "TGHU5521789"),
    )),
    "fumigasi": ("SERTIFIKAT FUMIGASI", "FUMIGATION CERTIFICATE", (
        _same("nomor_sertifikat", "Nomor Sertifikat Fumigasi", "Fumigation Certificate No", "FUM/2026/07741"),
        _date("tanggal_terbit", "Tanggal Terbit", "Date of Issue", "2026-06-02"),
        _same("penerbit", "Perusahaan Fumigasi", "Fumigation Company", "PT Fumindo Aman Sentosa"),
        _same("bahan_fumigan", "Bahan Fumigan", "Fumigant", "Phosphine"),
        _same("dosis", "Dosis", "Dosage", "2 gram per meter kubik"),
        _same("durasi", "Lama Paparan", "Exposure Period", "72 jam"),
        _date("tanggal_fumigasi", "Tanggal Fumigasi", "Date of Fumigation", "2026-05-30"),
        _same("nomor_kontainer", "Nomor Kontainer", "Container No", "MSKU7345129"),
    )),
    "asuransi_kargo": ("SERTIFIKAT ASURANSI PENGANGKUTAN", "CERTIFICATE OF INSURANCE", (
        _same("nomor_sertifikat", "Nomor Polis", "Policy No", "MC/2026/009318"),
        _date("tanggal_terbit", "Tanggal Polis", "Date of Issue", "2026-06-10"),
        _same("penerbit", "Penanggung", "Insurer", "PT Asuransi Maritim Nusantara"),
        _same("tertanggung", "Tertanggung", "Insured", "PT Rempah Jaya Abadi"),
        _same("nilai_pertanggungan", "Nilai Pertanggungan", "Sum Insured", "USD 125,000.00", "USD 125000.00"),
        _same("kapal", "Nama Kapal", "Vessel", "MV Bintang Laut"),
        _same("nomor_bl", "Nomor B/L", "B/L No", "BL/JKT/2026/4471"),
        _date("tanggal_mulai", "Periode Mulai", "Period From", "2026-06-12"),
        _date("tanggal_akhir", "Periode Berakhir", "Period To", "2026-08-12"),
    )),
    "nib": ("NOMOR INDUK BERUSAHA (NIB)", "BUSINESS REGISTRATION NUMBER (NIB)", (
        _same("nomor_sertifikat", "Nomor Induk Berusaha", "NIB", "8120012345678"),
        _date("tanggal_terbit", "Tanggal Penerbitan", "Date of Issue", "2024-02-19"),
        _same("nama_pelaku_usaha", "Nama Pelaku Usaha", "Business Name", "PT Bumi Rempah Lestari"),
        _same("kbli", "Kode KBLI", "KBLI", "10761"),
        _same("alamat_usaha", "Alamat Usaha", "Business Address", "Jl. Raya Industri No. 12, Bekasi"),
        _same("skala_usaha", "Skala Usaha", "Business Scale", "Menengah"),
    )),
    "halal": ("SERTIFIKAT HALAL", "HALAL CERTIFICATE", (
        _same("nomor_sertifikat", "Nomor Sertifikat Halal", "Registration No", "ID00110012345670123"),
        _date("tanggal_terbit", "Tanggal Penetapan", "Date of Issue", "2025-01-15"),
        _same("nama_pemegang", "Nama Pelaku Usaha", "Company Name", "CV Sari Rasa Nusantara"),
        _text("produk", "Nama Produk", "Product Name", "Sambal botol dan saus cabai", "Bottled chili sauce"),
        _date("berlaku_sampai", "Berlaku Sampai", "Valid Until", "2029-01-14"),
    )),
    "sni": ("SERTIFIKAT PRODUK PENGGUNAAN TANDA SNI", "SNI PRODUCT CERTIFICATE (SPPT SNI)", (
        _same("nomor_sertifikat", "Nomor SPPT", "License No", "SPPT-SNI/2025/00418"),
        _date("tanggal_terbit", "Tanggal Penerbitan", "Date of Issue", "2025-03-03"),
        _same("penerbit", "Lembaga Sertifikasi Produk", "Certification Body", "PT Lembaga Sertifikasi Mutu Indonesia"),
        _same("nama_pemegang", "Nama Perusahaan", "Licensee", "PT Plastindo Mandiri"),
        _same("produk", "Nama Produk", "Product", "Kemasan plastik pangan"),
        _same("nomor_sni", "Nomor SNI", "SNI No", "SNI 7188.7:2016"),
        _date("berlaku_sampai", "Berlaku Sampai", "Valid Until", "2029-03-02"),
    )),
    "iso": ("SERTIFIKAT SISTEM MANAJEMEN MUTU ISO 9001:2015", "CERTIFICATE OF REGISTRATION ISO 9001:2015", (
        _same("nomor_sertifikat", "Nomor Registrasi", "Certificate Registration No", "QMS-ID-2025-0917"),
        _date("tanggal_terbit", "Tanggal Terbit", "Issue Date", "2025-05-08"),
        _same("penerbit", "Lembaga Sertifikasi", "Certification Body", "PT Global Cert Indonesia"),
        _same("nama_pemegang", "Nama Perusahaan", "Company Name", "PT Mitra Logistik Samudra"),
        _text("ruang_lingkup", "Ruang Lingkup", "Scope of Certification", "Jasa pengurusan transportasi dan pergudangan", "Freight forwarding and warehousing services"),
        _date("berlaku_sampai", "Berlaku Sampai", "Expiry Date", "2028-05-07"),
    )),
    "svlk": ("SERTIFIKAT LEGALITAS KAYU (SVLK)", "TIMBER LEGALITY CERTIFICATE (SVLK)", (
        _same("nomor_sertifikat", "Nomor Sertifikat SVLK", "License Number", "SVLK-2025-KM-00231"),
        _date("tanggal_terbit", "Tanggal Penerbitan", "Date of Issue", "2025-07-21"),
        _same("penerbit", "Lembaga Verifikasi Legalitas", "Certification Body", "PT Sucofindo Verifikasi Hutan"),
        _same("nama_pemegang", "Nama Perusahaan", "Holder", "PT Kayu Lestari Mebel"),
        _text("produk", "Jenis Produk", "Products", "Furnitur kayu jati", "Teak wood furniture"),
        _date("berlaku_sampai", "Berlaku Sampai", "Valid Until", "2028-07-20"),
    )),
    "rspo": ("SERTIFIKAT RSPO RANTAI PASOK", "RSPO SUPPLY CHAIN CERTIFICATE", (
        _same("nomor_sertifikat", "Nomor Sertifikat", "RSPO Certificate No", "RSPO-SCC-2025-118877"),
        _date("tanggal_terbit", "Tanggal Terbit", "Certificate Issue Date", "2025-09-01"),
        _same("penerbit", "Lembaga Sertifikasi", "Certification Body", "PT Mutu Agung Lestari"),
        _same("nama_pemegang", "Pemegang Sertifikat", "Certificate Holder", "PT Sawit Hijau Berkelanjutan"),
        _same("model_rantai_pasok", "Model Rantai Pasok", "Supply Chain Model", "Mass Balance"),
        _date("berlaku_sampai", "Berlaku Sampai", "Expiry Date", "2030-08-31"),
    )),
    "shm_shgb": ("SERTIPIKAT HAK MILIK", "SERTIPIKAT HAK GUNA BANGUNAN", (
        _same("nomor_sertifikat", "Nomor Hak", "Nomor Hak", "01234"),
        _date("tanggal_terbit", "Tanggal Penerbitan Sertipikat", "Tanggal Penerbitan Sertipikat", "2019-11-27"),
        _same("penerbit", "Kantor Pertanahan", "Kantor Pertanahan", "Kantor Pertanahan Kabupaten Bekasi"),
        _same("pemegang_hak", "Nama Pemegang Hak", "Nama Pemegang Hak", "Budi Contoh Santoso"),
        _same("luas_tanah", "Luas Tanah", "Luas Tanah", "1.250 m2", "1.250 m2"),
        _same("lokasi_tanah", "Letak Tanah", "Letak Tanah", "Desa Sukamaju, Kecamatan Cikarang, Kabupaten Bekasi"),
        _same("nib_bidang", "Nomor Identifikasi Bidang Tanah", "Nomor Identifikasi Bidang Tanah", "09.02.01.05.01234"),
    )),
    "polis_penjaminan": ("POLIS PENJAMINAN KREDIT EKSPOR", "EXPORT CREDIT INSURANCE POLICY", (
        _same("nomor_sertifikat", "Nomor Polis", "Policy No", "ECI/LPEI/2026/00582"),
        _date("tanggal_terbit", "Tanggal Polis", "Date of Issue", "2026-02-02"),
        _same("penerbit", "Penanggung", "Insurer", "Indonesia Eximbank (LPEI)"),
        _same("tertanggung", "Tertanggung", "Insured", "PT Tekstil Ekspor Maju"),
        _same("nilai_pertanggungan", "Nilai Penjaminan", "Sum Insured", "USD 2,000,000.00", "USD 2000000.00"),
        _same("pembeli_luar_negeri", "Pembeli", "Buyer", "Pacific Garments Inc"),
        _same("persentase_pertanggungan", "Persentase Pertanggungan", "Percentage of Cover", "90%"),
        _date("tanggal_mulai", "Periode Mulai", "Period From", "2026-02-03"),
        _date("tanggal_akhir", "Periode Berakhir", "Period To", "2027-02-02"),
    )),
}


def build_sample(schema_key: str, language: str, layout: str) -> CertificateSample:
    title_id, title_en, rows = SPECS[schema_key]
    id_lang = language == "id"
    lines = tuple(
        ((r[1] if id_lang else r[2]), (r[3] if id_lang else r[4])) for r in rows
    )
    # Text rows keep their own value per language; dates and amounts are stored in one normal form
    expected = {r[0]: (r[4] if (not id_lang and r[5] == r[3] and r[4] != r[3]) else r[5]) for r in rows}
    expected["tipe_sertifikat"] = schema_key
    if schema_key == "iso":
        expected["standar_iso"] = "ISO 9001:2015"  # printed in the heading, not as a labelled row
    if schema_key == "shm_shgb":
        expected["jenis_hak"] = "Hak Milik" if id_lang else "Hak Guna Bangunan"
    return CertificateSample(schema_key, language, layout, title_id if id_lang else title_en, lines, expected)


def all_samples() -> list[CertificateSample]:
    return [build_sample(key, lang, layout) for key in SPECS for lang in ("id", "en") for layout in ("colon", "stacked")]


def render_pdf(sample: CertificateSample) -> bytes:
    """Digital PDF with a text layer, laid out like a simple certificate."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    c.setFont("Helvetica-Bold", 15)
    c.drawString(60, height - 70, sample.title)
    y = height - 120
    for label, value in sample.lines:
        if sample.layout == "colon":
            c.setFont("Helvetica", 11)
            c.drawString(60, y, f"{label} : {value}")
            y -= 26
        else:
            c.setFont("Helvetica-Bold", 10)
            c.drawString(60, y, label)
            c.setFont("Helvetica", 11)
            c.drawString(60, y - 16, value)
            y -= 42
    c.showPage()
    c.save()
    return buf.getvalue()


_ = SCHEMA_BY_KEY  # imported so a missing schema fails at import time rather than during a run
assert set(SPECS) == set(SCHEMA_BY_KEY), set(SPECS) ^ set(SCHEMA_BY_KEY)
