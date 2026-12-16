import { useEffect, useRef, useState } from "react";
import { ArrowRight, Upload, X } from "lucide-react";
import { downloadDocumentExport, fetchDocuments, uploadDocumentFile, type DocumentSummary, type UserProfile } from "../api/client";
import { statusLabel } from "../labels";
import type { Trace } from "./model";
import { Rules } from "./Rules";
import { kinds, messages, modes, request, visited, type Delivery, type Result, type Run } from "./workflowApi";

export interface Workspace {
  token:string;user:UserProfile;documentId:string;select:(id:string)=>void;inspect:()=>void;
}

function Decision({run,approve,inspect,busy,canReview}:{
  run:Run;approve:()=>void;inspect:()=>void;busy:boolean;canReview:boolean;
}) {
  const pending=run.resolution==="pending";
  const [verified,setVerified]=useState(false);
  const reasons=Array.from(new Set([...run.reasons,...run.blockers]));
  return <div className="wf-decision">
    <div role="status" className="wf-verdict" data-status={pending?"held":"ready"}>
      <span>{kinds[run.kind]??run.kind} · {run.pages.length} halaman</span>
      <strong>{pending?"Menunggu tinjauan":run.resolution==="reviewed"?"Disetujui petugas":"Lolos otomatis"}</strong>
    </div>
    <div className="wf-stats">
      <span><b>{run.words}</b> kata</span><span><b>{run.pairs}</b> pasangan</span><span><b>{run.tables}</b> tabel</span>
    </div>
    <details open><summary>Jalur per halaman</summary>
      {run.pages.map(p=><div className="wf-page" key={p.number}><span>Hal. {p.number}</span>
        <b>{p.lane==="ocr"?"OCR":"Teks"}{p.layout?" + tata letak":""}</b><span>{p.words} kata</span></div>)}
    </details>
    <p>OCR adaptif · {modes[run.mode]}<br/>{run.attempts} percobaan tambahan</p>
    <p>{run.team??"Tim belum diatur"} · Antrean <b>{run.queue}</b><br/>Aturan {run.rule_revision||"bawaan"} · {pending?"Belum diteruskan":"Tersedia di keluaran"}</p>
    {pending&&reasons.map(code=><p className="wf-reason" key={code}>{messages[code]??code}</p>)}
    <button className="wf-action" onClick={inspect}>Periksa jejak dan bukti <ArrowRight/></button>
    {pending&&canReview&&!run.blockers.length&&<>
      <label className="wf-check"><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)}/>Saya sudah memeriksa bukti sumber</label>
      <button className="wf-run" disabled={busy||!verified} onClick={approve}>Setujui dan teruskan</button>
    </>}
  </div>;
}

