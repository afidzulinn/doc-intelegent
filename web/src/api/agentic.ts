import { authHeaders, parseError } from "./client";

export interface AgentRun {
  run_id: string;
  version_id: string;
  language: string;
  mode: "shadow" | "assisted" | "active";
  document_type: string;
  document_status: string;
  policy_version: string;
  has_candidates: boolean;
  disposition: string | null;
  pages: { page: number; engine: string; language: string; baseline_region_reads: number }[];
  decision: {
    status: string; reason: string; recovered: number; unresolved: number;
    duration_ms: number | null; failures: string[];
  };
  excluded?: string[];
  history: { iteration: number; plan: { page: number; action: string; field?: string;
    reasons?: string[]; area_ratio?: number | null }; outcome: string; duration_ms: number }[];
}

export interface Candidate {
  field_name: string; label: string; raw: string; normalized: string | null;
  page: number; currency: string | null; source: string; status: string; bbox: number[] | null;
}

export interface Performance {
  groups: {
    mode: string; language: string; policy: string; documents: number;
    attempted: number; recovered: number; review: number; p95_ms: number | null;
  }[];
  engines: {engine: string; pages: number}[];
  actions: {mode: string; action: string; attempts: number; recovered: number; mean_area_ratio?:number|null}[];
  feedback?: {policy:string;status:string;contexts:{
    kind:string;field:string;engine:string;low_contrast:boolean;candidate_for_test:string|null;
    actions:{action:string;observations:number;matches:number;lower_bound:number}[];
  }[]};
}

export interface Calibration {
  reviewed: number; audited: number; changed: number; audited_error_rate: number | null;
}

export async function agentRequest<T>(token: string, path: string, signal: AbortSignal, action?: string): Promise<T> {
  const response = await fetch("/api/v1/" + path, {
    method: action ? "POST" : "GET",
    headers: { ...authHeaders(token), ...(action ? { "Content-Type": "application/json" } : {}) },
    body: action ? JSON.stringify({ action }) : undefined,
    signal, cache: "no-store",
  });
  if (!response.ok) return parseError(response);
  return response.json();
}
