import { docTypeLabel, humanizeFieldName } from "../labels";
import { t, locale, translatedLabel, unit } from "../i18n";
import { useEffect, useRef, useState } from "react";
import { AgentRun, Calibration, Candidate, Performance, agentRequest } from "../api/agentic";
import { UserProfile } from "../api/client";

const words: Record<string, string> = {
  id: "Indonesian", en: "English", mixed: "Mixed", unknown: "Unknown",
  shadow: "Shadow", assisted: "Assisted", active: "Active",
  accept: "Validation passed", human_review: "Needs review", incomplete: "Incomplete",
  failed: "Failed", ready: "Completed", needs_review: "Awaiting review",
  validated: "Requirements met", unverified_candidate: "Confirm the candidate",
  no_feasible_action: "No safe next step", invalid_nik: "Invalid NIK format",
  date_mismatch: "Date of birth mismatch", missing_evidence: "Incomplete evidence",
  invalid_value: "Confirm the value", required_missing: "Required value missing", invalid_row: "Check family relationships",
  unsupported_schema: "Confirm the document type", baseline_review: "Initial checks require review",
  ambiguous_value: "Ambiguous value", model_missing: "Local model unavailable", blank: "Blank or unreadable page",
  budget: "Attempt limit reached", stagnation: "Retry did not improve the result",
  timeout: "Timed out", graph_error: "Processing stopped", conflict: "Conflicting readings",
  recovered: "Candidate found", no_gain: "No improvement", tool_error: "Reader failed", confirmed: "Same reading, review required",
  transient_error: "Temporary error", multiple_identities: "Multiple identity cards",
  region_pad: "Reread crop", region_contrast: "Adjust crop contrast",
  oversized_region: "Region exceeds the area limit", small_region: "Region is too small",
  low_score: "Low reader score", low_contrast: "Low contrast",
  new_strategy: "Changed strategy after an earlier attempt", retry_transient: "Retry after temporary failure",
  previous_attempt: "Already tried", no_region: "No usable region", digital_page: "Digital page",
  missing_image: "Missing image", memory_limit: "Memory limit reached", disabled: "Disabled",
  page_alternative: "Read in grayscale", local_visual: "Check with vision model",
  request_copy: "Request a new copy", unreadable: "Unreadable", reject: "Reject result",
  conflicting: "Different", ambiguous: "Ambiguous", extracted: "Detected", requires_review: "Needs verification",
  pdf_text_layer: "PDF text", unavailable: "Unavailable",
};
const label = (code: string) => translatedLabel(words[code]) ?? docTypeLabel(code).replaceAll("_", " ");
const ms = (n: number | null) => n == null ? t("Not measured") : n.toLocaleString(locale(), { maximumFractionDigits: 1 }) + " ms";
const area = (ratio?: number | null) => ratio == null ? "" : " · " +
  t("{0} of the page", ratio.toLocaleString(locale(), {style:"percent", maximumSignificantDigits:3}));

interface Props {
  token: string;
  user: UserProfile;
  documentId: string;
  versionId?: string | null;
  field?: string;
  onUse?: (value: string) => void;
}

export function AgentProcessing(props: Props) {
  const [show, setShow] = useState(!props.field);
  if (!show) return <button type="button" className="btn btn-sm" onClick={() => setShow(true)}>{t("View OCR process")}</button>;
  return <RunPanel key={[props.documentId, props.versionId, props.user.user_id, props.user.tenant_id].join("/")} {...props} />;
}

