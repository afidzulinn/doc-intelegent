import { locale } from "./index";

// The existing local API sends some interface messages in each language.
// Match its fixed messages only. Never run this on filenames, OCR output or field values.
const messages = [
  ["Upload", "Unggah"],
  ["Encryption and queue", "Enkripsi dan antrean"],
  ["Check PDF text", "Periksa teks PDF"],
  ["PyMuPDF text layer", "Lapisan teks PyMuPDF"],
  ["Local OCR", "OCR lokal"],
  ["Scanned pages", "Halaman pindai"],
  ["Images requiring text recognition", "Gambar yang memerlukan pengenalan teks"],
  ["Save page results", "Simpan hasil halaman"],
  ["Encrypted text & boxes per page", "Teks dan kotak bukti terenkripsi per halaman"],
  ["Classify document", "Kenali jenis"],
  ["KTP, KK, NPWP, 14 certificates", "KTP, KK, NPWP, 14 jenis sertifikat"],
  ["Extract values", "Ekstraksi nilai"],
  ["Schemas, KK grid, officer lessons", "Skema, tabel KK, penandaan petugas"],
  ["Validate rules", "Validasi aturan"],
  ["Format, NIK vs birth date, double read", "Format, kecocokan NIK dengan tanggal lahir, pembacaan ulang"],
  ["Set status", "Tetapkan status"],
  ["Ready or Officer Review", "Siap atau tinjauan petugas"],
  ["Publish version", "Publikasi versi"],
  ["Atomic transaction + box evidence", "Transaksi atomik dan kotak bukti"],
  ["Encrypted with Fernet before saving to local storage.", "Dienkripsi dengan Fernet sebelum disimpan secara lokal."],
  ["Encrypted with Fernet and waiting for a worker in the PostgreSQL queue.", "Dienkripsi dengan Fernet dan menunggu pemrosesan di antrean PostgreSQL."],
  ["No usable text layer found.", "Tidak ada lapisan teks yang dapat langsung dipakai."],
  ["A page failed to process. Check the model and job status.", "Ada halaman yang gagal dibaca. Periksa model dan status pekerjaan."],
  ["No OCR runs recorded.", "Tidak ada pembacaan OCR yang tercatat."],
  ["Waiting for all pages to finish reading.", "Menunggu semua halaman selesai dibaca."],
  ["Waiting for document classification.", "Menunggu klasifikasi dokumen."],
  ["No matching fields. Review the text and mark any missing values on the source.", "Belum ada isian yang cocok. Periksa teks lalu tandai nilai pada halaman sumber."],
  ["Different readings need a source check.", "Hasil pembacaan berbeda. Bandingkan bukti di halaman sumber."],
  ["Waiting for extracted values.", "Menunggu hasil ekstraksi."],
  ["No structured fields required rule validation; extracted text is ready.", "Teks sudah tersedia. Tidak ada kolom terstruktur yang perlu divalidasi."],
  ["Waiting for rule validation to finish.", "Menunggu validasi aturan selesai."],
  ["Routed to the Officer Review desk because required document items need verification.", "Diteruskan ke petugas untuk memeriksa kelengkapan wajib."],
  ["Marked as failed; inspect the error message or upload the file again.", "Pemrosesan gagal. Periksa pesan kesalahan atau unggah ulang berkas."],
  ["Marked Ready for use; no values are held for review.", "Siap digunakan. Tidak ada nilai yang perlu ditinjau."],
  ["Ready to export as JSON, CSV or XLSX with source locations.", "Siap diekspor sebagai JSON, CSV atau XLSX beserta lokasi bukti."],
  ["This version is available for review. Export requires ready status.", "Versi tersedia untuk pemeriksaan. Ekspor dari jejak menunggu status siap."],
  ["Processing failed before publishing. The original file remains safely encrypted.", "Pemrosesan gagal sebelum penerbitan. Berkas asli tetap terenkripsi."],
  ["Waiting for all stages to complete before publishing in one atomic transaction.", "Menunggu semua tahap selesai sebelum diterbitkan dalam satu transaksi."],
  ["Job cancelled before publication.", "Pekerjaan dibatalkan sebelum publikasi."],
  ["Local workflow is disabled.", "Alur lokal belum diaktifkan."],
  ["The rules changed. Reload before saving.", "Aturan sudah berubah. Muat ulang sebelum menyimpan."],
  ["Document not found.", "Dokumen tidak ditemukan."],
  ["Document not found.", "Dokumen tidak ditemukan"],
  ["Document workflow not found.", "Alur dokumen tidak ditemukan."],
  ["The version or decision has changed.", "Versi atau keputusan sudah berubah."],
  ["Resolve the issues or upload a corrected version.", "Selesaikan kekurangan atau unggah versi yang telah diperbaiki."],
  ["This document has changed. Check the latest results.", "Versi dokumen berubah. Periksa hasil pemrosesan terbaru."],
  ["Check the 16-digit NIK against the source document.", "Periksa kembali 16 digit NIK pada dokumen sumber"],
  ["Field not found.", "Field tidak ditemukan"],
  ["Unsupported document type.", "Jenis dokumen tidak didukung"],
  ["Family member row not found.", "Baris anggota KK tidak ditemukan"],
  ["Select at least one file.", "Minimal satu file diperlukan"],
  ["Document not found or access denied.", "Dokumen tidak ditemukan atau tidak diizinkan"],
  ["Document not found or access denied.", "Dokumen tidak ditemukan atau akses ditolak"],
  ["The output version has changed.", "Versi keluaran sudah berubah."],
  ["Export requires approval of the active version.", "Ekspor menunggu persetujuan versi aktif."],
  ["Export is on hold until the active version is approved.", "Ekspor ditahan sampai versi aktif disetujui."],
  ["Source evidence not found or access denied.", "Bukti sumber tidak ditemukan atau akses ditolak"],
  ["File not found or access denied.", "File tidak ditemukan atau akses ditolak"],
  ["Invalid page number.", "Nomor halaman tidak valid"],
  ["Page number exceeds the document length.", "Nomor halaman melebihi jumlah halaman dokumen"],
  ["An image has only one page.", "Dokumen gambar hanya memiliki 1 halaman"],
  ["Empty files are not supported.", "File kosong tidak diizinkan"],
  ["The Office file contains disallowed DTD or entity declarations.", "Berkas Office memuat deklarasi DTD/entitas yang tidak diizinkan"],
  ["The unpacked Office file exceeds the size limit.", "Berkas Office melebihi batas ukuran setelah diekstrak"],
  ["No readable text found in the Office file.", "Berkas Office tidak memuat teks yang dapat diproses"],
  ["The Office table exceeds the conversion limits. Split the table or upload a PDF.", "Tabel Office melebihi batas konversi. Bagi tabel atau unggah PDF."],
  ["The Word document is too long. Split the file or upload a PDF.", "Dokumen Word terlalu panjang. Bagi berkas atau unggah PDF."],
  ["An Office XML part is too large. Split the file or upload a PDF.", "Bagian XML Office terlalu besar. Bagi berkas atau unggah PDF."],
  ["An Excel formula has no saved result. Recalculate and save the workbook or upload a PDF.", "Rumus Excel belum memiliki hasil tersimpan. Hitung ulang dan simpan berkas atau unggah PDF."],
  ["Animated images are unsupported. Use PDF or TIFF for multiple pages.", "Gambar animasi tidak didukung. Unggah PDF atau TIFF untuk beberapa halaman."],
  ["The TIFF exceeds the processing memory limit. Split it into smaller files.", "Ukuran gambar TIFF melebihi memori pemrosesan. Bagi berkas menjadi beberapa bagian."],
] as const;
const english = new Map<string, string>(messages.map(([en, id]) => [id, en]));
const indonesian = new Map<string, string>(messages);

