export type PageKey = "ringkasan" | "dokumen" | "tinjauan" | "siklus" | "alur";

export interface UserProfile {
  user_id: string;
  username: string;
  tenant_id: string;
  role: string;
  permissions: string[];
  view_mode: "client" | "evaluator";
  allowed_pages: PageKey[];
}

export interface DocumentSummary {
  document_id: string;
  filename: string;
  mime_type: string;
  doc_type: string;
  sensitivity: string;
  status: string;
  version: number;
  is_demo_data: boolean;
  page_count: number;
  ocr_pages_count: number;
  processed_pages_count: number;
  processing_ms?: number;
  current_stage: string;
}

export interface ExtractedFieldItem {
  id: string;
  field_name: string;
  field_value: string | null;
  status: string;
  confidence: number;
  page_num: number;
  bbox: number[] | null;
  reviewed_by: string | null;
  schema_version?: string | null;
  ocr_engine?: string | null;
}

export interface KKMemberItem {
  id: string;
  row_index: number;
  nama_lengkap: string | null;
  nik: string | null;
  jenis_kelamin: string | null;
  tempat_lahir: string | null;
  tanggal_lahir: string | null;
  agama: string | null;
  jenis_pekerjaan: string | null;
  row_valid: boolean;
  status: string;
  confidence: number;
  page_num: number;
}

export interface DetectedTableItem {
  table_id: string;
  page_num: number;
  n_rows: number;
  n_cols: number;
  headers: string[];
  rows: string[][];
}

export interface GenericPairItem {
  label: string;
  value: string;
  page_num: number;
}

export interface DocumentPageItem {
  page_num: number;
  extraction_method: string | null;
  page_doc_type: string | null;
  status: string;
  attempts: number;
  processing_ms: number | null;
  word_count?: number;
  text?: string | null;
  redacted?: boolean;
}

