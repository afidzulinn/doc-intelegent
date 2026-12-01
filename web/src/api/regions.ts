import { authHeaders, parseError } from "./client";

/** [x1, y1, x2, y2] as fractions of the page image, 0 to 1. */
export type RelativeBox = [number, number, number, number];

export interface RegionRead {
  text: string;
  value: string;
  valid: boolean;
  confidence: number;
  source: "teks" | "baca_ulang";
}

export interface Lesson {
  id: string;
  doc_kind: string;
  field_name: string;
  label: string;
  page_num: number;
  source: "digambar" | "koreksi";
  has_anchor: boolean;
  used: number;
  updated_at: string;
}

function jsonHeaders(token: string): Record<string, string> {
  return { ...authHeaders(token), "Content-Type": "application/json" };
}

function documentUrl(documentId: string, rest: string): string {
  return `/api/v1/documents/${encodeURIComponent(documentId)}/${rest}`;
}

/** The page as the reader saw it. The caller must revoke the returned object URL. */
export async function fetchReadingImageUrl(token: string, documentId: string, pageNum: number): Promise<string> {
  const resp = await fetch(documentUrl(documentId, `pages/${pageNum}/reading-image`), { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return URL.createObjectURL(await resp.blob());
}

export async function readRegion(token: string, documentId: string, pageNum: number, bbox: RelativeBox, fieldName: string | null): Promise<RegionRead> {
  const resp = await fetch(documentUrl(documentId, "regions/read"), {
    method: "POST",
    headers: jsonHeaders(token),
    body: JSON.stringify({ page_num: pageNum, bbox, field_name: fieldName }),
  });
  if (!resp.ok) await parseError(resp);
  return (await resp.json()) as RegionRead;
}

export async function teachRegion(
  token: string,
  documentId: string,
  payload: { page_num: number; bbox: RelativeBox; value: string; field_id?: string; label?: string }
): Promise<{ lesson_id: string; doc_kind: string }> {
  const resp = await fetch(documentUrl(documentId, "regions"), { method: "POST", headers: jsonHeaders(token), body: JSON.stringify(payload) });
  if (!resp.ok) await parseError(resp);
  return await resp.json();
}

export async function fetchLessons(token: string): Promise<Lesson[]> {
  const resp = await fetch("/api/v1/lessons", { headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
  return ((await resp.json()).lessons || []) as Lesson[];
}

export async function forgetLesson(token: string, lessonId: string): Promise<void> {
  const resp = await fetch(`/api/v1/lessons/${encodeURIComponent(lessonId)}`, { method: "DELETE", headers: authHeaders(token) });
  if (!resp.ok) await parseError(resp);
}
