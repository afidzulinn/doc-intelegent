import { authHeaders, parseError } from "./client";

export type FlowState = "done" | "skipped" | "attention" | "waiting" | "idle";
export type FlowPhase = "pembacaan" | "pemahaman";
export type FlowCompute = "cpu" | "gpu";

export interface FlowStep {
  id: string;
  step_number: number;
  phase: FlowPhase;
  compute: FlowCompute;
  title: string;
  subtitle: string;
  state: FlowState;
  detail: string;
  duration_ms: number | null;
}

export interface FlowShadowComparison {
  shadow_version_tag: string;
  agreement_rate: number;
  live_flagged_count: number;
  shadow_flagged_count: number;
  live_status: string;
  shadow_status: string;
}

export interface FlowLoopTrace {
  registry_status: "live" | "unregistered";
  live_model_version: string | null;
  live_review_threshold: number | null;
  ocr_summary: string;
  ocr_device: string;
  auto_accepted_values: number;
  flagged_values_open: number;
  officer_reviews_count: number;
  spot_checks_count: number;
  labels_recorded: number;
  label_split: "train" | "golden_holdout";
  shadow_comparison: FlowShadowComparison | null;
}

export interface DocumentFlow {
  document_id: string;
  version_id?: string;
  filename: string;
  doc_type: string;
  status: string;
  ready_for_export: boolean;
  /** Upload to ready, waiting time included. */
  total_ms: number | null;
  steps: FlowStep[];
  loop_trace?: FlowLoopTrace;
}

/** The 10-step path and Read -> Learn -> Release loop trace for one document. */
export async function fetchDocumentFlow(token: string, documentId: string): Promise<DocumentFlow> {
  const resp = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}/flow`, { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as DocumentFlow;
}