export interface DocumentDetail extends DocumentSummary {
  active_version_id: string | null;
  error_message: string | null;
  processing_ms?: number;
  word_count?: number;
  ocr_engine?: string;
  ocr_device?: string;
  pages: DocumentPageItem[];
  detected_tables?: DetectedTableItem[];
  generic_pairs?: GenericPairItem[];
  fields: ExtractedFieldItem[];
  kk_members: KKMemberItem[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function parseError(resp: Response): Promise<never> {
  let detail = `Permintaan gagal dengan kode HTTP ${resp.status}`;
  try {
    const body = await resp.json();
    if (typeof body?.detail === "string") {
      detail = body.detail;
    } else if (Array.isArray(body?.detail)) {
      detail = body.detail.map((x: { msg?: string }) => x.msg || JSON.stringify(x)).join("; ");
    }
  } catch {
    // fallback to status message
  }
  throw new ApiError(resp.status, detail);
}

export function authHeaders(token: string): Record<string, string> {
  return { Authorization: `Bearer ${token}` };
}

export async function loginApi(username: string, password: string): Promise<string> {
  const resp = await fetch("/api/v1/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!resp.ok) await parseError(resp);
  const data = await resp.json();
  return data.access_token as string;
}

export async function fetchMe(token: string): Promise<UserProfile> {
  const resp = await fetch("/api/v1/auth/me", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as UserProfile;
}

export async function fetchDocuments(token: string): Promise<DocumentSummary[]> {
  const resp = await fetch("/api/v1/documents", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  const data = await resp.json();
  return (data.documents || []) as DocumentSummary[];
}

export async function fetchDocumentDetail(token: string, documentId: string): Promise<DocumentDetail> {
  const resp = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}`, {
    headers: authHeaders(token),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as DocumentDetail;
}

export async function uploadDocumentFile(
  token: string,
  file: File,
  isDemoData: boolean
): Promise<{ document_id: string; filename: string; status: string; page_count: number }> {
  const fd = new FormData();
  fd.append("files", file);
  fd.append("is_demo_data", isDemoData ? "true" : "false");
  const resp = await fetch("/api/v1/documents/batch", {
    method: "POST",
    headers: authHeaders(token),
    body: fd,
  });
  if (!resp.ok) await parseError(resp);
  const data = await resp.json();
  return data.documents[0];
}

export async function replaceDocumentVersion(
  token: string,
  documentId: string,
  file: File
): Promise<{ document_id: string; version_num: number; status: string }> {
  const fd = new FormData();
  fd.append("file", file);
  const resp = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}/versions`, {
    method: "POST",
    headers: authHeaders(token),
    body: fd,
  });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function submitReviewPatch(
  token: string,
  documentId: string,
  payload: {
    target_type: "field" | "kk_member" | "doc_type";
    target_id: string;
    new_value: string;
    reason: string;
    is_audit_sample?: boolean;
  }
): Promise<void> {
  const resp = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}/review`, {
    method: "PATCH",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
}

export async function fetchEvidenceItem(
  token: string,
  documentId: string,
  evidenceId: string
): Promise<Record<string, unknown>> {
  const resp = await fetch(
    `/api/v1/documents/${encodeURIComponent(documentId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { headers: authHeaders(token) }
  );
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function fetchPagePreviewObjectUrl(
  token: string,
  documentId: string,
  pageNum: number
): Promise<string> {
  const resp = await fetch(
    `/api/v1/documents/${encodeURIComponent(documentId)}/pages/${pageNum}/preview`,
    { headers: authHeaders(token) }
  );
  if (!resp.ok) await parseError(resp);
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export async function downloadDocumentExport(
  token: string,
  documentId: string,
  filename: string,
  format: "json" | "csv"
): Promise<void> {
  const resp = await fetch(
    `/api/v1/documents/${encodeURIComponent(documentId)}/export?format=${format}`,
    { headers: authHeaders(token) }
  );
  if (!resp.ok) await parseError(resp);
  const blob = await resp.blob();
  const baseName = filename.replace(/\.[^.]+$/, "") || "dokumen";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName}-ekstraksi.${format}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface FieldQualityRow {
  fields_reviewed: number;
  auto_accepted_total: number;
  auto_accepted_reviewed: number;
  auto_accepted_corrected: number;
  auto_accepted_accuracy: number | null;
  auto_accepted_accuracy_lower_95?: number | null;
  audit_sample_reviewed?: number;
  audit_sample_accuracy?: number | null;
  audit_sample_accuracy_lower_95?: number | null;
  flagged_reviewed: number;
  flagged_corrected: number;
  flagged_really_wrong_rate: number | null;
  missing_filled_by_reviewer: number;
  review_coverage_of_auto_accepted: number | null;
}

export interface FieldQualityVersionRow extends FieldQualityRow {
  document_type: string;
  schema_version: string;
  ocr_engine: string;
}

export interface FieldQualityReport {
  overall: FieldQualityRow;
  by_document_type: (FieldQualityRow & { document_type: string })[];
  by_field: (FieldQualityRow & { document_type: string; field_name: string })[];
  by_version?: FieldQualityVersionRow[];
}

export async function fetchFieldQuality(
  token: string,
  options?: { schemaVersion?: string; auditOnly?: boolean }
): Promise<FieldQualityReport> {
  const qs = new URLSearchParams();
  if (options?.schemaVersion) qs.set("schema_version", options.schemaVersion);
  if (options?.auditOnly) qs.set("audit_only", "true");
  const url = qs.toString() ? `/api/v1/quality/fields?${qs.toString()}` : "/api/v1/quality/fields";
  const resp = await fetch(url, { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export interface FieldLabels {
  fields: Record<string, string>;
  certificateTypes: Record<string, string>;
}

const BASE_FIELD_LABELS: Record<string, string> = {
  nik: "NIK",
  npwp: "NPWP",
  nomor_npwp: "Nomor NPWP",
  nama: "Nama",
  nama_wajib_pajak: "Nama wajib pajak",
  tanggal_lahir: "Tanggal lahir",
  tempat_lahir: "Tempat lahir",
  status_perkawinan: "Status perkawinan",
  golongan_darah: "Golongan darah",
  berlaku_hingga: "Berlaku hingga",
  alamat: "Alamat",
  jenis_kelamin: "Jenis kelamin",
  agama: "Agama",
  pekerjaan: "Pekerjaan",
  kewarganegaraan: "Kewarganegaraan",
  kpp: "KPP terdaftar",
  tanggal_terdaftar: "Tanggal terdaftar",
  jenis_sertifikat: "Jenis sertifikat",
  nomor_sertifikat: "Nomor sertifikat",
  penerbit: "Penerbit",
  tanggal_terbit: "Tanggal terbit",
  tipe_sertifikat: "Tipe sertifikat",
};

/** Human labels for extracted fields. Falls back to the built-in list when the server has no schema catalog. */
export async function fetchFieldLabels(token: string): Promise<FieldLabels> {
  const labels: FieldLabels = { fields: { ...BASE_FIELD_LABELS }, certificateTypes: {} };
  try {
    const resp = await fetch("/api/v1/certificate-schemas", { headers: authHeaders(token) });
    if (!resp.ok) return labels;
    const data = (await resp.json()) as {
      schemas: { key: string; title: string; fields: { name: string; label: string }[] }[];
    };
    for (const schema of data.schemas) {
      labels.certificateTypes[schema.key] = schema.title;
      for (const f of schema.fields) {
        if (!(f.name in labels.fields)) labels.fields[f.name] = f.label;
      }
    }
  } catch {
    /* keep the built-in labels */
  }
  return labels;
}
