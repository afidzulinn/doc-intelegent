import { apiMessage } from "../i18n/apiMessages";
import { t } from "../i18n";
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
  created_at?: string;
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
  parent_id?: string | null;
  source_pages?: number[];
}

export interface DocumentTypeOption {
  key: string;
  title: string;
  group: string;
  sensitivity: string;
  fields: string[];
}

export interface LinkedDocument {
  document_id: string;
  filename: string;
  doc_type?: string;
  status?: string;
  source_pages?: number[];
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
  member_fields?: Record<string, string|null> | null;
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
  /** Row box on the source page in pixels [x0, y0, x1, y1], or null when unknown. */
  bbox?: number[] | null;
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
  requested_types?: string[];
  parent?: LinkedDocument | null;
  children?: LinkedDocument[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function parseError(resp: Response): Promise<never> {
  let detail = t("Request failed with HTTP {0}", resp.status);
  try {
    const body = await resp.json();
    if (typeof body?.detail === "string") {
      detail = apiMessage(body.detail);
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

export async function workspaceSession(signal: AbortSignal): Promise<{access_token:string;managed:boolean}> {
  const response = await fetch("/api/v1/workspace/session", {
    method:"POST", headers:{"X-DocIntel-Workspace":"local"}, signal, cache:"no-store",
  });
  if (!response.ok) await parseError(response);
  return response.json();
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

export async function fetchDocumentTypes(token: string): Promise<DocumentTypeOption[]> {
  const resp = await fetch("/api/v1/document-types", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return ((await resp.json()).types || []) as DocumentTypeOption[];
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
  isDemoData: boolean,
  docTypes: string[] = []
): Promise<{ document_id: string; filename: string; status: string; page_count: number }> {
  const fd = new FormData();
  fd.append("files", file);
  fd.append("is_demo_data", isDemoData ? "true" : "false");
  docTypes.forEach(key => fd.append("doc_types", key));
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
    mark_missing?: boolean;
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
  pageNum: number,
  versionId?: string | null,
  signal?: AbortSignal
): Promise<string> {
  const query = versionId ? "?version_id=" + encodeURIComponent(versionId) : "";
  const resp = await fetch(
    `/api/v1/documents/${encodeURIComponent(documentId)}/pages/${pageNum}/preview` + query,
    { headers: authHeaders(token), signal }
  );
  if (!resp.ok) await parseError(resp);
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export type ExportFormat = "json" | "csv" | "xlsx";

export async function downloadDocumentExport(
  token: string,
  documentId: string,
  filename: string,
  format: ExportFormat,
  versionId?: string
): Promise<void> {
  const params = new URLSearchParams({format});
  if (versionId) params.set("version_id", versionId);
  const resp = await fetch(
    `/api/v1/documents/${encodeURIComponent(documentId)}/export?${params}`,
    { headers: authHeaders(token) }
  );
  if (!resp.ok) await parseError(resp);
  const blob = await resp.blob();
  const baseName = filename.replace(/\.[^.]+$/, "") || "document";
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName}-extraction.${format}`;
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

export interface EvaluationMetric {
  name: string;
  definition?: string;
  numerator: number | null;
  denominator: number | null;
  score: number | null;
  sample_size: number;
  unit?: string;
  ci_low: number | null;
  ci_high: number | null;
  note?: string;
}

export interface EvaluationTarget {
  metric: string;
  operator: ">=" | "<=";
  target: number;
  score: number | null;
  ci_low: number | null;
  ci_high: number | null;
  sample_size: number;
  status: "PASS" | "FAIL" | "INSUFFICIENT_DATA" | "NOT_EVALUATED";
}

export interface EvaluationRun {
  run: string | null;
  config?: {
    code_version?: string;
    split?: string;
    variants?: string[];
    configurations?: string[];
    primary_configuration?: string;
    hardware?: { cpu_model?: string; gpus?: unknown[]; ram_gb?: number };
    not_evaluated?: Record<string, string>;
  };
  dataset?: { dataset?: string; dataset_version?: string; data_kind?: string; split?: string };
  targets?: EvaluationTarget[];
  groups?: Record<string, EvaluationMetric[]>;
}

/** Overall metrics of the newest evaluation run, or {run: null} when none was written. */
export async function fetchLatestEvaluation(token: string): Promise<EvaluationRun> {
  const resp = await fetch("/api/v1/quality/evaluation", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export interface FieldLabels {
  fields: Record<string, string>;
  certificateTypes: Record<string, string>;
}

const BASE_FIELD_LABELS: Record<string, string> = {
  nik: "NIK (National ID)",
  npwp: "NPWP (Tax ID)",
  nomor_npwp: "NPWP Number",
  nama: "Full Name",
  nama_wajib_pajak: "Taxpayer Name",
  tanggal_lahir: "Date of Birth",
  tempat_lahir: "Place of Birth",
  status_perkawinan: "Marital Status",
  golongan_darah: "Blood Type",
  berlaku_hingga: "Valid Until",
  berlaku_sampai: "Valid Until",
  alamat: "Address",
  alamat_pabrik: "Factory Address",
  alamat_usaha: "Business Address",
  jenis_kelamin: "Gender",
  agama: "Religion",
  pekerjaan: "Occupation",
  kewarganegaraan: "Nationality",
  kpp: "Registered Tax Office (KPP)",
  tanggal_terdaftar: "Registration Date",
  jenis_sertifikat: "Certificate Type",
  nomor_sertifikat: "Certificate Number",
  penerbit: "Issuer",
  tanggal_terbit: "Issue Date",
  tipe_sertifikat: "Certificate Category",
  bahan_fumigan: "Fumigant",
  barang_difumigasi: "Fumigated Goods",
  barang_dipertanggungkan: "Insured Goods",
  berat: "Weight",
  deskripsi_barang: "Goods Description",
  dosis: "Dosage",
  durasi: "Exposure Duration",
  eksportir: "Exporter",
  hasil: "Result",
  jenis_hak: "Land Right Type",
  jenis_risiko: "Covered Risk",
  jumlah_barang: "Quantity",
  kapal: "Vessel",
  kbli: "KBLI Code",
  kesimpulan: "Conclusion",
  kode_hs: "HS Code",
  komoditas: "Commodity",
  kondisi: "Coverage Conditions",
  lokasi: "Fumigation Location",
  lokasi_inspeksi: "Inspection Location",
  lokasi_tanah: "Land Location",
  luas_tanah: "Land Area",
  merek: "Brand",
  model_rantai_pasok: "Supply Chain Model",
  nama_pelaku_usaha: "Business Name",
  nama_pemegang: "Certificate Holder",
  negara_asal: "Country of Origin",
  negara_pembeli: "Buyer Country",
  negara_tujuan: "Destination Country",
  nib_bidang: "Land Parcel ID (NIB)",
  nilai_pertanggungan: "Insured Value",
  nomor_batch: "Batch / Lot Number",
  nomor_bl: "B/L Number",
  nomor_invoice: "Invoice Number",
  nomor_kontainer: "Container Number",
  nomor_sni: "SNI Number",
  nomor_surat_ukur: "Survey Letter Number",
  pelanggan: "Customer",
  pembeli_luar_negeri: "Foreign Buyer",
  pemegang_hak: "Rights Holder",
  penerima_barang: "Consignee",
  persentase_pertanggungan: "Coverage Percentage",
  produk: "Product",
  ruang_lingkup: "Scope",
  rute: "Shipping Route",
  skala_usaha: "Business Scale",
  standar_iso: "ISO Standard",
  suhu: "Temperature",
  tanggal_akhir: "Valid Until",
  tanggal_analisis: "Analysis Date",
  tanggal_fumigasi: "Fumigation Date",
  tanggal_inspeksi: "Inspection Date",
  tanggal_mulai: "Valid From",
  tanggal_sampel: "Sample Date",
  tanggal_sertifikasi_awal: "Initial Certification Date",
  tertanggung: "Insured Party",
};

const BASE_CERTIFICATE_TYPES: Record<string, string> = {
  coo_ska: "Certificate of Origin (SKA)",
  coa: "Certificate of Analysis (Lab Test)",
  inspeksi: "Certificate of Inspection / Quality",
  fitosanitari: "Phytosanitary / Health Certificate",
  fumigasi: "Fumigation Certificate",
  asuransi_kargo: "Marine Cargo Insurance Policy",
  nib: "Business Identification Number (NIB / OSS)",
  halal: "Halal Certificate",
  sni: "SNI Product Compliance Certificate",
  iso: "ISO Management System Certificate",
  svlk: "Timber Legality Certificate (SVLK / PHPL)",
  rspo: "RSPO Sustainability Certificate",
  shm_shgb: "Land Title Certificate (SHM / SHGB)",
  polis_penjaminan: "Export Credit Guarantee / Insurance Policy (LPEI)",
};

/** Base labels for extracted fields, localized in the UI. Falls back cleanly when custom schemas add new fields. */
export async function fetchFieldLabels(token: string): Promise<FieldLabels> {
  const labels: FieldLabels = {
    fields: { ...BASE_FIELD_LABELS },
    certificateTypes: { ...BASE_CERTIFICATE_TYPES },
  };
  try {
    const resp = await fetch("/api/v1/certificate-schemas", { headers: authHeaders(token) });
    if (!resp.ok) return labels;
    const data = (await resp.json()) as {
      schemas: { key: string; title: string; fields: { name: string; label: string }[] }[];
    };
    for (const schema of data.schemas) {
      if (!(schema.key in labels.certificateTypes)) {
        labels.certificateTypes[schema.key] = schema.title;
      }
      for (const f of schema.fields) {
        if (!(f.name in labels.fields)) labels.fields[f.name] = f.label;
      }
    }
  } catch {
    /* keep the built-in labels */
  }
  return labels;
}
