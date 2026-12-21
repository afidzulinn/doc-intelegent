import { t } from "../i18n";
import { request, type Mapping, type QwenStatus, type StructuredTrace } from "./workflowApi";

function Columns({ view, columns, required = [], members = false }: {
  view:string; columns:string[]; required?:string[]; members?:boolean;
}) {
  return <section>
    <strong>{view}</strong>
    <p>{members ? t("One row per family member") : t("One row per approved document")}</p>
    <ul>{columns.map(name => <li key={name}>
      <code>{name}</code>
      {required.includes(name) && <span>{t("Required for approval")}</span>}
    </li>)}</ul>
  </section>;
}

export function ModelStatus({info}:{info:QwenStatus}) {
  const messages = {
    ready: "Ready for images and text",
    missing_files: !info.weights && !info.projector ? "Model and vision projector missing" :
      !info.weights ? "Model weights missing" : "Vision projector missing",
    disabled: "Installed but disabled",
    worker_unavailable: "No recent worker report",
    unverified: "Model status unverified",
    wrong_model: "Unexpected model. Check the worker.",
    vision_unavailable: "Image input unavailable. Check the projector.",
    unavailable: "Model unreachable. Check the Qwen service.",
  };
  return <p className="wf-hint" role="status">
    <strong>{info.model}</strong><br/>{t(messages[info.status] ?? messages.unverified)}
    {info.status === "missing_files" && <><br/>{t("See docs/qwen-vl.md for setup.")}</>}
  </p>;
}

export function ColumnMap({schema}:{schema:Mapping}) {
  return <details className="wf-columns">
    <summary>{t("Database columns")} · {schema.columns.length}
      {schema.members && " + " + schema.members.columns.length}</summary>
    <p>{schema.version}</p>
    <Columns view={schema.view} columns={schema.columns} required={schema.required}/>
    {schema.additional && <section>
      <strong>tambahan</strong>
      <p>{t("Additional fields appear here after verification.")}</p>
      <ul>{schema.additional.map(name=><li key={name}><code>{name}</code></li>)}</ul>
    </section>}
    {schema.members && <Columns view={schema.members.view} columns={schema.members.columns} members/>}
    <p>{t("Missing values remain null.")}</p>
  </details>;
}

const states: Record<string,string> = {
  completed:"Completed", timeout:"Timed out", fallback:"Reader unavailable or invalid response",
  skipped:"Skipped by processing limits", no_evidence:"No source evidence",
  local:"Local rules applied", unmapped:"Check the page type"
};

export function ModelContribution({trace}:{trace?:StructuredTrace}) {
  if (!trace?.model || trace.qwen_added == null) return null;
  const completed = trace.pages.filter(p=>p.state==="completed").length;
  return <p>{t("Qwen completed {0} of {1} pages · {2} fields added for review",completed,trace.pages.length,trace.qwen_added)}</p>;
}

export function StructuredReport({trace}:{trace:StructuredTrace}) {
  return <details open>
    <summary>{t("Structured extraction")} · {trace.model ?? t("Local rules only")}</summary>
    <p>{t("{0} added for review · {1} discarded",trace.added,trace.discarded)}</p>
    <ModelContribution trace={trace}/>
    {!!trace.conflicts && <p className="wf-reason">{t("Conflicting fields ({0}). Compare the source pages in the document trace.",trace.conflicts)}</p>}
    {trace.pages.some(p=>p.limited) && <p className="wf-reason">{t("Reading limit reached. Check the remaining fields on the source page.")}</p>}
    {trace.pages.map(p=><div className="wf-page" key={p.page}>
      <span>{t("P.")} {p.page}
        {p.labels!=null && <><br/>{t("{0} from labels · {1} from sentences",p.labels,p.narrative??0)}</>}
        {!!p.unreadable_totals && <><br/>{t("Check the amount on the source page.")}</>}
        {p.input && <><br/>{t(p.input==="vision" ? "Image and text" : "Text input")}</>}</span>
      <b>{t(states[p.state] ?? p.state)}</b>
      {p.ms!=null && <span>{(p.ms/1000).toFixed(1)} s</span>}
    </div>)}
  </details>;
}

export async function downloadStructured(token:string,doc:string,version:string) {
  const data = await request(token,"documents/"+encodeURIComponent(doc)+"/structured/"+encodeURIComponent(version));
  const url = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = "docintel-"+version+".json";
  link.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}
