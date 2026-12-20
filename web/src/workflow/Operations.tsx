import { apiMessage } from "../i18n/apiMessages";
import { UPLOAD_ACCEPT, UPLOAD_FORMATS } from "../upload";
import { t, locale, translatedLabel, unit } from "../i18n";
import { useEffect, useRef, useState } from "react";
import { ArrowRight, Upload, X } from "lucide-react";
import { downloadDocumentExport, fetchDocuments, uploadDocumentFile, type DocumentSummary, type UserProfile } from "../api/client";
import { engineLabel } from "../components/ReadingResultPanels";
import { FlowReadResult } from "../components/FlowReadResult";
import { statusLabel } from "../labels";
import type { Trace } from "./model";
import { Rules } from "./Rules";
import { StructuredReport, downloadStructured } from "./Structured";
import { inProgress, kinds, messages, modes, request, visited, type Delivery, type Result, type Run } from "./workflowApi";

export interface Workspace {
  token:string;user:UserProfile;documentId:string;select:(id:string)=>void;inspect:()=>void;
}

function Decision({run,approve,inspect,busy,canReview,token,documentId}:{
  token:string;documentId:string;
  run:Run;approve:()=>void;inspect:()=>void;busy:boolean;canReview:boolean;
}) {
  const pending=run.resolution==="pending";
  const engines = [...new Set(run.pages.map(p=>p.engine).filter(Boolean))];
  const [verified,setVerified]=useState(false);
  const [showResult,setShowResult]=useState(false);
  const reasons=Array.from(new Set([...run.reasons,...run.blockers]));
  return <div className="wf-decision">
    <div role="status" className="wf-verdict" data-status={pending?"held":"ready"}>
      <span>{translatedLabel(kinds[run.kind])??run.kind} · {run.pages.length} {unit(run.pages.length, "pages")}</span>
      <strong>{pending?t("Awaiting review"):run.resolution==="reviewed"?t("Approved by reviewer"):t("Auto-approved")}</strong>
    </div>
    <div className="wf-stats">
      <span><b>{run.words.toLocaleString(locale())}</b> {unit(run.words, "words")}</span><span><b>{run.pairs}</b> {unit(run.pairs, "pairs")}</span><span><b>{run.tables}</b> {unit(run.tables, "tables")}</span>
    </div>
    <details open><summary>{t("Processing by page")}</summary>
      {run.pages.map(p=><div className="wf-page" key={p.number}><span>{t("P.")} {p.number}</span>
        <b>{p.ocr_unavailable?t("OCR unavailable"):p.unread_image?t("Unreadable image"):p.lane==="hybrid"?t("Text + OCR"):p.lane==="ocr"?"OCR":t("Text")}{p.layout?(" " + t("+ layout")):""}</b><span>{p.words.toLocaleString(locale())} {unit(p.words, "words")}</span></div>)}
    </details>
    {engines.length>0 && <p>{t("OCR engine ·")} {engines.map(engine => engineLabel(engine)).join(", ")}</p>}
    <p>{t("Adaptive OCR ·")} {t(modes[run.mode])}<br/>{run.attempts} {unit(run.attempts, "additional attempts")}</p>
    {run.structured&&<StructuredReport trace={run.structured}/>}
    <details onToggle={e=>setShowResult(e.currentTarget.open)}>
      <summary>{t("Extraction results")} · {run.fields}</summary>
      {pending&&<p>{t("Review these values before approval.")}</p>}
      {showResult&&<FlowReadResult token={token} documentId={documentId} versionId={run.version_id}
        refreshKey={run.resolution}/>}
    </details>
    {run.kind==="dokumen_umum" && !run.fields && run.words>0 &&
      <p className="wf-reason">{t("Text was read. Check the full text and mark missing fields in Documents.")}</p>}
    <p>{run.team??t("No team assigned")} {t("· Queue")} <b>{run.queue}</b><br/>{t("Rules")} {run.rule_revision||t("default")} · {pending?t("Not yet forwarded"):t("Available in Output")}</p>
    {pending&&reasons.map(code=><p className="wf-reason" key={code}>{translatedLabel(messages[code])??code}</p>)}
    <button className="wf-action" onClick={inspect}>{t("View trace and evidence")} <ArrowRight/></button>
    {pending&&canReview&&!run.blockers.length&&<>
      <label className="wf-check"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>{t("I have checked the source evidence")}</label>
      <button className="wf-run" disabled={busy||!verified} onClick={approve}>{t("Approve and forward")}</button>
    </>}
  </div>;
}

