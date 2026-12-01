"""Field schemas per certificate type handled by Indonesia Eximbank.

One entry per document type that appears in trade finance, KYC, and collateral files. A schema lists
the fields to read, the label wordings found on real certificates (Indonesian and English), which
fields must be present, and how the type is recognised from the page text.

This module is plain data plus a detector. Reading the values lives in app/certificate_fields.py.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

FieldKind = Literal["text", "date", "id", "amount", "area"]
CERTIFICATE_SCHEMA_VERSION = "cert-schema-2026.11-v2"

# Fields every certificate has. app/extractors.py reads them for all types; a schema only adds
# wordings for them (for example "Nomor Polis" as the number of an insurance policy).
BASE_FIELDS = ("jenis_sertifikat", "nomor_sertifikat", "penerbit", "tanggal_terbit")

# A page with more words than this is narrative text that merely mentions certificates.
MAX_CERTIFICATE_WORDS = 450
# Detection score needed to name the type of a page already known to be a certificate, and to
# decide that an unlabelled page is a certificate at all.
MIN_TYPE_SCORE = 2.0
MIN_CLASSIFY_SCORE = 3.0
# A page that only names a certificate in a sentence ("lampirkan Surat Keterangan Asal") is not one.
# To be classified as a certificate by its type alone, it must also carry this many labelled fields
# of that type, each a label at the start of a line or followed by a colon.
MIN_LABELLED_FIELDS = 2


@dataclass(frozen=True)
class FieldSpec:
    name: str
    label: str
    aliases: tuple[str, ...]
    kind: FieldKind = "text"
    required: bool = False
    multiline: bool = False
    sensitive: bool = False
    # Regex over the whole page text for values printed in a heading without a label
    fallback: str | None = None


@dataclass(frozen=True)
class CertificateSchema:
    key: str
    title: str
    group: Literal["transaksi", "legalitas", "agunan"]
    markers: tuple[tuple[str, float], ...]
    fields: tuple[FieldSpec, ...]
    # Pairs of date fields where the first must not be later than the second
    date_order: tuple[tuple[str, str], ...] = ()
    default_sensitivity: Literal["general", "confidential"] = "general"
    compiled: tuple[tuple[re.Pattern[str], float], ...] = field(default=(), repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "compiled", tuple((re.compile(p), w) for p, w in self.markers))


def F(
    name: str,
    label: str,
    aliases: tuple[str, ...],
    kind: FieldKind = "text",
    required: bool = False,
    multiline: bool = False,
    sensitive: bool = False,
    fallback: str | None = None,
) -> FieldSpec:
    return FieldSpec(name, label, tuple(a.upper() for a in aliases), kind, required, multiline, sensitive, fallback)


_NOMOR = "Nomor sertifikat"
_TANGGAL = "Tanggal terbit"
_PENERBIT = "Penerbit"

SCHEMAS: tuple[CertificateSchema, ...] = (
    # ------------------------------------------------------------------ transaksi
    CertificateSchema(
        key="coo_ska",
        title="Certificate of Origin / Surat Keterangan Asal (SKA)",
        group="transaksi",
        markers=(
            (r"CERTIFICATE OF ORIGIN", 2), (r"SURAT KETERANGAN ASAL", 2), (r"\bSKA\b", 1),
            (r"FORM [A-E]\b", 1), (r"COUNTRY OF ORIGIN|NEGARA ASAL", 1), (r"\bH\.?S\.? CODE|KODE HS", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("REFERENCE NO", "REFERENCE NUMBER", "NOMOR REFERENSI", "NOMOR SKA", "SKA NO", "COO NO"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("PLACE AND DATE OF ISSUE",), "date", True),
            F("penerbit", _PENERBIT, ("ISSUING AUTHORITY", "CERTIFYING AUTHORITY", "INSTANSI PENERBIT")),
            F("eksportir", "Eksportir", ("EXPORTER", "EKSPORTIR", "CONSIGNOR", "NAMA EKSPORTIR"), required=True),
            F("penerima_barang", "Penerima barang", ("CONSIGNEE", "PENERIMA BARANG", "IMPORTIR", "IMPORTER")),
            F("negara_asal", "Negara asal", ("COUNTRY OF ORIGIN", "NEGARA ASAL"), required=True),
            F("negara_tujuan", "Negara tujuan", ("COUNTRY OF DESTINATION", "NEGARA TUJUAN", "DESTINATION COUNTRY")),
            F("deskripsi_barang", "Deskripsi barang", ("DESCRIPTION OF GOODS", "DESKRIPSI BARANG", "URAIAN BARANG", "NAMA BARANG"), multiline=True),
            F("kode_hs", "Kode HS", ("HS CODE", "H.S. CODE", "KODE HS", "POS TARIF", "HS NO"), "id"),
            F("jumlah_barang", "Jumlah", ("QUANTITY", "JUMLAH BARANG")),
            F("berat", "Berat", ("GROSS WEIGHT", "NET WEIGHT", "BERAT KOTOR", "BERAT BERSIH")),
            F("nomor_invoice", "Nomor invoice", ("INVOICE NO", "INVOICE NUMBER", "NOMOR INVOICE", "NO. FAKTUR"), "id"),
        ),
    ),
    CertificateSchema(
        key="coa",
        title="Certificate of Analysis (hasil uji laboratorium)",
        group="transaksi",
        markers=(
            (r"CERTIFICATE OF ANALYSIS", 2), (r"SERTIFIKAT ANALISIS|LAPORAN HASIL UJI", 2), (r"ANALYSIS REPORT", 1),
            (r"BATCH N(O|UMBER)|LOT N(O|UMBER)|NOMOR BATCH", 1), (r"LABORATOR", 1), (r"SAMPLING DATE|TANGGAL SAMPEL", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("REPORT NO", "REPORT NUMBER", "NOMOR LAPORAN", "NOMOR LHU", "LHU NO", "ANALYSIS REPORT NO"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("DATE OF REPORT", "REPORT DATE", "TANGGAL LAPORAN"), "date", True),
            F("penerbit", "Laboratorium", ("LABORATORY", "LABORATORIUM", "ANALYZED BY", "DIANALISIS OLEH")),
            F("produk", "Produk", ("SAMPLE DESCRIPTION", "DESKRIPSI SAMPEL", "NAMA PRODUK", "PRODUCT", "PRODUK", "COMMODITY"), required=True),
            F("nomor_batch", "Nomor batch / lot", ("BATCH NO", "BATCH NUMBER", "LOT NO", "LOT NUMBER", "NOMOR BATCH", "NOMOR LOT"), "id"),
            F("pelanggan", "Pelanggan", ("CUSTOMER", "CLIENT", "PELANGGAN", "PEMOHON", "APPLICANT")),
            F("tanggal_sampel", "Tanggal sampel", ("SAMPLING DATE", "DATE OF SAMPLING", "TANGGAL PENGAMBILAN SAMPEL", "TANGGAL SAMPEL"), "date"),
            F("tanggal_analisis", "Tanggal analisis", ("ANALYSIS DATE", "DATE OF ANALYSIS", "TANGGAL ANALISIS", "TANGGAL PENGUJIAN"), "date"),
            F("kesimpulan", "Kesimpulan", ("CONCLUSION", "KESIMPULAN"), multiline=True),
        ),
        date_order=(("tanggal_sampel", "tanggal_analisis"), ("tanggal_analisis", "tanggal_terbit")),
    ),
    CertificateSchema(
        key="inspeksi",
        title="Certificate of Inspection / Quality (surveyor independen)",
        group="transaksi",
        markers=(
            (r"CERTIFICATE OF (INSPECTION|QUALITY|QUANTITY|WEIGHT)", 2), (r"INSPECTION CERTIFICATE|SERTIFIKAT (INSPEKSI|KUALITAS)", 2),
            (r"SURVEYOR", 1), (r"PLACE OF INSPECTION|LOKASI INSPEKSI", 1), (r"VESSEL|NAMA KAPAL", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("INSPECTION NO", "INSPECTION NUMBER", "REPORT NO", "NOMOR LAPORAN", "NOMOR INSPEKSI"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("DATE OF REPORT", "REPORT DATE", "TANGGAL LAPORAN"), "date", True),
            F("penerbit", "Surveyor", ("SURVEYOR", "INSPECTION BODY", "INSPECTED BY", "DIPERIKSA OLEH")),
            F("komoditas", "Komoditas", ("COMMODITY", "KOMODITAS", "GOODS", "CARGO", "NAMA BARANG"), required=True),
            F("jumlah_barang", "Jumlah", ("QUANTITY", "JUMLAH", "WEIGHT", "BERAT")),
            F("pelanggan", "Pemohon", ("APPLICANT", "CLIENT", "PEMOHON", "PELANGGAN")),
            F("tanggal_inspeksi", "Tanggal inspeksi", ("DATE OF INSPECTION", "INSPECTION DATE", "TANGGAL INSPEKSI", "TANGGAL PEMERIKSAAN"), "date"),
            F("lokasi_inspeksi", "Lokasi inspeksi", ("PLACE OF INSPECTION", "INSPECTION LOCATION", "LOKASI INSPEKSI", "TEMPAT PEMERIKSAAN"), multiline=True),
            F("kapal", "Kapal", ("VESSEL", "NAMA KAPAL")),
            F("hasil", "Hasil", ("FINDINGS", "HASIL PEMERIKSAAN", "HASIL", "KESIMPULAN"), multiline=True),
        ),
        date_order=(("tanggal_inspeksi", "tanggal_terbit"),),
    ),
    CertificateSchema(
        key="fitosanitari",
        title="Phytosanitary / Health Certificate (karantina)",
        group="transaksi",
        markers=(
            (r"PHYTOSANITARY", 2), (r"FITOSANITER|FITOSANITARI", 2), (r"HEALTH CERTIFICATE|SERTIFIKAT KESEHATAN", 2),
            (r"KARANTINA|QUARANTINE", 1), (r"PLANT PROTECTION|PERLINDUNGAN TUMBUHAN", 1), (r"CONSIGNEE", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("PHYTOSANITARY CERTIFICATE NO", "NOMOR SERTIFIKAT FITOSANITER", "NOMOR SERTIFIKAT FITOSANITARI", "NOMOR SERTIFIKAT KESEHATAN", "NO. SERTIFIKAT KESEHATAN"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("DATE OF ISSUE", "PLACE AND DATE OF ISSUE"), "date", True),
            F("penerbit", "Otoritas karantina", ("PLANT PROTECTION ORGANIZATION", "ORGANISASI PERLINDUNGAN TUMBUHAN", "BALAI KARANTINA", "ISSUING OFFICE")),
            F("komoditas", "Komoditas", ("DESCRIPTION OF CONSIGNMENT", "NAME OF PRODUCE", "NAMA KOMODITAS", "KOMODITAS"), required=True),
            F("eksportir", "Eksportir", ("NAME AND ADDRESS OF EXPORTER", "EXPORTER", "EKSPORTIR", "PENGIRIM")),
            F("penerima_barang", "Penerima barang", ("DECLARED NAME AND ADDRESS OF CONSIGNEE", "CONSIGNEE", "PENERIMA")),
            F("negara_asal", "Negara asal", ("COUNTRY OF ORIGIN", "NEGARA ASAL")),
            F("negara_tujuan", "Negara tujuan", ("COUNTRY OF DESTINATION", "NEGARA TUJUAN", "DESTINATION COUNTRY"), required=True),
            F("jumlah_barang", "Jumlah", ("QUANTITY", "JUMLAH", "NET WEIGHT")),
            F("nomor_kontainer", "Nomor kontainer", ("CONTAINER NO", "CONTAINER NUMBER", "NOMOR KONTAINER"), "id"),
        ),
    ),
    CertificateSchema(
        key="fumigasi",
        title="Fumigation Certificate (fumigasi kemasan dan kontainer)",
        group="transaksi",
        markers=(
            (r"FUMIGATION|FUMIGASI", 2), (r"FUMIGANT|FUMIGAN", 1), (r"METHYL BROMIDE|PHOSPHINE|FOSFIN", 1),
            (r"EXPOSURE PERIOD|LAMA PAPARAN|WAKTU PAPARAN", 1), (r"DOSAGE|DOSIS", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("FUMIGATION CERTIFICATE NO", "NOMOR SERTIFIKAT FUMIGASI", "NOMOR FUMIGASI"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("DATE OF ISSUE",), "date", True),
            F("penerbit", "Perusahaan fumigasi", ("FUMIGATION COMPANY", "PERUSAHAAN FUMIGASI", "FUMIGATOR", "PELAKSANA FUMIGASI")),
            F("bahan_fumigan", "Bahan fumigan", ("FUMIGANT", "BAHAN FUMIGAN", "FUMIGAN"), required=True),
            F("dosis", "Dosis", ("DOSAGE", "DOSIS", "DOSE")),
            F("durasi", "Lama paparan", ("EXPOSURE PERIOD", "DURATION", "DURASI", "LAMA PAPARAN", "WAKTU PAPARAN")),
            F("suhu", "Suhu", ("TEMPERATURE", "SUHU")),
            F("tanggal_fumigasi", "Tanggal fumigasi", ("DATE OF FUMIGATION", "FUMIGATION DATE", "TANGGAL FUMIGASI"), "date", True),
            F("barang_difumigasi", "Barang difumigasi", ("GOODS FUMIGATED", "COMMODITY", "KOMODITAS", "BARANG DIFUMIGASI"), multiline=True),
            F("lokasi", "Lokasi fumigasi", ("PLACE OF FUMIGATION", "LOKASI FUMIGASI"), multiline=True),
            F("nomor_kontainer", "Nomor kontainer", ("CONTAINER NO", "CONTAINER NUMBER", "NOMOR KONTAINER"), "id"),
        ),
        date_order=(("tanggal_fumigasi", "tanggal_terbit"),),
    ),
    CertificateSchema(
        key="asuransi_kargo",
        title="Certificate of Insurance / polis asuransi pengiriman (marine cargo)",
        group="transaksi",
        default_sensitivity="confidential",
        markers=(
            (r"CERTIFICATE OF INSURANCE|SERTIFIKAT ASURANSI", 2), (r"MARINE CARGO|CARGO INSURANCE|ASURANSI PENGANGKUTAN|ASURANSI PELAYARAN", 2),
            (r"\bINSURED\b|\bASSURED\b|TERTANGGUNG", 1), (r"SUM INSURED|NILAI PERTANGGUNGAN", 1),
            (r"INSTITUTE CARGO CLAUSES|ALL RISKS", 1), (r"VOYAGE|RUTE PELAYARAN", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", "Nomor polis", ("POLICY NO", "POLICY NUMBER", "NOMOR POLIS", "NO. POLIS", "CERTIFICATE OF INSURANCE NO"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("DATE OF ISSUE", "DATE OF POLICY", "TANGGAL POLIS"), "date", True),
            F("penerbit", "Penanggung", ("INSURER", "PENANGGUNG", "ASURADUR", "INSURANCE COMPANY")),
            F("tertanggung", "Tertanggung", ("INSURED", "ASSURED", "TERTANGGUNG", "NAMA TERTANGGUNG"), required=True, sensitive=True),
            F("nilai_pertanggungan", "Nilai pertanggungan", ("SUM INSURED", "AMOUNT INSURED", "INSURED VALUE", "NILAI PERTANGGUNGAN", "HARGA PERTANGGUNGAN"), "amount", True),
            F("barang_dipertanggungkan", "Barang dipertanggungkan", ("SUBJECT MATTER INSURED", "INTEREST INSURED", "OBJEK PERTANGGUNGAN", "INTEREST"), multiline=True),
            F("kapal", "Kapal", ("VESSEL", "NAMA KAPAL", "CONVEYANCE", "ALAT ANGKUT")),
            F("rute", "Rute pelayaran", ("VOYAGE", "RUTE PELAYARAN", "ROUTE", "RUTE")),
            F("nomor_bl", "Nomor B/L", ("B/L NO", "BL NO", "BILL OF LADING NO", "NOMOR B/L"), "id"),
            F("kondisi", "Jenis pertanggungan", ("CONDITIONS", "COVERAGE", "JENIS PERTANGGUNGAN", "KONDISI"), multiline=True),
            F("tanggal_mulai", "Berlaku dari", ("PERIOD FROM", "EFFECTIVE DATE", "TANGGAL MULAI", "PERIODE MULAI"), "date"),
            F("tanggal_akhir", "Berlaku sampai", ("PERIOD TO", "EXPIRY DATE", "TANGGAL BERAKHIR", "PERIODE BERAKHIR"), "date"),
        ),
        date_order=(("tanggal_mulai", "tanggal_akhir"),),
    ),
    # ------------------------------------------------------------------ legalitas
    CertificateSchema(
        key="nib",
        title="Nomor Induk Berusaha / Sertifikat Standar (OSS)",
        group="legalitas",
        markers=(
            (r"NOMOR INDUK BERUSAHA|BUSINESS (REGISTRATION|IDENTIFICATION) NUMBER", 2), (r"SERTIFIKAT STANDAR|PERIZINAN BERUSAHA", 2), (r"\bNIB\b", 1), (r"\bOSS\b", 1), (r"\bKBLI\b", 1),
        ),
        fields=(
            F("nomor_sertifikat", "Nomor NIB", ("NOMOR INDUK BERUSAHA", "NIB"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL PENERBITAN", "DITERBITKAN TANGGAL"), "date", True),
            F("penerbit", _PENERBIT, ("LEMBAGA OSS",)),
            F("nama_pelaku_usaha", "Nama pelaku usaha", ("NAMA PELAKU USAHA", "NAMA PERUSAHAAN", "NAMA USAHA", "BUSINESS NAME"), required=True),
            F("kbli", "Kode KBLI", ("KODE KBLI", "KBLI"), "id"),
            F("alamat_usaha", "Alamat usaha", ("ALAMAT USAHA", "ALAMAT PERUSAHAAN", "BUSINESS ADDRESS"), multiline=True),
            F("skala_usaha", "Skala usaha", ("SKALA USAHA", "BUSINESS SCALE")),
            F("npwp", "NPWP", ("NPWP",), "id", sensitive=True),
        ),
    ),
    CertificateSchema(
        key="halal",
        title="Sertifikat Halal",
        group="legalitas",
        markers=((r"SERTIFIKAT HALAL|HALAL CERTIFICATE", 2), (r"\bHALAL\b", 1), (r"BPJPH", 1), (r"\bMUI\b", 0.5), (r"PRODUK HALAL|JAMINAN PRODUK HALAL", 1)),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("NOMOR SERTIFIKAT HALAL", "NO. SERTIFIKAT HALAL", "NOMOR REGISTRASI", "REGISTRATION NO"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL PENETAPAN", "DITETAPKAN TANGGAL", "TANGGAL PENERBITAN"), "date", True),
            F("penerbit", _PENERBIT, ("BADAN PENYELENGGARA JAMINAN PRODUK HALAL", "LEMBAGA PEMERIKSA HALAL", "DITETAPKAN OLEH")),
            F("nama_pemegang", "Pemegang sertifikat", ("NAMA PELAKU USAHA", "PELAKU USAHA", "PEMEGANG SERTIFIKAT", "NAMA PEMEGANG", "COMPANY NAME", "NAMA PERUSAHAAN"), required=True),
            F("produk", "Produk", ("NAMA PRODUK", "JENIS PRODUK", "PRODUCT NAME", "PRODUK"), multiline=True),
            F("alamat", "Alamat", ("ALAMAT", "ADDRESS"), multiline=True),
            F("berlaku_sampai", "Berlaku sampai", ("BERLAKU SAMPAI", "MASA BERLAKU SAMPAI", "BERLAKU HINGGA", "VALID UNTIL", "VALID TO", "EXPIRY DATE"), "date", True),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    CertificateSchema(
        key="sni",
        title="Sertifikat Produk Penggunaan Tanda SNI (SPPT SNI)",
        group="legalitas",
        markers=((r"SPPT SNI|TANDA SNI", 2), (r"SERTIFIKAT PRODUK PENGGUNAAN", 2), (r"\bSNI\b", 1), (r"LEMBAGA SERTIFIKASI PRODUK|\bLSPRO\b", 1), (r"STANDAR NASIONAL INDONESIA", 1)),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("NOMOR SPPT", "NO. SPPT", "NOMOR SERTIFIKAT SNI", "LICENSE NO", "NOMOR LISENSI"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL PENERBITAN", "DITETAPKAN TANGGAL"), "date", True),
            F("penerbit", "Lembaga sertifikasi", ("LEMBAGA SERTIFIKASI PRODUK", "LSPRO", "CERTIFICATION BODY")),
            F("nama_pemegang", "Pemegang sertifikat", ("NAMA PERUSAHAAN", "NAMA PEMEGANG", "PEMEGANG SERTIFIKAT", "LICENSEE"), required=True),
            F("produk", "Produk", ("NAMA PRODUK", "JENIS PRODUK", "PRODUCT", "PRODUK"), required=True, multiline=True),
            F("nomor_sni", "Nomor SNI", ("NOMOR SNI", "NO. SNI", "SNI NO"), "id"),
            F("merek", "Merek", ("MEREK", "BRAND")),
            F("alamat_pabrik", "Alamat pabrik", ("ALAMAT PABRIK", "FACTORY ADDRESS", "ALAMAT"), multiline=True),
            F("berlaku_sampai", "Berlaku sampai", ("BERLAKU SAMPAI", "MASA BERLAKU SAMPAI", "BERLAKU HINGGA", "VALID UNTIL", "EXPIRY DATE"), "date", True),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    CertificateSchema(
        key="iso",
        title="Sertifikat Sistem Manajemen ISO",
        group="legalitas",
        markers=(
            (r"ISO\s*(9001|14001|45001|22000|27001|13485|50001)", 2), (r"\bISO\s*\d{4,5}", 1), (r"MANAGEMENT SYSTEM|SISTEM MANAJEMEN", 1),
            (r"SCOPE OF CERTIFICATION|RUANG LINGKUP", 1), (r"CERTIFICATION BODY|LEMBAGA SERTIFIKASI", 0.5),
        ),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("CERTIFICATE REGISTRATION NO", "REGISTRATION NUMBER", "NOMOR REGISTRASI"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("ISSUE DATE", "DATE OF ISSUE", "CURRENT CERTIFICATE ISSUE DATE"), "date", True),
            F("penerbit", "Lembaga sertifikasi", ("CERTIFICATION BODY", "LEMBAGA SERTIFIKASI", "CERTIFIED BY")),
            F("nama_pemegang", "Pemegang sertifikat", ("THIS IS TO CERTIFY THAT", "CERTIFIED COMPANY", "ORGANIZATION", "ORGANISATION", "COMPANY NAME", "NAMA PERUSAHAAN"), required=True),
            F("standar_iso", "Standar", ("ISO STANDARD", "STANDARD", "STANDAR"), "id", True, fallback=r"ISO\s*\d{4,5}(?:\s*:\s*\d{4})?"),
            F("ruang_lingkup", "Ruang lingkup", ("SCOPE OF CERTIFICATION", "SCOPE", "RUANG LINGKUP", "LINGKUP SERTIFIKASI"), multiline=True),
            F("tanggal_sertifikasi_awal", "Sertifikasi pertama", ("ORIGINAL CERTIFICATION DATE", "INITIAL CERTIFICATION DATE", "FIRST CERTIFICATION"), "date"),
            F("berlaku_sampai", "Berlaku sampai", ("EXPIRY DATE", "DATE OF EXPIRY", "EXPIRATION DATE", "VALID UNTIL", "VALID TO", "BERLAKU SAMPAI"), "date", True),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    CertificateSchema(
        key="svlk",
        title="Sertifikat Legalitas Kayu (SVLK) / PHPL",
        group="legalitas",
        markers=((r"\bSVLK\b", 2), (r"VERIFIKASI LEGALITAS KAYU|LEGALITAS KAYU", 2), (r"S-LK|S-PHPL|\bPHPL\b", 1), (r"\bLVLK\b", 1), (r"TIMBER LEGALITY", 1)),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("NOMOR SERTIFIKAT SVLK", "NOMOR SERTIFIKAT LEGALITAS KAYU", "NOMOR SERTIFIKAT PHPL", "LICENSE NUMBER"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL PENERBITAN", "DITETAPKAN TANGGAL"), "date", True),
            F("penerbit", "Lembaga verifikasi", ("LEMBAGA VERIFIKASI LEGALITAS", "LEMBAGA VERIFIKASI", "LVLK", "CERTIFICATION BODY", "VERIFICATION BODY")),
            F("nama_pemegang", "Pemegang sertifikat", ("NAMA PERUSAHAAN", "PEMEGANG SERTIFIKAT", "NAMA PEMEGANG", "NAMA PELAKU USAHA", "HOLDER"), required=True),
            F("produk", "Produk", ("JENIS PRODUK", "PRODUK", "PRODUCTS", "HASIL HUTAN"), multiline=True),
            F("alamat", "Alamat", ("ALAMAT", "ADDRESS"), multiline=True),
            F("berlaku_sampai", "Berlaku sampai", ("BERLAKU SAMPAI", "MASA BERLAKU SAMPAI", "BERLAKU HINGGA", "VALID UNTIL", "EXPIRY DATE"), "date", True),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    CertificateSchema(
        key="rspo",
        title="Sertifikat RSPO (kelapa sawit berkelanjutan)",
        group="legalitas",
        markers=((r"\bRSPO\b", 2), (r"ROUNDTABLE ON SUSTAINABLE PALM OIL", 2), (r"SUPPLY CHAIN (MODEL|CERTIFICATION)", 1), (r"MASS BALANCE|SEGREGATED|IDENTITY PRESERVED|BOOK AND CLAIM", 1), (r"CERTIFICATE HOLDER", 0.5)),
        fields=(
            F("nomor_sertifikat", _NOMOR, ("RSPO CERTIFICATE NO", "RSPO LICENSE NUMBER", "LICENCE NUMBER", "LICENSE NUMBER"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("CERTIFICATE ISSUE DATE", "ISSUE DATE", "DATE OF ISSUE"), "date", True),
            F("penerbit", "Lembaga sertifikasi", ("CERTIFICATION BODY", "LEMBAGA SERTIFIKASI")),
            F("nama_pemegang", "Pemegang sertifikat", ("CERTIFICATE HOLDER", "PEMEGANG SERTIFIKAT", "HOLDER", "NAMA PEMEGANG"), required=True),
            F("model_rantai_pasok", "Model rantai pasok", ("SUPPLY CHAIN MODEL", "SUPPLY CHAIN OPTION", "MODEL RANTAI PASOK")),
            F("produk", "Produk", ("CERTIFIED PRODUCTS", "PRODUCTS", "PRODUK"), multiline=True),
            F("berlaku_sampai", "Berlaku sampai", ("EXPIRY DATE", "DATE OF EXPIRY", "VALID UNTIL", "VALID TO", "BERLAKU SAMPAI"), "date", True),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    # ------------------------------------------------------------------ agunan dan penjaminan
    CertificateSchema(
        key="shm_shgb",
        title="Sertipikat Hak Atas Tanah (SHM / SHGB), agunan fisik",
        group="agunan",
        default_sensitivity="confidential",
        markers=(
            (r"SERTI[FP]IKAT HAK (MILIK|GUNA BANGUNAN|GUNA USAHA|PAKAI)", 2), (r"HAK (MILIK|GUNA BANGUNAN)", 1), (r"BADAN PERTANAHAN|KANTOR PERTANAHAN", 2),
            (r"\b(SHM|SHGB)\b", 1), (r"SURAT UKUR|LUAS TANAH", 1),
        ),
        fields=(
            F("nomor_sertifikat", "Nomor hak", ("NOMOR HAK MILIK", "NOMOR HAK GUNA BANGUNAN", "NOMOR HAK", "NO. HAK", "NOMOR SERTIPIKAT", "NOMOR SHM", "NOMOR SHGB", "HAK MILIK NO", "HAK GUNA BANGUNAN NO"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL PENERBITAN SERTIPIKAT", "TANGGAL PENERBITAN SERTIFIKAT", "TANGGAL PENERBITAN", "DITERBITKAN TANGGAL"), "date", True),
            F("penerbit", _PENERBIT, ("KANTOR PERTANAHAN", "KANTOR BADAN PERTANAHAN")),
            F("jenis_hak", "Jenis hak", ("JENIS HAK", "HAK ATAS TANAH", "TYPE OF RIGHT"), required=True, fallback=r"HAK\s+MILIK|HAK\s+GUNA\s+BANGUNAN|HAK\s+GUNA\s+USAHA|HAK\s+PAKAI"),
            F("pemegang_hak", "Pemegang hak", ("NAMA PEMEGANG HAK", "PEMEGANG HAK", "ATAS NAMA", "HOLDER OF RIGHT"), required=True, sensitive=True),
            F("luas_tanah", "Luas tanah", ("LUAS TANAH", "LUAS"), "area", True),
            F("lokasi_tanah", "Letak tanah", ("LETAK TANAH", "LOKASI TANAH", "ALAMAT TANAH", "LETAK"), required=True, multiline=True),
            F("nib_bidang", "NIB bidang tanah", ("NOMOR IDENTIFIKASI BIDANG TANAH", "NOMOR IDENTIFIKASI BIDANG", "NIB"), "id"),
            F("nomor_surat_ukur", "Nomor surat ukur", ("NOMOR SURAT UKUR", "NO. SURAT UKUR", "SURAT UKUR"), "id"),
            F("berlaku_sampai", "Hak berakhir", ("BERAKHIRNYA HAK", "BERAKHIR TANGGAL", "JANGKA WAKTU BERAKHIR", "BERLAKU SAMPAI", "HAK BERAKHIR"), "date"),
        ),
        date_order=(("tanggal_terbit", "berlaku_sampai"),),
    ),
    CertificateSchema(
        key="polis_penjaminan",
        title="Polis / Sertifikat Penjaminan dan Asuransi Kredit Ekspor (LPEI)",
        group="agunan",
        default_sensitivity="confidential",
        markers=(
            (r"EXPORT CREDIT INSURANCE|ASURANSI KREDIT EKSPOR", 2), (r"POLIS PENJAMINAN|SERTIFIKAT PENJAMINAN|SERTIFIKAT POLIS", 2),
            (r"PENJAMINAN|GUARANTEE", 1), (r"INDONESIA EXIMBANK|\bLPEI\b", 1), (r"GAGAL BAYAR|NON-PAYMENT|DEFAULT OF THE BUYER", 1),
        ),
        fields=(
            F("nomor_sertifikat", "Nomor polis", ("NOMOR POLIS", "NO. POLIS", "POLICY NO", "POLICY NUMBER", "NOMOR PENJAMINAN", "NOMOR SERTIFIKAT PENJAMINAN"), "id", True),
            F("tanggal_terbit", _TANGGAL, ("TANGGAL POLIS", "DATE OF ISSUE", "TANGGAL PENERBITAN"), "date", True),
            F("penerbit", "Penanggung", ("PENANGGUNG", "PENJAMIN", "INSURER", "GUARANTOR")),
            F("tertanggung", "Tertanggung", ("TERTANGGUNG", "INSURED", "DEBITUR", "BORROWER", "EKSPORTIR"), required=True, sensitive=True),
            F("nilai_pertanggungan", "Nilai pertanggungan / penjaminan", ("NILAI PERTANGGUNGAN", "NILAI PENJAMINAN", "PLAFON PENJAMINAN", "LIMIT PENJAMINAN", "SUM INSURED", "INSURED AMOUNT"), "amount", True),
            F("pembeli_luar_negeri", "Pembeli luar negeri", ("PEMBELI", "BUYER", "OBLIGOR", "IMPORTIR")),
            F("negara_pembeli", "Negara pembeli", ("NEGARA PEMBELI", "BUYER COUNTRY")),
            F("jenis_risiko", "Risiko yang dijamin", ("RISIKO YANG DIJAMIN", "JENIS RISIKO", "RISK COVERED", "COVERAGE"), multiline=True),
            F("persentase_pertanggungan", "Persentase pertanggungan", ("PERSENTASE PERTANGGUNGAN", "PERCENTAGE OF COVER", "INDEMNITY PERCENTAGE", "PERSENTASE KLAIM")),
            F("tanggal_mulai", "Berlaku dari", ("PERIODE MULAI", "TANGGAL MULAI", "PERIOD FROM", "EFFECTIVE DATE"), "date"),
            F("tanggal_akhir", "Berlaku sampai", ("PERIODE BERAKHIR", "TANGGAL BERAKHIR", "PERIOD TO", "EXPIRY DATE", "BERLAKU SAMPAI"), "date", True),
        ),
        date_order=(("tanggal_mulai", "tanggal_akhir"), ("tanggal_terbit", "tanggal_akhir")),
    ),
)

SCHEMA_BY_KEY: dict[str, CertificateSchema] = {s.key: s for s in SCHEMAS}


def detect_certificate_schema(text: str) -> tuple[CertificateSchema | None, float]:
    """Return the best matching schema and its score, or (None, score) when nothing is clear.

    The winner must beat the runner-up by at least one point so a page that mixes two types
    (a cargo policy that mentions a phytosanitary certificate) is left for a reviewer.
    """
    flat = " ".join(text.upper().split())
    if not flat or len(flat.split()) > MAX_CERTIFICATE_WORDS:
        return None, 0.0
    scored = sorted(
        ((sum(w for pattern, w in s.compiled if pattern.search(flat)), s) for s in SCHEMAS),
        key=lambda item: item[0],
        reverse=True,
    )
    best_score, best = scored[0]
    runner_up = scored[1][0]
    if best_score < MIN_TYPE_SCORE or best_score - runner_up < 1.0:
        return None, best_score
    return best, best_score


def _is_label_at(line: str, start: int, end: int) -> bool:
    return not any(ch.isalnum() for ch in line[:start]) or line[end:].lstrip().startswith(":")


def labelled_field_count(schema: CertificateSchema, text: str) -> int:
    """How many of the schema's fields appear as labels (line start or followed by a colon) on the page."""
    lines = [" ".join(line.upper().split()) for line in text.splitlines() if line.strip()]
    count = 0
    for spec in schema.fields:
        patterns = [re.compile(rf"(?<![A-Z0-9]){re.escape(alias)}(?![A-Z0-9])") for alias in spec.aliases]
        if any(_is_label_at(line, m.start(), m.end()) for line in lines for p in patterns for m in p.finditer(line)):
            count += 1
    return count


def classify_as_certificate(text: str) -> CertificateSchema | None:
    """The certificate type of a page that is clearly a certificate of that type, otherwise None."""
    schema, score = detect_certificate_schema(text)
    if schema is None or score < MIN_CLASSIFY_SCORE:
        return None
    return schema if labelled_field_count(schema, text) >= MIN_LABELLED_FIELDS else None


def schema_catalog() -> list[dict[str, object]]:
    """Plain description of every schema, for the API and the documentation."""
    return [
        {
            "key": s.key,
            "title": s.title,
            "group": s.group,
            "default_sensitivity": s.default_sensitivity,
            "fields": [
                {"name": f.name, "label": f.label, "kind": f.kind, "required": f.required, "sensitive": f.sensitive}
                for f in s.fields
            ],
        }
        for s in SCHEMAS
    ]
