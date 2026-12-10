import { authHeaders, parseError } from "./client";

export interface OpsOverview {
  queue: {
    queued: number;
    processing: number;
    ready: number;
    needs_review: number;
    failed: number;
    total_documents: number;
    total_pages: number;
    active_workers: number;
    avg_ms_per_page: number | null;
    avg_ms_per_document: number | null;
  };
  review_metrics: {
    review_rate: number | null;
    flagged_fields_open: number;
    flagged_members_open: number;
    auto_accepted_fields: number;
    reviewed_fields_total: number;
    audit_samples_checked: number;
    audit_errors_found: number;
    bayesian_lower_bound_95: number | null;
  };
  loop_status: {
    live_model_version: string;
    live_ocr_engine: string;
    live_ocr_device: string;
    live_ocr_precision: string;
    live_review_threshold: number;
    label_store_count: number;
    golden_set_count: number;
    drift_status: "normal" | "warning" | "alert";
    shadow_active: boolean;
    candidate_pending: boolean;
  };
  hardware: {
    cpu_name: string;
    cpu_threads: number;
    ram_total_gb: number;
    gpu_name: string | null;
    gpu_vram_total_mb: number | null;
    ocr_vram_limit_mb: number;
    vlm_vram_measured_mb: number | null;
    offline_mode: boolean;
  };
  benchmarks: {
    synthetic_60: {
      available: boolean;
      documents?: number;
      values_checked?: number;
      auto_correct?: number;
      reviewed_correct?: number;
      held?: number;
      wrong_passed?: number;
      ms_per_document?: number;
      seconds_total?: number;
      progression?: Array<{
        label: string;
        ms_per_doc: number;
        auto_correct: number;
        wrong_passed: number;
      }>;
    };
    real_scans: {
      available: boolean;
      documents?: number;
      pages?: number;
      ready?: number;
      needs_review?: number;
      seconds_total?: number;
      ms_per_page?: number;
      source?: string;
    };
  };
}

export interface ReviewQueueItem {
  document_id: string;
  filename: string;
  doc_type: string;
  target_type: "field" | "kk_member";
  target_id: string;
  field_name: string;
  field_label: string;
  field_value: string | null;
  status: string;
  confidence: number;
  page_num: number;
  bbox: number[] | null;
  evidence_snippet: string | null;
  created_at: string | null;
}

export interface ReviewQueueResponse {
  mode: "flagged" | "spot_check";
  total_open_flagged: number;
  total_eligible_spot_check: number;
  items: ReviewQueueItem[];
}

export interface ModelVersionItem {
  id: string;
  version_tag: string;
  ocr_engine: string;
  precision: string;
  review_threshold: number;
  cascade_enabled: boolean;
  status: "live" | "shadow" | "candidate" | "archived" | "rolled_back";
  checksum_sha256: string | null;
  training_label_count: number;
  golden_eval: {
    passed: boolean;
    wrong_values_passed: number;
    auto_accepted: number;
    total_values: number;
    flag_rate: number;
    avg_ms: number | null;
    evaluated_at?: string;
  } | null;
  shadow_metrics: {
    documents_compared: number;
    mean_agreement_rate: number | null;
    live_flag_rate: number | null;
    shadow_flag_rate: number | null;
    started_at?: string;
  } | null;
  notes: string | null;
  created_at: string;
  deployed_at: string | null;
}

export interface AutoMlRunItem {
  id: string;
  trigger_reason: string;
  status: string;
  candidate_version_id: string | null;
  safeguard_passed: boolean;
  safeguard_notes: string | null;
  metrics: Record<string, unknown>;
  started_at: string;
  completed_at: string | null;
}

export interface MlOverview {
  drift: {
    status: "normal" | "warning" | "alert";
    flag_rate: number | null;
    flag_rate_threshold: number;
    audit_error_rate: number | null;
    audit_error_threshold: number;
    audit_samples: number;
    bayesian_lower_bound_95: number | null;
    should_trigger_retrain: boolean;
    trigger_reasons: string[];
  };
  label_store: {
    total_labels: number;
    from_officer_review: number;
    from_spot_check: number;
    train_split_count: number;
    golden_holdout_count: number;
    latest_label_at: string | null;
    golden_safeguard: string;
  };
  registry: ModelVersionItem[];
  recent_runs: AutoMlRunItem[];
  shadow_summary: {
    active_version_id: string | null;
    active_version_tag: string | null;
    documents_compared: number;
    mean_agreement_rate: number | null;
    live_flag_rate: number | null;
    shadow_flag_rate: number | null;
    ready_to_promote: boolean;
  };
}

export async function fetchOpsOverview(token: string): Promise<OpsOverview> {
  const resp = await fetch("/api/v1/ops/overview", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as OpsOverview;
}

export async function fetchReviewQueue(
  token: string,
  mode: "flagged" | "spot_check",
  limit = 30
): Promise<ReviewQueueResponse> {
  const qs = new URLSearchParams({ mode, limit: String(limit) });
  const resp = await fetch(`/api/v1/review/queue?${qs.toString()}`, { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as ReviewQueueResponse;
}

export async function fetchMlOverview(token: string): Promise<MlOverview> {
  const resp = await fetch("/api/v1/ml/overview", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as MlOverview;
}

export async function triggerAutoMlTrain(
  token: string,
  payload: { trigger_reason: "manual" | "drift_alert"; target_engine?: string | null }
): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/ml/train", {
    method: "POST",
    headers: { ...authHeaders(token), "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as Record<string, unknown>;
}

export async function evaluateModelVersion(token: string, versionId: string): Promise<Record<string, unknown>> {
  const resp = await fetch(`/api/v1/ml/versions/${encodeURIComponent(versionId)}/evaluate`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as Record<string, unknown>;
}

export async function startShadowRun(token: string, versionId: string): Promise<Record<string, unknown>> {
  const resp = await fetch(`/api/v1/ml/versions/${encodeURIComponent(versionId)}/shadow`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as Record<string, unknown>;
}

export async function deployModelVersion(token: string, versionId: string): Promise<Record<string, unknown>> {
  const resp = await fetch(`/api/v1/ml/versions/${encodeURIComponent(versionId)}/deploy`, {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as Record<string, unknown>;
}

export async function rollbackModelVersion(token: string): Promise<Record<string, unknown>> {
  const resp = await fetch("/api/v1/ml/rollback", {
    method: "POST",
    headers: authHeaders(token),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as Record<string, unknown>;
}
