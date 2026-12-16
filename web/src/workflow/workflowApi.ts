import { authHeaders, parseError } from "../api/client";
import type { Stage, Trace } from "./model";

export const kinds: Record<string,string> = {
  dokumen_umum: "Dokumen umum", ktp: "KTP", kk: "Kartu keluarga",
  npwp: "NPWP", sertifikat: "Sertifikat", unrecognized: "Belum dikenali",
};
export const modes: Record<string,string> = {assisted:"Pendamping", shadow:"Pembanding", active:"Aktif", off:"Nonaktif"};
export const messages: Record<string,string> = {
  manual:"Kebijakan meminta verifikasi petugas.", baseline_review:"Periksa hasil ekstraksi dan bukti.",
  empty_page:"Ada halaman tanpa tulisan yang terbaca. Unggah salinan yang lebih jelas.",
  word_count:"Jumlah kata di bawah batas.", mixed_documents:"Ada beberapa jenis dokumen dalam satu berkas.",
  required_labels:"Label wajib belum ditemukan. Lengkapi dokumen sumber.",
  score:"Skor isian di bawah ambang atau tidak tersedia.", unverified:"Masih ada nilai yang harus dikonfirmasi.",
  invalid_row:"Periksa baris anggota keluarga.", required_field:"Isian wajib belum terverifikasi.",
  source_rejected:"Sumber ditolak. Unggah versi baru.", unrecognized:"Jenis dokumen belum dikenali.",
  classification_changed:"Jenis berubah. Unggah versi baru agar aturan sesuai.",
  version_changed:"Tunggu versi terbaru.",
};
export type Rule = {queue:string;team:string|null;manual:boolean;min_words:number;min_score:number;required_labels:string[]};
export type Settings = {enabled:boolean;mode:string;kind:string;revision:number;policy:Rule;engine:string};
export type Run = {
  version_id:string;resolution:"automatic"|"reviewed"|"pending";kind:string;team:string|null;
  queue:string;rule_revision:number;mode:string;attempts:number;reasons:string[];blockers:string[];
  words:number;fields:number;members:number;tables:number;pairs:number;policy:Rule;
  pages:{number:number;lane:"text"|"ocr";layout:boolean;words:number;tables:number}[];
};
export type Result = {status:string;run:Run|null};
export type Delivery = {document_id:string; version_id:string; doc_type:string; queue:string;dispatched_at:string};

export async function request<T>(token:string, path:string, init:RequestInit={}):Promise<T> {
  const result = await fetch("/api/v1/"+path,{...init,
    headers:{...authHeaders(token),...(init.body ? {"Content-Type":"application/json"} : {})},cache:"no-store"});
  if(!result.ok) await parseError(result);
  return result.json();
}

export function visited(run:Run):Trace {
  const steps:Trace["steps"]=[];
  const add=(id:Stage)=>steps.push({id,note:""});
  add("input");add("extract");
  if(run.pages.some(p=>p.lane==="text"))add("text");
  if(run.pages.some(p=>p.lane==="ocr"))add("ocr");
  if(run.pages.some(p=>p.layout))add("layout");
  add("validate");
  if(run.mode!=="off")add("adaptive");
  add("enrich");
  if(run.resolution!=="automatic")add("review");
  if(run.resolution!=="pending")add("ready");
  return {status:run.resolution==="pending"?"held":"ready",steps};
}
