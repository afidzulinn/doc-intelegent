import { useEffect, useState, type FormEvent } from "react";
import { kinds, modes, request, type Rule, type Settings } from "./workflowApi";

export function Rules({token,canEdit}:{token:string;canEdit:boolean}) {
  const [kind,setKind]=useState("dokumen_umum");
  const [config,setConfig]=useState<Settings|null>(null);
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    setConfig(null);setMessage("");
    request<Settings>(token,"workflow/rules/"+kind,{signal:controller.signal})
      .then(c=>{if(!controller.signal.aborted)setConfig(c);})
      .catch(()=>{if(!controller.signal.aborted)setMessage("Aturan tidak dapat dimuat.");});
    return ()=>controller.abort();
  },[kind,token]);

  async function save(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if(!config)return;
    const form=new FormData(e.currentTarget);
    const field=(name:string)=>String(form.get(name)??"").trim();
    const rule:Rule={team:field("team")||null,queue:field("queue"),manual:form.has("manual"),
      min_words:Number(field("words")),min_score:Number(field("score"))/100,
      required_labels:field("labels").split(",").map(x=>x.trim()).filter(Boolean)};
    setBusy(true);setMessage("");
    try {
      const update=await request<Pick<Settings,"revision"|"policy">>(token,"workflow/rules/"+kind,
        {method:"PUT",body:JSON.stringify(rule)});
      setConfig({...config,...update});
      setMessage("Tersimpan untuk pemrosesan berikutnya.");
    } catch {setMessage("Periksa format label, nama tim dan tujuan. Hindari data pribadi.");}
    finally {setBusy(false);}
  }

  const rule=config?.policy;
  return <>
    <label className="wf-field">Jenis dokumen
      <select value={kind} onChange={e=>setKind(e.target.value)} disabled={busy}>
        {Object.entries(kinds).map(([key,name])=><option key={key} value={key}>{name}</option>)}
      </select>
    </label>
    {config && rule && <form onSubmit={save} key={kind+config.revision}>
      <p className="wf-hint">Aturan {config.revision || "bawaan"} · OCR adaptif {modes[config.mode]}</p>
      <fieldset disabled={!canEdit||busy||!config.enabled}>
        <div className="wf-eyebrow">Validasi</div>
        <label className="wf-field">Label wajib, pisahkan dengan koma
          <input name="labels" defaultValue={rule.required_labels.join(", ")} placeholder="Contoh nomor faktur, total"/>
        </label>
        <div className="wf-field-row">
          <label className="wf-field">Min. kata<input name="words" type="number" min="1" max="10000" required defaultValue={rule.min_words}/></label>
          <label className="wf-field">Skor min. (%)<input name="score" type="number" min="0" max="100" step="0.1" required defaultValue={Number((rule.min_score*100).toFixed(1))}/></label>
        </div>
        <p className="wf-hint">Skor berlaku pada isian terstruktur. Nilai 0 menonaktifkan batas tambahan.</p>
        <label className="wf-check"><input name="manual" type="checkbox" defaultChecked={rule.manual}/>Selalu minta tinjauan petugas</label>
        <div className="wf-eyebrow">Pengayaan dan aksi</div>
        <label className="wf-field">Tim penerima
          <input name="team" defaultValue={rule.team??""} maxLength={48} placeholder="Nama unit internal"/>
        </label>
        <label className="wf-field">Antrean lokal
          <input name="queue" defaultValue={rule.queue} required maxLength={32} pattern="[a-z][a-z0-9_\-]*"/>
        </label>
        <p className="wf-hint">Gunakan kode tujuan huruf kecil. Jangan masukkan nilai dari dokumen.</p>
        <button className="wf-action" type="submit">Simpan aturan</button>
      </fieldset>
    </form>}
    {message&&<p role="status">{message}</p>}
  </>;
}