export function Operations({workspace,onTrace,close}:{workspace:Workspace;onTrace:(t:Trace|null)=>void;close:()=>void}) {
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
      .catch(()=>{if(active)setError("Gagal memuat daftar dokumen.");});
    return ()=>{active=false;};
  },[token,version,tab]);
  useEffect(()=>{
    const controller=new AbortController();
    let timer:number|undefined;
    onTrace(null);setData(null);setError("");
    if(tab===2) {
      request<{items:Delivery[]}>(token,"workflow/outbox?limit=100",{signal:controller.signal})
        .then(r=>{if(!controller.signal.aborted)setItems(r.items);})
        .catch(()=>{if(!controller.signal.aborted)setError("Gagal membuka antrean.");});
    }
    async function refresh() {
      try {
        const r=await request<Result>(token,endpoint,{signal:controller.signal});
        if(controller.signal.aborted)return;
        setData(r);
        if(r.run)onTrace(visited(r.run));
        if(["processing","queued"].includes(r.status)) timer=window.setTimeout(refresh,1300);
      } catch {if(!controller.signal.aborted)setError("Jejak versi tidak tersedia. Pilih ulang dokumen.");}
    }
    if(tab===0 && documentId)void refresh();
    return ()=>{controller.abort();window.clearTimeout(timer);};
  },[endpoint,token,version,tab,documentId,onTrace]);

  async function execute(fn:()=>Promise<void>) {
    setBusy(true);setError("");
    try {await fn();setVersion(v=>v+1);}
    catch(e){setError(e instanceof Error?e.message:"Tindakan tidak dapat dijalankan.");}
    finally{setBusy(false);}
  }
  const run=data?.run;
  const file=docs.find(d=>d.document_id===documentId);
  return <aside className="wf-side wf-live" aria-label="Proses dokumen">
    <div className="wf-sidehead"><strong>Operasi lokal</strong><button onClick={close} aria-label="Tutup panel"><X/></button></div>
    <div className="wf-tabs">{["Dokumen","Aturan","Keluaran"].map((name,i)=>
      <button key={name} aria-pressed={tab===i} disabled={busy} onClick={()=>setTab(i)}>{name}</button>)}</div>
    <div className="wf-scroll">
      {tab===0&&<>
        {user.permissions.includes("doc:upload")&&<>
          <input type="file" ref={picker} hidden accept=".pdf,.jpg,.jpeg,.png" onChange={e=>{
            const input=e.currentTarget, picked=input.files?.[0]; input.value="";
            if(picked)void execute(async()=>{const result=await uploadDocumentFile(token,picked,false);select(result.document_id);});
          }}/>
          <button className="wf-run" disabled={busy} onClick={()=>picker.current?.click()}>
            <Upload/>{busy?"Memproses...":"Unggah dan proses"}</button>
        </>}
        <label className="wf-field">Dokumen
          <select value={documentId} disabled={busy} onChange={e=>select(e.target.value)}>
            <option value="">Pilih dokumen</option>
            {docs.map(d=><option key={d.document_id} value={d.document_id}>{d.filename}</option>)}
          </select>
        </label>
        {!documentId&&<>
          <div className="wf-eyebrow">Cara kerja</div>
          <p>Unggah PDF, JPG atau PNG. Orkestrator memilih jalur tiap halaman dan memeriksa aturan sebelum meneruskan hasil.</p>
          <p>Atur label wajib, pemeriksaan petugas dan tim penerima di tab Aturan.</p>
          <p className="wf-hint">Posisi kartu dan sambungan pada simulasi tersimpan di peramban. Pemrosesan berkas mengikuti aturan server.</p>
        </>}
        {documentId&&data&&!run&&<p role="status">{statusLabel(data.status)}. {["queued","processing"].includes(data.status)
          ?"Menunggu hasil worker lokal.":"Belum ada jejak alur baru untuk versi ini."}</p>}
        {run&&<Decision key={run.version_id} run={run} busy={busy} canReview={canReview} inspect={inspect} approve={()=>void execute(async()=>{
          await request(token,endpoint+"/"+encodeURIComponent(run.version_id)+"/approve",{method:"POST"});
        })}/>}
        {file&&run&&run.resolution!=="pending"&&<div className="wf-field-row">
          {(["json","csv"] as const).map(fmt=><button key={fmt} className="wf-action" disabled={busy}
            onClick={()=>void execute(()=>downloadDocumentExport(token,documentId,file.filename,fmt,run.version_id))}>Unduh {fmt.toUpperCase()}</button>)}
        </div>}
      </>}
      {tab===1&&<Rules token={token} canEdit={canReview}/>}
      {tab===2&&<>
        <p>100 versi siap terbaru. Sistem internal dapat mengambil referensi melalui API lokal sesuai izin.</p>
        {items.length===0&&!error&&<p className="wf-hint">Belum ada keluaran siap.</p>}
        {items.map(item=><button className="wf-add" key={item.version_id} onClick={()=>{select(item.document_id);setTab(0);}}>
          <span><strong>{docs.find(d=>d.document_id===item.document_id)?.filename??kinds[item.doc_type]}</strong>
            <small>{item.queue} · {new Date(item.dispatched_at).toLocaleString("id-ID")}</small></span><ArrowRight/>
        </button>)}
      </>}
      {error&&<p className="wf-warning" role="alert">{error}</p>}
    </div>
  </aside>;
}
