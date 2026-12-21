import { t } from "../i18n";
import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { ColumnMap, ModelStatus } from "./Structured";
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
      .catch(()=>{if(!controller.signal.aborted)setMessage("Could not load rules.");});
    return ()=>controller.abort();
  },[kind,token]);

  async function save(e:FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if(!config)return;
    const form=new FormData(e.currentTarget);
    const field=(name:string)=>String(form.get(name)??"").trim();
    const rule:Rule={team:field("team")||null,queue:field("queue"),manual:config.review_locked||form.has("manual"),
      min_words:Number(field("words")),min_score:Number(field("score"))/100,
      required_labels:field("labels").split(",").map(x=>x.trim()).filter(Boolean)};
    setBusy(true);setMessage("");
    try {
      const update=await request<Pick<Settings,"revision"|"policy">>(token,"workflow/rules/"+kind+"?expected_revision="+config.revision,
        {method:"PUT",body:JSON.stringify(rule)});
      setConfig({...config,...update});
      setMessage("Saved for future runs.");
    } catch (e) {
      setMessage(e instanceof ApiError && e.status===409 ? "Rules have changed. Reopen Rules to load the latest version." :
        "Check the labels, team name and destination. Avoid personal data.");
    }
    finally {setBusy(false);}
  }

  const rule=config?.policy;
  return <>
    <label className="wf-field">{t("Document type")}
      <select value={kind} onChange={e=>setKind(e.target.value)} disabled={busy}>
        {Object.entries(kinds).map(([key,name])=><option key={key} value={key}>{t(name)}</option>)}
      </select>
    </label>
    {config && rule && <form onSubmit={save} key={kind+config.revision}>
      <p className="wf-hint">{t("Rules")} {config.revision || t("default")} {t("· Adaptive OCR")} {t(modes[config.mode])}</p>
      {config.qwen ? <ModelStatus info={config.qwen}/> :
        <p className="wf-hint">{config.qwen_enabled ? t("Model status unverified") : t("Local rules only")}</p>}
      {config.mapping ? <ColumnMap schema={config.mapping}/> :
        <p className="wf-hint">{t("Classify this document before assigning columns.")}</p>}
      <fieldset disabled={!canEdit||busy||!config.enabled}>
        <div className="wf-eyebrow">{t("Validation")}</div>
        <label className="wf-field">{t("Required labels, separated by commas")}
          <input name="labels" defaultValue={rule.required_labels.join(", ")} placeholder={t("For example, invoice number, total")}/>
        </label>
        <div className="wf-field-row">
          <label className="wf-field">{t("Min. words")}<input name="words" type="number" min="1" max="10000" required defaultValue={rule.min_words}/></label>
          <label className="wf-field">{t("Min. score (%)")}<input name="score" type="number" min="0" max="100" step="0.1" required defaultValue={Number((rule.min_score*100).toFixed(1))}/></label>
        </div>
        <p className="wf-hint">{t("Applies to structured fields. Set to 0 to disable this additional threshold.")}</p>
        <label className="wf-check"><input name="manual" type="checkbox" disabled={config.review_locked} defaultChecked={rule.manual}/>{t("Always require human review")}</label>
        {config.review_locked&&<p className="wf-hint">{t("Approval is required for every new version.")}</p>}
        <div className="wf-eyebrow">{t("Enrichment and actions")}</div>
        <label className="wf-field">{t("Recipient team")}
          <input name="team" defaultValue={rule.team??""} maxLength={48} placeholder={t("Internal team name")}/>
        </label>
        <label className="wf-field">{t("Local queue")}
          <input name="queue" defaultValue={rule.queue} required maxLength={32} pattern="[a-z][a-z0-9_\-]*"/>
        </label>
        <p className="wf-hint">{t("Use a lowercase destination code. Do not enter document values.")}</p>
        <button className="wf-action" type="submit">{t("Save rules")}</button>
      </fieldset>
    </form>}
    {message&&<p role="status">{t(message)}</p>}
  </>;
}