export function apiMessage(message: string): string {
  if (/^(Tipe file tidak valid berdasarkan magic bytes|PDF rusak atau tidak dapat diparsing|Gambar rusak atau tidak valid|Berkas Office rusak)/.test(message)) {
    return locale() === "id-ID"
      ? "Berkas tidak terbaca. Coba buka di perangkat Anda, lalu simpan ulang atau pilih berkas lain."
      : "This file could not be read. Open it on your device and save a new copy, or choose another file.";
  }
  if (message === "PDF terenkripsi password tidak didukung") {
    return locale() === "id-ID" ? "PDF terkunci. Pilih salinan tanpa kata sandi." : "This PDF is locked. Choose a copy without a password.";
  }
  if (/^Ukuran file melebihi batas maksimum/.test(message)) {
    return locale() === "id-ID" ? "Berkas terlalu besar. Bagi menjadi beberapa berkas lalu coba lagi."
      : "The file is too large. Split it into smaller files and try again.";
  }
  if (locale() === "id-ID") return indonesian.get(message) ?? message;
  return english.get(message) ?? message
    .replace(/^Jumlah halaman PDF \((\d+)\) di luar batas 1\.\.(\d+)$/, "PDF page count ($1) outside the allowed range of 1 to $2.")
    .replace(/^Jumlah halaman TIFF melebihi batas (\d+)\.$/, "The TIFF exceeds the limit of $1 pages.")
    .replace(/^Dimensi gambar halaman (\d+) \((\d+x\d+)\) di luar batas aman \(16\.\.(\d+) px\)$/, "Page $1 dimensions ($2) outside the range of 16 to $3 px.")
    .replace(/^Dimensi gambar \((\d+x\d+)\) di luar batas aman \(16\.\.(\d+) px\)$/, "Image dimensions ($1) outside the range of 16 to $2 px.");
}

