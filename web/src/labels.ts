/** Plain-language names for values the API reports in technical shorthand. */

/** A duration the way people say it: "kurang dari 1 detik", "2,4 detik", "31 detik". */
export function plainDuration(ms: number | null): string {
  if (ms === null) return "-";
  if (ms < 1000) return "kurang dari 1 detik";
  const seconds = ms / 1000;
  return `${seconds < 10 ? seconds.toFixed(1).replace(".", ",") : Math.round(seconds)} detik`;
}

/** Badge style for a document or field status. */
export function statusBadgeClass(status: string): string {
  if (status === "ready" || status === "terverifikasi" || status === "ditemukan" || status === "completed") {
    return "badge badge-ready";
  }
  if (status === "perlu_verifikasi" || status === "needs_review") return "badge badge-review";
  if (status === "failed") return "badge badge-danger";
  return "badge badge-neutral";
}

/** A document or field status in words a non-technical reader uses. */
export function statusLabel(status: string): string {
  switch (status) {
    case "ready":
      return "Siap";
    case "needs_review":
    case "perlu_verifikasi":
      return "Perlu dicek";
    case "ditemukan":
      return "Terbaca";
    case "tidak_ditemukan":
      return "Kosong";
    case "terverifikasi":
      return "Terverifikasi";
    case "completed":
    case "done":
      return "Selesai";
    case "processing":
      return "Diproses";
    case "queued":
    case "pending":
      return "Antrean";
    case "failed":
      return "Gagal";
    default:
      return status;
  }
}

/** "pelabuhan_muat" as "Pelabuhan muat", for fields a person added that no schema names. */
export function humanizeFieldName(name: string): string {
  const spaced = name.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}
