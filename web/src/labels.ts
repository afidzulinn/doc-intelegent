/** Plain-language Indonesian names for values the API reports in technical shorthand. */

/** A duration in plain words: "kurang dari 1 detik", "2.4 s", "31 s". */
export function plainDuration(ms: number | null): string {
  if (ms === null) return "-";
  if (ms < 1000) return "kurang dari 1 detik";
  const seconds = ms / 1000;
  return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
}

/** Human-readable Indonesian document type labels. */
export const DOC_TYPE_LABELS: Record<string, string> = {
  ktp: "Kartu Tanda Penduduk (KTP)",
  kk: "Kartu Keluarga (KK)",
  npwp: "NPWP",
  sertifikat: "Sertifikat",
  dokumen_umum: "Dokumen umum",
  unrecognized: "Belum dikenali",
};

export function docTypeLabel(docType: string): string {
  return DOC_TYPE_LABELS[docType] ?? docType;
}

/** Format a 0..1 ratio into Indonesian percentage text (e.g. "12.3%"). */
export function formatPercent(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "-";
  const pct = ratio * 100;
  return `${pct.toLocaleString("id-ID", { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`;
}

/** Format milliseconds into plain seconds (e.g. "0.30 s"). */
export function formatSeconds(ms: number | null | undefined, digits = 2): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return "-";
  const sec = ms / 1000;
  return `${sec.toLocaleString("id-ID", { minimumFractionDigits: digits, maximumFractionDigits: digits })} s`;
}

/** Format ISO timestamp into compact Indonesian local date-time. */
export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("id-ID", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** Badge style for a document, field, drift, or model status. */
export function statusBadgeClass(status: string): string {
  if (
    status === "ready" ||
    status === "terverifikasi" ||
    status === "ditemukan" ||
    status === "completed" ||
    status === "live" ||
    status === "normal" ||
    status === "passed"
  ) {
    return "badge badge-ready";
  }
  if (
    status === "perlu_verifikasi" ||
    status === "needs_review" ||
    status === "warning" ||
    status === "shadow" ||
    status === "candidate"
  ) {
    return "badge badge-review";
  }
  if (status === "failed" || status === "alert" || status === "blocked" || status === "rolled_back") {
    return "badge badge-danger";
  }
  return "badge badge-neutral";
}

/** A document, field, drift, or model status in plain Indonesian. */
export function statusLabel(status: string): string {
  switch (status) {
    case "ready":
      return "Siap";
    case "needs_review":
    case "perlu_verifikasi":
      return "Perlu tinjauan";
    case "ditemukan":
      return "Terbaca";
    case "tidak_ditemukan":
      return "Belum ditemukan";
    case "terverifikasi":
      return "Terverifikasi";
    case "completed":
    case "done":
      return "Selesai";
    case "processing":
      return "Sedang diproses";
    case "queued":
    case "pending":
      return "Dalam antrean";
    case "cancelled":
      return "Dibatalkan";
    case "failed":
      return "Gagal";
    case "live":
      return "Aktif";
    case "shadow":
      return "Simulasi";
    case "candidate":
      return "Kandidat";
    case "archived":
      return "Diarsipkan";
    case "rolled_back":
      return "Dipulihkan";
    case "normal":
      return "Normal";
    case "warning":
      return "Peringatan";
    case "alert":
      return "Perlu evaluasi ulang";
    case "passed":
      return "Lulus";
    case "blocked":
      return "Ditahan";
    default:
      return status;
  }
}

/** Indonesian stage description derived from document status and page counters. */
export function stageLabel(
  status: string,
  processedPages: number,
  pageCount: number,
  errorMessage?: string | null
): string {
  if (status === "queued") return "Queued for processing";
  if (status === "processing") return `Processing page ${processedPages} of ${Math.max(pageCount, 1)}`;
  if (status === "needs_review") return "Needs officer review";
  if (status === "ready") return "Ready for export";
  if (status === "failed") return errorMessage || "Processing failed";
  return statusLabel(status);
}

/** "pelabuhan_muat" as "Pelabuhan muat", for custom fields not listed in built-in labels. */
export function humanizeFieldName(name: string): string {
  const spaced = name.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}