export function Operations({workspace,onTrace,close,hidden}:{hidden:boolean;workspace:Workspace;onTrace:(t:Trace|null)=>void;close:()=>void}) {
  const {token,user,documentId,select,inspect}=workspace;
  const [tab,setTab]=useState(0);
  const [docs,setDocs]=useState<DocumentSummary[]>([]);
  const [data,setData]=useState<Result|null>(null);
  const [items,setItems]=useState<Delivery[]>([]);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [version,setVersion]=useState(0);
  const picker=useRef<HTMLInputElement>(null);
  const canReview=user.permissions.includes("doc:review");
  const endpoint="documents/"+encodeURIComponent(documentId)+"/workflow";
  useEffect(()=>{
    let active=true;
    fetchDocuments(token).then(list=>{if(active)setDocs(list);})
      .catch(()=>{if(active)setError("Could not load the document list.");});
    return ()=>{active=false;};
  },[token,version,tab]);
  useEffect(()=>{
    const controller=new AbortController();
    let timer:number|undefined;
    onTrace(null);setData(null);setError("");
    if(tab===2) {
      request<{items:Delivery[]}>(token,"workflow/outbox?limit=100",{signal:controller.signal})
        .then(r=>{if(!controller.signal.aborted)setItems(r.items);})
        .catch(()=>{if(!controller.signal.aborted)setError("Could not open the queue.");});
    }
    async function refresh() {
      try {
        const r=await request<Result>(token,endpoint+"?progress=true",{signal:controller.signal});
        if(controller.signal.aborted)return;
        setData(r);
        onTrace(r.run ? visited(r.run) : inProgress(r));
        if(["processing","queued"].includes(r.status)) timer=window.setTimeout(refresh,1300);
      } catch {if(!controller.signal.aborted)setError("Version trace unavailable. Select the document again.");}
    }
    if(tab===0 && documentId)void refresh();
    return ()=>{controller.abort();window.clearTimeout(timer);};
  },[endpoint,token,version,tab,documentId,onTrace]);

  async function execute(fn:()=>Promise<void>) {
    setBusy(true);setError("");
    try {await fn();setVersion(v=>v+1);}
    catch(e){setError(e instanceof Error?e.message:"Unable to perform this action.");}
    finally{setBusy(false);}
  }
  const run=data?.run;
  const file=docs.find(d=>d.document_id===documentId);
  return <aside hidden={hidden} className="wf-side wf-live" aria-label={t("Process documents")}>
    <div className="wf-sidehead"><strong>{t("Local processing")}</strong><button onClick={close} aria-label={t("Close panel")}><X/></button></div>
    <div className="wf-tabs">{[t("Documents"),t("Rules"),t("Output")].map((name,i)=>
      <button key={name} aria-pressed={tab===i} disabled={busy} onClick={()=>setTab(i)}>{name}</button>)}</div>
    <div className="wf-scroll">
      {tab===0&&<>
        {user.permissions.includes("doc:upload")&&<>
          <input type="file" ref={picker} hidden accept={UPLOAD_ACCEPT} onChange={e=>{
            const input=e.currentTarget, picked=input.files?.[0]; input.value="";
            if(picked)void execute(async()=>{const result=await uploadDocumentFile(token,picked,false);select(result.document_id);});
          }}/>
          <button className="wf-run" disabled={busy} onClick={()=>picker.current?.click()}>
            <Upload/>{busy?t("Processing..."):t("Upload and process")}</button>
          <details className="wf-hint">
            <summary>{t("Supported formats")}</summary>
            <p>{UPLOAD_FORMATS}</p>
            <p>{t("Use PDF or TIFF for multi-page scans. PNG and WebP must be still images.")}</p>
            <p>{t("DOCX and XLSX are converted to a local PDF using text and tables. For images or exact layout, upload a PDF.")}</p>
          </details>
        </>}
        <label className="wf-field">{t("Documents")}
          <select value={documentId} disabled={busy} onChange={e=>select(e.target.value)}>
            <option value="">{t("Select a document")}</option>
            {docs.map(d=><option key={d.document_id} value={d.document_id}>{d.filename}</option>)}
          </select>
        </label>
        {!documentId&&<>
          <div className="wf-eyebrow">{t("How it works")}</div>
          <p>{t("The orchestrator chooses a path for each page and checks rules before forwarding results.")}</p>
          <p>{t("Set required labels, review requirements and the recipient team in Rules.")}</p>
          <p className="wf-hint">{t("The browser saves the simulation layout and connections. File processing follows server rules.")}</p>
        </>}
        {documentId&&data&&!run&&<div role="status">
          <p>{statusLabel(data.status)} · {data.progress
            ? t("{0} of {1} pages processed", data.progress.completed,data.progress.pages)
            : t("No workflow trace for this version yet.")}</p>
          {data.progress && data.progress.pages>0 &&
            <progress value={data.progress.completed} max={data.progress.pages} aria-label={t("Processing by page")}/>}
          {data.status==="queued"&&<p>{t("Waiting for the local worker.")}</p>}
          <button className="wf-action" onClick={inspect}>{t("Document trace")} <ArrowRight/></button>
        </div>}
        {run&&<Decision key={run.version_id} run={run} token={token} documentId={documentId}
          busy={busy} canReview={canReview} inspect={inspect} approve={()=>void execute(async()=>{
          await request(token,endpoint+"/"+encodeURIComponent(run.version_id)+"/approve",{method:"POST"});
        })}/>}
        {file&&run&&run.resolution!=="pending"&&<div className="wf-field-row">
          {(["json","csv","xlsx"] as const).map(fmt=><button key={fmt} className="wf-action" disabled={busy}
            onClick={()=>void execute(()=>downloadDocumentExport(token,documentId,file.filename,fmt,run.version_id))}>{t("Download")} {fmt.toUpperCase()}</button>)}
        </div>}
      </>}
      {tab===0&&run?.resolution==="reviewed"&&["doc:read","pii:read_sensitive","pii:read_unmasked","confidential:read"].every(p=>user.permissions.includes(p))&&
        <button className="wf-action" disabled={busy} onClick={()=>void execute(()=>downloadStructured(token,documentId,run.version_id))}>
          {t("Download mapped columns (JSON)")}
        </button>}
      {tab===1&&<Rules token={token} canEdit={canReview}/>}
      {tab===2&&<>
        <p>{t("The latest 100 ready versions. Authorized systems can retrieve references through the local API.")}</p>
        {items.length===0&&!error&&<p className="wf-hint">{t("No output ready yet.")}</p>}
        {items.map(item=><button className="wf-add" key={item.version_id} onClick={()=>{select(item.document_id);setTab(0);}}>
          <span><strong>{docs.find(d=>d.document_id===item.document_id)?.filename??translatedLabel(kinds[item.doc_type])}</strong>
            <small>{item.queue} · {new Date(item.dispatched_at).toLocaleString(locale())}</small></span><ArrowRight/>
        </button>)}
      </>}
      {error&&<p className="wf-warning" role="alert">{apiMessage(t(error))}</p>}
    </div>
  </aside>;
}
