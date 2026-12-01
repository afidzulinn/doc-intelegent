import { authHeaders, parseError } from "./client";

export type FlowState = "done" | "skipped" | "attention" | "waiting" | "idle";

export interface FlowStep {
  id: string;
  title: string;
  state: FlowState;
  detail: string;
  duration_ms: number | null;
}

export interface DocumentFlow {
  document_id: string;
  filename: string;
  status: string;
  ready_for_export: boolean;
  /** Upload to ready, waiting time included. */
  total_ms: number | null;
  steps: FlowStep[];
}

/** The steps one document went through, as the server recorded them. */
export async function fetchDocumentFlow(token: string, documentId: string): Promise<DocumentFlow> {
  const resp = await fetch(`/api/v1/documents/${encodeURIComponent(documentId)}/flow`, { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as DocumentFlow;
}