function RunPanel({ token, user, documentId, versionId, field, onUse }: Props) {
  const [run, setRun] = useState<AgentRun | null>(null);
  const [fields, setFields] = useState<Candidate[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const controller = useRef(new AbortController());
  const canReview = user.permissions.includes("doc:review");
  const authorized = canReview && ["doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"]
    .every(p => user.permissions.includes(p));

  useEffect(() => {
    const current = new AbortController();
    controller.current = current;
    setRun(null);
    setBusy(false);
    setFields(null);
    setError(false);
    agentRequest<{runs: AgentRun[]}>(token, "documents/" + encodeURIComponent(documentId) + "/agent-runs", current.signal)
      .then(({ runs }) => {
        if (!current.signal.aborted) setRun(runs.find(r => !versionId || r.version_id === versionId) ?? null);
      })
      .catch(() => { if (!current.signal.aborted) setError(true); });
    return () => current.abort();
  }, [documentId, versionId, token]);

  async function request(action?: string) {
    if (!run || busy) return;
    setBusy(true);
    setError(false);
    const path = "agent-runs/" + encodeURIComponent(run.run_id);
    const signal = controller.current.signal;
    try {
      if (action) {
        const response = await agentRequest<{disposition: string; document_status: string}>(token, path + "/review", signal, action);
        if (!signal.aborted) setRun({ ...run, ...response });
      } else {
        const response = await agentRequest<{candidates: Candidate[]}>(token, path + "/candidates", signal);
        if (!signal.aborted) setFields(response.candidates);
      }
    } catch {
      if (!signal.aborted) setError(true);
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  if (!run) return error || field ? <p className="section-caption">{error ? t("Could not load OCR history.") : t("No adaptive OCR history yet.")}</p> : null;
  const d = run.decision;
  return (
    <section className="agent-panel" aria-label={t("Adaptive OCR processing")}>
      <div className="section-header-inline">
        <strong>{t("Adaptive OCR ·")} {label(run.mode)}</strong>
        <span className="section-caption">{label(run.document_status)}</span>
      </div>
      <p>{label(d.status)} · {label(run.language)} · {label(run.document_type)} · {ms(d.duration_ms)}</p>
      <p>{run.history.length} {t("additional attempts ·")} {d.recovered} {t("recovery candidates ·")} {d.unresolved} {t("unresolved values")}</p>
      <details>
        <summary>{t("Steps and reasons for review")}</summary>
        <p>{label(d.reason)} · {run.policy_version}</p>
        {d.failures.length > 0 && <p>{d.failures.map(label).join(" · ")}</p>}
        <ol>
          {run.pages.map(p => <li key={p.page}>{t("Page")} {p.page} · {label(p.engine)} · {label(p.language)}
            {p.baseline_region_reads > 0 && " · " + p.baseline_region_reads + (" " + t("initial retry"))}</li>)}
          {run.history.map(h => <li key={h.iteration}>
            {h.plan.field && humanizeFieldName(h.plan.field)+" · "}{label(h.plan.action)} {t("· page")} {h.plan.page}
            {area(h.plan.area_ratio)} · {label(h.outcome)} · {ms(h.duration_ms)}
            {!!h.plan.reasons?.length && <div className="section-caption">{h.plan.reasons.map(label).join(" · ")}</div>}
          </li>)}
        </ol>
        {!!run.excluded?.length && <p className="section-caption">{t("Why actions were skipped")} · {run.excluded.map(label).join(" · ")}</p>}
      </details>
      {run.mode === "shadow" && <p className="section-caption">{t("Shadow results do not change document data.")}</p>}
      {authorized && run.has_candidates && (
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => fields ? setFields(null) : void request()}>
          {fields ? t("Hide candidates") : t("Review candidates and original values")}
        </button>
      )}
      {authorized && fields?.filter(c=>!field || c.field_name===field).map((c, i) => (
        <div className="agent-candidate" key={i}>
          <strong>{c.label} {t("· page")} {c.page}</strong>
          <span>{t("Original ·")} {c.raw}</span>
          <span>{t("Normalized ·")} {c.normalized ?? t("Uncertain")} {c.currency} · {label(c.status)}</span>
          {c.bbox && <span>{t("Page region ·")} {c.bbox.map(n => Math.round(n)).join(", ")}</span>}
          {field && c.field_name === field && onUse && c.normalized &&
            ((["region", "alternative"].includes(c.source) && c.status !== "conflicting") ||
             (c.source === "structured" && c.status === "conflicting" && !!c.bbox)) && (
            <button className="btn btn-sm" type="button" onClick={() => onUse(c.normalized!)}>
              {t("Copy to draft for verification")}
            </button>
          )}
        </div>
      ))}
      {run.disposition && <p role="status">{t("Reviewer decision ·")} {label(run.disposition)}</p>}
      {canReview && run.mode !== "shadow" && !field && (
        <details>
          <summary>{t("Flag for follow-up")}</summary>
          <p className="section-caption">{t("This records the decision and holds the document for review. No message will be sent.")}</p>
          <div className="agent-actions">{["reject", "unreadable", "request_copy"].map(action => (
            <button type="button" className="btn btn-sm" key={action} disabled={busy || action === run.disposition}
              onClick={() => void request(action)}>{label(action)}</button>
          ))}</div>
        </details>
      )}
      {error && <p role="alert">{t("Request failed. Check permissions and document version.")}</p>}
    </section>
  );
}

export function AgentMonitor({token}: {token: string}) {
  const [stats, setStats] = useState<Performance | null>(null);
  const [audit, setAudit] = useState<Calibration | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const current = new AbortController();
    setStats(null);
    setAudit(null);
    setFailed(false);
    Promise.all([
      agentRequest<Performance>(token, "learning/strategy-performance", current.signal),
      agentRequest<Calibration>(token, "learning/calibration", current.signal),
    ]).then(([p, a]) => { if (!current.signal.aborted) { setStats(p); setAudit(a); } })
      .catch(() => { if (!current.signal.aborted) setFailed(true); });
    return () => current.abort();
  }, [token]);
  if (failed) return <p role="alert">{t("Could not load adaptive OCR metrics.")}</p>;
  if (!stats?.groups.length || !audit) return null;
  return (
    <section className="agent-panel">
      <strong>{t("Adaptive OCR performance on the active version")}</strong>
      <p>{stats.engines.map(e => label(e.engine) + " · " + e.pages + " " + unit(e.pages, "pages")).join(" / ")}</p>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr>{["Mode", t("Policy"), t("Language"), t("Documents"), t("Needs review"), t("Candidates / attempts"), t("Added time, p95")]
            .map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{stats.groups.map((g, i) => (
            <tr key={i}><td>{label(g.mode)}</td><td>{g.policy}</td><td>{label(g.language)}</td>
              <td>{g.documents}</td><td>{g.review}</td><td>{g.recovered} / {g.attempted}</td><td>{ms(g.p95_ms)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      {stats.actions.map((a, i) => <p key={i}>{label(a.mode)} · {label(a.action)} · {a.recovered} {t("candidates from")} {a.attempts} {t("attempts")}{area(a.mean_area_ratio)}</p>)}
      {stats.feedback && <details>
        <summary>{t("Reviewed first attempts")} · {stats.feedback.policy}</summary>
        <p>{t("Only approved training examples count. Recommendations are for offline testing only.")}</p>
        {stats.feedback.status==="insufficient_data" && <p>{t("Insufficient evidence to recommend a change.")}</p>}
        {stats.feedback.contexts.map((context,i)=><div key={i}>
          <strong>{docTypeLabel(context.kind)} · {humanizeFieldName(context.field)} · {label(context.engine)}
            {context.low_contrast && " · "+t("Low contrast")}</strong>
          {context.actions.map(a=><p key={a.action}>{label(a.action)} · {t("{0} of {1} matched the reviewer",a.matches,a.observations)}</p>)}
          {context.candidate_for_test && <p>{t("Test offline")} · {label(context.candidate_for_test)}</p>}
        </div>)}
      </details>}
      <p className="section-caption">{t("Calibration pending approval.")} {audit.reviewed} {t("values reviewed.")} {audit.audited
        ? audit.changed + (" " + t("of") + " ") + audit.audited + (" " + t("automatically accepted values were corrected during audit."))
        : t("No audit sample of automatically accepted values yet.")}</p>
    </section>
  );
}
