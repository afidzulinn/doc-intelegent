import { t, locale, decimal, translatedLabel } from "./i18n";
/** Plain-language localized names for values the API reports in technical shorthand. */

/** A duration in plain words: "kurang dari 1 detik", "2.4 s", "31 s". */
export function plainDuration(ms: number | null): string {
  if (ms === null) return "-";
  if (ms < 1000) return t("less than 1 second");
  const seconds = ms / 1000;
  return `${seconds < 10 ? decimal(seconds, 1) : Math.round(seconds)} s`;
}

/** Human-readable localized document type labels. */
export const DOC_TYPE_LABELS: Record<string, string> = {
  ktp: "KTP (National ID)",
  kk: "Family Card (KK)",
  npwp: "NPWP",
  akta_lahir: "Birth certificate",
  invoice_kesehatan: "Health invoice or receipt",
  sertifikat: "Certificate",
  dokumen_umum: "General document",
  unrecognized: "Unrecognized",
  campuran: "Mixed file",
  dilewati: "Skipped",
};

export function docTypeLabel(docType: string): string {
  return translatedLabel(DOC_TYPE_LABELS[docType]) ?? docType;
}

/** Format a 0..1 ratio into localized percentage text (e.g. "12.3%"). */
export function formatPercent(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined || Number.isNaN(ratio)) return "-";
  const pct = ratio * 100;
  return `${pct.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`;
}

/** Format milliseconds into plain seconds (e.g. "0.30 s"). */
export function formatSeconds(ms: number | null | undefined, digits = 2): string {
  if (ms === null || ms === undefined || Number.isNaN(ms)) return "-";
  const sec = ms / 1000;
  return `${sec.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits })} s`;
}

/** Format ISO timestamp into compact localized local date-time. */
export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(locale(), {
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

/** A document, field, drift, or model status in plain language. */
export function statusLabel(status: string): string {
  switch (status) {
    case "ready":
      return t("Ready");
    case "needs_review":
    case "perlu_verifikasi":
      return t("Needs review");
    case "ditemukan":
      return t("Detected");
    case "tidak_ditemukan":
      return t("Not found");
    case "terverifikasi":
      return t("Verified");
    case "completed":
    case "done":
      return t("Completed");
    case "processing":
      return t("Processing");
    case "queued":
    case "pending":
      return t("Queued");
    case "cancelled":
      return t("Cancelled");
    case "failed":
      return t("Failed");
    case "live":
      return t("Active");
    case "shadow":
      return t("Simulation");
    case "candidate":
      return t("Candidate");
    case "archived":
      return t("Archived");
    case "rolled_back":
      return t("Rolled back");
    case "normal":
      return "Normal";
    case "warning":
      return t("Warning");
    case "alert":
      return t("Re-evaluation needed");
    case "passed":
      return t("Passed");
    case "blocked":
      return t("Held");
    case "split":
      return t("Split into documents");
    case "superseded":
      return t("Replaced by a newer version");
    default:
      return status;
  }
}

/** localized stage description derived from document status and page counters. */
export function stageLabel(
  status: string,
  processedPages: number,
  pageCount: number,
  errorMessage?: string | null
): string {
  if (status === "queued") return t("Queued for processing");
  if (status === "processing") return t("Processing page {0} of {1}", processedPages, Math.max(pageCount, 1));
  if (status === "needs_review") return t("Needs officer review");
  if (status === "ready") return t("Ready for export");
  if (status === "failed") return errorMessage || t("Processing failed");
  return statusLabel(status);
}

/** "pelabuhan_muat" as "Pelabuhan muat", for custom fields not listed in built-in labels. */
export function humanizeFieldName(name: string): string {
  const [group, ...rest] = name.split(".");
  if (group === "tabel" && rest.length === 3) return t("Table {0}, row {1}: {2}", rest[0], rest[1], humanizeFieldName(rest[2]));
  if (group === "rincian" && rest.length === 2) return t("Item {0}: {1}", rest[0], humanizeFieldName(rest[1]));
  if (rest.length) return humanizeFieldName(rest.join("_"));
  const spaced = name.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}
