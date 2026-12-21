import { authHeaders, parseError } from "../api/client";
import type { Stage, Trace } from "./model";

export const kinds: Record<string,string> = {
  dokumen_umum: "General document", ktp: "KTP", kk: "Family card",
  npwp: "NPWP", sertifikat: "Certificate", unrecognized: "Unrecognized",
};
export const modes: Record<string,string> = {assisted:"Assisted", shadow:"Shadow", active:"Active", off:"Off"};
export const messages: Record<string,string> = {
  manual:"Policy requires human verification.", baseline_review:"Check the extracted values and evidence.",
  empty_page:"A page has no readable text. Upload a clearer copy.",
  hybrid_check:"Native text and scanned content share a page. Check both.",
  ocr_unavailable:"OCR model unavailable. Install it and process a new version.",
  unread_image:"An image region could not be read. Check the source and upload again.",
  word_count:"Word count is below the minimum.", mixed_documents:"This file contains multiple document types.",
  required_labels:"A required label is missing. Complete the source document.",
  score:"A field score is missing or below the threshold.", unverified:"Some values still need confirmation.",
  invalid_row:"Check family member rows.", required_field:"A required field is unverified.",
  source_rejected:"Source rejected. Upload a new version.", unrecognized:"Document type not recognized.",
  classification_changed:"The type changed. Upload a new version to apply the correct rules.",
  version_changed:"Wait for the latest version.",
};
export type Rule = {queue:string;team:string|null;manual:boolean;min_words:number;min_score:number;required_labels:string[]};
export type Mapping = {
  additional?:string[];
  version:string;view:string;columns:string[];required:string[];key:string[];
  members?:{view:string;columns:string[];key:string};
};
export type QwenStatus = {
  model:string;enabled:boolean;weights:boolean;projector:boolean;
  status:"ready"|"missing_files"|"disabled"|"unverified"|"worker_unavailable"|"wrong_model"|"vision_unavailable"|"unavailable";
};
export type Settings = {
  enabled:boolean;mode:string;kind:string;revision:number;policy:Rule;engine:string;
  mapping?:Mapping|null;review_locked?:boolean;qwen_enabled?:boolean;qwen?:QwenStatus;
};
export type StructuredTrace = {
  version:string;model:string|null;added:number;qwen_added?:number;discarded:number;conflicts?:number;
  pages:{page:number;input?:"text"|"vision";state:string;ms?:number;labels?:number;narrative?:number;limited?:boolean;unreadable_totals?:number}[];
};
export type PageCoverage = {lines:number;covered:number;ratio:number;before:number;rules:number;model:number;
  rejected:number;uncovered:number[][];model_error?:boolean};
export type Run = {
  structured?:StructuredTrace;
  coverage?:Record<string, PageCoverage>;
  version_id:string;resolution:"automatic"|"reviewed"|"pending";kind:string;team:string|null;
  queue:string;rule_revision:number;mode:string;attempts:number;reasons:string[];blockers:string[];
  words:number;fields:number;members:number;tables:number;pairs:number;policy:Rule;
  pages:{number:number;lane:"text"|"ocr"|"hybrid";engine?:string|null;ocr_unavailable?:boolean;unread_image?:boolean;layout:boolean;words:number;tables:number}[];
};
export type Result = {status:string;run:Run|null;progress?:{pages:number;completed:number;digital:number;ocr:number}};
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
  if(run.pages.some(p=>p.lane!=="ocr"))add("text");
  if(run.pages.some(p=>p.lane!=="text"&&!p.ocr_unavailable))add("ocr");
  if(run.pages.some(p=>p.layout))add("layout");
  add("validate");
  if(run.mode!=="off")add("adaptive");
  add("enrich");
  if(run.resolution!=="automatic")add("review");
  if(run.resolution!=="pending")add("ready");
  return {status:run.resolution==="pending"?"held":"ready",steps};
}

export function inProgress(data:Result):Trace|null {
  const steps:Trace["steps"]=[{id:"input",note:""}];
  if(data.status==="processing"){
    steps.push({id:"extract",note:""});
    if(data.progress?.digital)steps.push({id:"text",note:""});
    if(data.progress?.ocr)steps.push({id:"ocr",note:""});
  }
  if(data.status==="queued"||data.status==="processing")return {status:"processing",steps};
  return ["failed","cancelled"].includes(data.status) ? {status:"blocked",steps} : null;
}