// Numeric details vary by document. Cases correspond to app/document_flow.py.
export function traceDetail(detail: string): string {
  const text = apiMessage(detail);
  if (locale() === "en-US") {
    return text
      .replace(/^(\d+) halaman dibaca dan (\d+) belum selesai\.$/, "Pages read $1, pending $2.")
      .replace(/^(\d+) halaman dibaca dengan OCR lokal\.$/, "Pages read with local OCR: $1.")
      .replace(/^(\d+) halaman belum selesai diperiksa\.$/, "Pages awaiting checks: $1.");
  }
  if (text.startsWith("Type: ")) {
    return text.replace("Type: ", "Jenis: ").replace("Access level: ", "Tingkat akses: ")
      .replace("Mixed bundle: ", "Dokumen campuran: ").replaceAll("Family Card (KK)", "Kartu Keluarga (KK)")
      .replace("KTP (National ID)", "KTP").replace("Tax ID (NPWP)", "NPWP")
      .replace(/certificate/gi, "sertifikat").replace(/general document/gi, "dokumen umum")
      .replace(/unrecognized/gi, "tidak dikenali").replace("personal data (PII)", "data pribadi (PII)")
      .replace("confidential", "rahasia").replace("general", "umum");
  }
  return text
    .replace(/^(PNG|JPEG|WebP|TIFF) image, /, "Gambar $1, ")
    .replace(/, (\d+) pages?\.$/, ", $1 halaman.")
    .replace(/^Encrypted with Fernet and completed from the queue( by (.+))?\.$/, (_, __, worker) =>
      "Dienkripsi dengan Fernet dan selesai diproses" + (worker ? " oleh " + worker : "") + ".")
    .replace(/^Encrypted with Fernet and actively running( by (.+))? \(attempt (\d+)\)\.$/, (_, __, worker, n) =>
      "Dienkripsi dengan Fernet dan sedang diproses" + (worker ? " oleh " + worker : "") + " (percobaan " + n + ").")
    .replace(/^Encrypted with Fernet, but queue processing stopped after (\d+) attempts?\.$/, "Dienkripsi dengan Fernet. Pemrosesan berhenti setelah $1 percobaan.")
    .replace(/^(\d+) pages? contained native digital text and skipped OCR\.$/, "$1 halaman memiliki teks digital sehingga OCR dilewati.")
    .replace(/^Inspecting digital text layer across (\d+) pages?\.$/, "Memeriksa lapisan teks pada $1 halaman.")
    .replace(/^(\d+) of (\d+) pages saved encrypted; interrupted jobs resume without re-reading\.$/, "$1 dari $2 halaman tersimpan terenkripsi. Proses bisa dilanjutkan tanpa membaca ulang.")
    .replace(/^(\d+) of (\d+) pages written to encrypted checkpoints\.$/, "$1 dari $2 halaman tersimpan dalam titik pemulihan terenkripsi.")
    .replace(/^Stopped at (\d+) of (\d+) pages; completed checkpoints remain safely stored\.$/, "Berhenti pada $1 dari $2 halaman. Hasil sebelumnya tetap tersimpan.")
    .replace(/^(\d+) pages? checkpointed encrypted\.$/, "$1 halaman sudah disimpan terenkripsi.")
    .replace(/(\d+) values? extracted/, "$1 nilai diekstrak")
    .replace(/(\d+) KK member rows?/, "$1 baris anggota KK")
    .replace(/(\d+) officer-taught regions?/, "$1 area yang ditandai petugas")
    .replace(/^(\d+) values? passed rules; /, "$1 nilai lolos aturan. ")
    .replace(/(\d+) values? flagged for review/, "$1 nilai perlu tinjauan")
    .replace(/(\d+) required fields? missing/, "$1 kolom wajib belum terisi")
    .replace(/^All (\d+) values? passed format, date order, and NIK cross-checks\.$/, "Semua $1 nilai lolos pemeriksaan format, urutan tanggal, dan NIK.")
    .replace(/^Routed to the Officer Review desk because (\d+) values? need verification\.$/, "Diteruskan ke petugas untuk memeriksa $1 nilai.");
}
