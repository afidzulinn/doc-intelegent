export interface UserProfile {
  user_id: string;
  username: string;
  tenant_id: string;
  role: string;
  permissions: string[];
  view_mode: "client" | "evaluator";
  allowed_pages: Array<"dokumen" | "chat" | "evaluasi" | "sizing">;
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

export interface DocumentDetail extends DocumentSummary {
  active_version_id: string | null;
  error_message: string | null;
  pages: Array<{
    page_num: number;
    extraction_method: string | null;
    page_doc_type: string | null;
    status: string;
    attempts: number;
    processing_ms: number | null;
  }>;
  fields: ExtractedFieldItem[];
  kk_members: KKMemberItem[];
}

export interface CitationItem {
  evidence_id: string;
  document_id: string;
  filename: string;
  version?: number;
  page_num: number;
  section_title?: string;
  excerpt?: string;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function parseError(resp: Response): Promise<never> {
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

function authHeaders(token: string): Record<string, string> {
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
  payload: { target_type: "field" | "kk_member" | "doc_type"; target_id: string; new_value: string; reason: string }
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

export async function streamQuery(
  token: string,
  payload: {
    question: string;
    document_id?: string | null;
    top_k?: number;
    retrieval_mode?: string;
    context_reduction?: string;
    model?: string | null;
  },
  handlers: {
    onStage?: (info: Record<string, unknown>) => void;
    onDelta?: (delta: string) => void;
    onReset?: () => void;
    onResult?: (result: Record<string, unknown>) => void;
  }
): Promise<void> {
  const resp = await fetch("/api/v1/query/stream", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
  if (!resp.body) throw new ApiError(500, "Stream respons kosong dari server");

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";
    for (const block of parts) {
      for (const line of block.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const evt = JSON.parse(line.slice(6));
        if (evt.event === "stage" && handlers.onStage) {
          handlers.onStage(evt);
        } else if (evt.event === "delta" && handlers.onDelta) {
          handlers.onDelta(String(evt.delta || ""));
        } else if (evt.event === "reset" && handlers.onReset) {
          handlers.onReset();
        } else if (evt.event === "error") {
          throw new ApiError(Number(evt.status_code || 500), String(evt.detail || "Terjadi kesalahan streaming"));
        } else if (evt.event === "result" && handlers.onResult) {
          handlers.onResult(evt);
        }
      }
    }
  }
}

export interface LocalModels {
  llm: { id: string; label: string; size_mb: number; active: boolean }[];
  active_llm: string | null;
  llm_switchable: boolean;
  ocr: { id: string; label: string; installed: boolean; active: boolean }[];
  embedding: { id: string; device: string };
}

export async function fetchLocalModels(token: string): Promise<LocalModels> {
  const resp = await fetch("/api/v1/models", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function submitFeedbackApi(
  token: string,
  payload: {
    question: string;
    system_answer: string | null;
    verdict: "approved" | "corrected" | "rejected";
    corrected_answer?: string;
    verified_chunk_ids: string[];
    rejected_chunk_ids: string[];
  }
): Promise<void> {
  const resp = await fetch("/api/v1/feedback", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
}

export async function fetchEvalPresets(token: string): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/eval/presets", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function fetchEvalRuns(token: string): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/eval/runs", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function runEvalCompareApi(
  token: string,
  payload: Record<string, unknown>
): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/eval/compare", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function saveManualGradeApi(
  token: string,
  runId: string,
  payload: {
    sample_index: number;
    configuration_id: string;
    answer_correct: boolean | null;
    citation_supported: boolean | null;
    abstention_correct: boolean | null;
    notes?: string;
  }
): Promise<void> {
  const resp = await fetch(`/api/v1/eval/runs/${encodeURIComponent(runId)}/manual-grade`, {
    method: "PATCH",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
}

export async function fetchBenchmarkCatalog(
  token: string,
  params: Record<string, string>
): Promise<Record<string, unknown>> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== "" && v !== "all") qs.set(k, v);
  }
  const url = qs.toString() ? `/api/v1/benchmarks/catalog?${qs.toString()}` : "/api/v1/benchmarks/catalog";
  const resp = await fetch(url, { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function calculateSizingApi(
  token: string,
  payload: Record<string, number>
): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/benchmarks/calculate", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function downloadBenchmarkCsv(token: string): Promise<void> {
  const resp = await fetch("/api/v1/benchmarks/matrix.csv", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "capacity-matrix.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
