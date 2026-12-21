import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Check, Download, Network } from "lucide-react";
import {
  ApiError, downloadDocumentExport, fetchDocumentDetail, fetchFieldLabels, submitReviewPatch,
  type DocumentDetail, type ExportFormat, type ExtractedFieldItem, type KKMemberItem, type UserProfile,
} from "../api/client";
import { MemberFields } from "../components/MemberFields";
import { stages } from "../workflow/model";
import { t, translatedLabel } from "../i18n";
import { ModelContribution } from "../workflow/Structured";
import { docTypeLabel, formatPercent, humanizeFieldName, statusLabel } from "../labels";
import { messages, modes, request, visited, type Result, type Run } from "../workflow/workflowApi";
import { SourceViewer } from "./SourceViewer";
import { FieldCheck } from "./FieldCheck";

interface Props {
  token: string;
  user: UserProfile;
  selected: string;
  onBack: () => void;
  onDetails: () => void;
  onStudio: () => void;
  onOpen: (id: string) => void;
}

type Snapshot = {doc: DocumentDetail; run: Run | null};

function workflow(id: string) {
  return "documents/" + encodeURIComponent(id) + "/workflow";
}

function Processing({status, progress}: Result) {
  return <div className="cw-sheet cw-empty" role="status">
    <h2>{status === "queued" ? t("Queued for processing") : t("Reading your document")}</h2>
    {progress && progress.pages > 0 && <>
      <progress value={progress.completed} max={progress.pages} aria-label={t("Pages processed")}/>
      <span>{t("{0} of {1} pages processed", progress.completed, progress.pages)}</span>
    </>}
    <p>{t("You can go back to the list. Processing continues automatically.")}</p>
  </div>;
}

/** How much of each page reached a field. Unread lines are outlined on the page. */
function ReadingCoverage({coverage}: {coverage?: Run["coverage"]}) {
  const pages = Object.entries(coverage ?? {});
  if (!pages.length) return null;
  const open = pages.reduce((sum, [, p]) => sum + p.lines - p.covered, 0);
  return <p className="cw-coverage">{t("Reading coverage")}: {pages.map(([num, p]) =>
    t("page {0} {1}", num, formatPercent(p.ratio, 0))).join(", ")}
    {open > 0 && <> · {t("{0} lines not in any field, outlined on the page", open)}</>}</p>;
}

const pagesText = (pages?: number[]) => t("Pages {0}", (pages ?? []).join(", "));

/** A file split by the selected types: each part is its own document with its own fields. */
function Parts({doc, onOpen}: {doc: DocumentDetail; onOpen: (id: string) => void}) {
  const parts = doc.children ?? [];
  const skipped = doc.pages.filter(page => page.page_doc_type === "dilewati").length;
  return <section className="cw-sheet cw-parts" aria-labelledby="cw-parts">
    <h2 id="cw-parts">{t("Documents in this file")} <span>({parts.length})</span></h2>
    <p>{t("The file was split into one document per detected document. Open each one to check its fields.")}</p>
    {skipped > 0 && <p>{t("{0} pages were not a selected type and were skipped.", skipped)}</p>}
    <ul>{parts.map(part => <li key={part.document_id}>
      <button className="cw-row" onClick={() => onOpen(part.document_id)}>
        <span className="cw-name">{docTypeLabel(part.doc_type ?? "")}</span>
        <span className="cw-pages">{pagesText(part.source_pages)}</span>
        <span className="cw-state" data-status={part.status}>{statusLabel(part.status ?? "")}</span>
        <span className="cw-action">{t("Open")}<ArrowRight size={17} aria-hidden="true"/></span>
      </button>
    </li>)}</ul>
  </section>;
}

const STATUS_PILL: Record<string, string> = {ready: "pill", needs_review: "pill pill-warn", failed: "pill pill-bad", cancelled: "pill pill-bad"};
const needsCheck = (m: KKMemberItem) => m.status === "perlu_verifikasi" || !m.row_valid;

/** What the agents did on this version, from the stored run: stages visited, with counts only. */
function AgentHistory({run}: {run: Run}) {
  const text = run.pages.filter(p => p.lane !== "ocr").length;
  const ocr = run.pages.filter(p => p.lane !== "text" && !p.ocr_unavailable).length;
  const detail: Partial<Record<string, string>> = {
    input: t("{0} pages", run.pages.length),
    text: t("{0} pages from the text layer", text),
    ocr: t("{0} pages read by OCR", ocr),
    layout: t("{0} tables, {1} label pairs", run.tables, run.pairs),
    validate: [t("{0} fields, {1} members", run.fields, run.members),
      ...run.reasons.map(code => messages[code] ? t(messages[code]) : "")].filter(Boolean).join(" "),
    adaptive: t("Mode {0}, {1} attempts", t(modes[run.mode] ?? run.mode), run.attempts),
    review: run.resolution === "pending" ? t("Waiting for a reviewer") : t("Approved by reviewer"),
  };
  const steps = visited(run).steps;
  return <details className="cw-sheet cw-history">
    <summary>{t("Agent history")} <span>{t("{0} steps", steps.length)}</span></summary>
    <ol>{steps.map(({id}) => <li key={id}><b>{t(stages[id][0])}</b>: {detail[id] ?? t(stages[id][1])}</li>)}</ol>
  </details>;
}

function firstName(name: string | null): string {
  return name?.trim().split(/\s+/)[0] ?? "-";
}

/** Family members as tabs: the selected row is marked on the page, its values are listed below. */
function Members({doc, index, onPick, label, token, canReview, busy, onVerify, onSaved}: {
  doc: DocumentDetail; index: number; onPick: (i: number) => void; label: (name: string) => string; token: string;
  canReview: boolean; busy: boolean; onVerify: (m: KKMemberItem) => void; onSaved: () => Promise<void>;
}) {
  const members = doc.kk_members;
  const m = members[index];
  const values: Array<[string, string | null]> = [["nama_lengkap", m.nama_lengkap], ["nik", m.nik],
    ...Object.entries(m.member_fields ?? {jenis_kelamin: m.jenis_kelamin, tempat_lahir: m.tempat_lahir,
      tanggal_lahir: m.tanggal_lahir, agama: m.agama, jenis_pekerjaan: m.jenis_pekerjaan})
      .filter(([key]) => key !== "nama_lengkap" && key !== "nik")];
  const check = needsCheck(m);
  return <div className="cw-members">
    <div className="cw-members-head"><h3>{t("Family members")}</h3><small>{t("{0} of {1}", index + 1, members.length)}</small></div>
    <div className="segmented-group cw-member-tabs" role="group" aria-label={t("Family members")}>
      {members.map((x, i) => <button key={x.id} type="button" className="segmented-btn" aria-pressed={i === index}
        onClick={() => onPick(i)}>
        {x.row_index}. {firstName(x.nama_lengkap)}
        {needsCheck(x) && <span className="cw-dot" aria-label={t("To check")} role="img">●</span>}
      </button>)}
    </div>
    <dl className="cw-member-grid" data-check={check}>
      {values.map(([key, value]) => <div key={key} className={key === "nama_lengkap" || key === "nik" ? "wide" : undefined}>
        <dt>{label(key)}</dt><dd>{value ?? t("Not found")}</dd>
      </div>)}
    </dl>
    {check && <p className="cw-member-hint">{t("Check this row against the page before verifying it.")}</p>}
    {canReview && <div className="cw-member-actions">
      {check && <button className="btn" disabled={busy} onClick={() => onVerify(m)}>{t("Verify member row")}</button>}
      {doc.active_version_id && <MemberFields member={m} token={token} documentId={doc.document_id}
        version={doc.active_version_id} canEdit onSaved={onSaved} listed/>}
    </div>}
  </div>;
}

export function DocumentReview(props: Props) {
  const {token, selected, user, onBack, onStudio, onDetails, onOpen} = props;
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [progress, setProgress] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [focusId, setFocusId] = useState("");
  const [dirty, setDirty] = useState(false);
  const reload = () => setRevision(n => n + 1);
  const hasArchive = user.allowed_pages.includes("dokumen");

  useEffect(() => {
    let live = true;
    void fetchFieldLabels(token).then(data => { if (live) setLabels(data.fields); });
    return () => { live = false; };
  }, [token]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function load() {
      try {
        const result = await request<Result>(token, workflow(selected) + "?progress=true", {signal: controller.signal});
        if (controller.signal.aborted) return;
        if (["queued", "processing"].includes(result.status)) {
          setSnapshot(null);
          setProgress(result);
          timer = window.setTimeout(load, 1300);
          return;
        }
        const doc = await fetchDocumentDetail(token, selected);
        if (controller.signal.aborted) return;
        if (doc.status !== result.status || (result.run && result.run.version_id !== doc.active_version_id)) {
          setError(t("The document changed. Reload to see the current version."));
          return;
        }
        setProgress(null);
        setNotice("");
        setFocusId("");
        setSnapshot({doc, run: result.run});
      } catch (e) {
        if (!controller.signal.aborted) setError(e instanceof ApiError ? e.message : t("Could not open the document."));
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }
    setError("");
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [selected, token, revision]);

  async function execute(action: () => Promise<void>, download = false) {
    if (busy) return;
    setBusy(true);
    setNotice("");
    try {
      await action();
      if (download) {
        setNotice(t("Download started."));
        setBusy(false);
      } else reload();
    } catch (e) {
      const message = e instanceof ApiError ? e.message : t("Action interrupted. Reload to check the latest status.");
      if (!(e instanceof ApiError) || [404, 409].includes(e.status)) setError(message);
      else setNotice(message);
      setBusy(false);
    }
  }

  const doc = snapshot?.doc;
  const run = snapshot?.run;
  const archive = hasArchive && <button className="cw-link" onClick={onDetails} disabled={busy}>
    {t("Full details")}<ArrowRight size={16} aria-hidden="true"/></button>;
  const label = (field: ExtractedFieldItem) => translatedLabel(labels[field.field_name]) ?? humanizeFieldName(field.field_name);
  const sensitive = doc && (doc.sensitivity === "sensitive_pii" || ["ktp", "npwp", "kk"].includes(doc.doc_type));
  const canRead = !sensitive || user.permissions.includes("pii:read_unmasked");
  const canReview = canRead && user.permissions.includes("doc:review") &&
    (!sensitive || user.permissions.includes("pii:read_sensitive"));
  const pending = doc?.fields.filter(f => f.status === "perlu_verifikasi") ?? [];
  const ready = doc?.status === "ready" && run?.resolution !== "pending";
  const checking = doc?.status === "needs_review" && canReview;
  const active = doc?.fields.find(f => f.id === focusId) ?? pending[0];
  const [manualPage, setManualPage] = useState<number | null>(null);
  const [loaded, setLoaded] = useState(0);
  const [memberPick, setMemberPick] = useState<number | null>(null);
  const members = doc?.kk_members ?? [];
  const memberIndex = Math.min(memberPick ?? Math.max(0, members.findIndex(needsCheck)), Math.max(0, members.length - 1));
  const member = members[memberIndex];
  const page = manualPage ?? active?.page_num ?? member?.page_num ?? 1;
  const [verified, setVerified] = useState(false);
  const [format, setFormat] = useState<ExportFormat>("xlsx");
  const choose = (id: string) => {
    setFocusId(id);
    setVerified(false);
    setManualPage(null);
    setNotice("");
    document.querySelector(".cw-review")?.scrollIntoView({block: "start"});
  };
  const canApprove = checking && run?.resolution === "pending" && !run.blockers.length &&
    !pending.length && !focusId && !!doc && (doc.fields.length > 0 || doc.kk_members.length > 0);
  const blocked = !ready && !pending.length && !focusId && !canApprove;
  const message = run?.blockers.map(code => messages[code]).find(Boolean);
  const detailsRequired = !doc?.fields.length && !doc?.kk_members.length;
  const needsReview = checking && active;
  const save = (field: ExtractedFieldItem, value: string, missing: boolean) => {
    void execute(async () => {
      await submitReviewPatch(token, selected, {
        target_type: "field", target_id: field.id, new_value: missing ? "" : value, mark_missing: missing,
        reason: missing ? t("The proposed value is absent from the source") : t("Verified against source document"),
      });
      setManualPage(null);
      setVerified(false);
    });
  };

  const verifyMember = (m: KKMemberItem) => void execute(() => submitReviewPatch(token, selected, {
    target_type: "kk_member", target_id: m.id, new_value: "", reason: t("Verified against source document"),
  }).then(() => undefined));

  return <>
    <div className="cw-bar cw-nav">
      <button className="cw-link" onClick={onBack} disabled={busy}>
        <ArrowLeft size={18} aria-hidden="true"/>{t("Back to documents")}
      </button>
      <button className="cw-link" onClick={onStudio} disabled={busy}>
        <Network size={17} aria-hidden="true"/>{t("Workflow studio")}
      </button>
    </div>
    {error ? <div role="alert" className="cw-sheet cw-empty">{error}
      <button className="btn" onClick={() => { setVerified(false); setManualPage(null); setSnapshot(null); reload(); }}>{t("Retry")}</button>
    </div> : progress ? <Processing {...progress}/> : !doc ? <p role="status">{t("Opening document...")}</p>
      : doc.status === "split" ? <>
        <header className="cw-intro cw-filename">
          <div><h1>{doc.filename}</h1><p>{docTypeLabel(doc.doc_type)} · {t("Version {0}", doc.version)}</p></div>
          {archive}
        </header>
        <Parts doc={doc} onOpen={onOpen}/>
      </> : !doc.active_version_id || !["ready", "needs_review"].includes(doc.status) ?
        <div className="cw-sheet cw-empty" role="alert">
          <h2>{statusLabel(doc.status)}</h2><p>{t("Check the file and upload a new version in the archive.")}</p>{archive}
        </div> : <>
        <header className="cw-intro cw-filename">
          <div><div className="cw-title"><h1>{doc.filename}</h1>
            <span className={STATUS_PILL[doc.status] ?? "pill pill-quiet"}>{statusLabel(doc.status)}</span></div>
            <p>{docTypeLabel(doc.doc_type)} · {t("{0} pages", doc.page_count)}
            {members.length > 0 && <> · {t("{0} members", members.length)}</>} · {t("Version {0}", doc.version)}
            {doc.parent && <> · <button className="cw-link" onClick={() => onOpen(doc.parent!.document_id)} disabled={busy}>
              {t("From {0}, {1}", doc.parent.filename, pagesText(doc.source_pages))}</button></>}</p>
            <ModelContribution trace={run?.structured}/>
            <ReadingCoverage coverage={run?.coverage}/>
          </div>
          {archive}
        </header>
        <div className="cw-review">
          <div className="cw-left">
            {canRead ? <SourceViewer key={doc.active_version_id + "/" + page} token={token} documentId={selected}
              versionId={doc.active_version_id} page={page} pages={doc.page_count} field={active}
              unread={run?.coverage?.[String(page)]?.uncovered}
              row={member && member.page_num === page ? member.bbox : null}
              setPage={setManualPage} onLoaded={setLoaded}/>
              : <p className="cw-sheet cw-empty">{t("You need permission to see this source document.")}</p>}
            {run && <AgentHistory run={run}/>}
          </div>
          <section className="cw-sheet cw-check" aria-busy={busy} aria-labelledby="cw-result-title">
            <div className="cw-card-head">
              <h2 id="cw-result-title">{t("Extraction result")}</h2>
              <span className="pill pill-quiet">{members.length
                ? t("{0} rows ready", members.filter(m => !needsCheck(m)).length + "/" + members.length)
                : t("{0} fields", doc.fields.length)}</span>
            </div>
            {ready ? <>
              <h2 className="cw-success"><Check size={23} aria-hidden="true"/>{t("Ready to download")}</h2>
              <p>{run?.resolution === "reviewed" ? t("Approved by reviewer") : run?.resolution === "automatic"
                ? t("Auto-approved") : t("Processing complete")}</p>
              <div className="cw-export">
                <select value={format} onChange={e => setFormat(e.target.value as ExportFormat)} aria-label={t("File format")} disabled={busy}>
                  <option value="xlsx">Excel (XLSX)</option><option value="csv">CSV</option><option value="json">JSON</option>
                </select>
                <button className="btn btn-primary" disabled={busy} onClick={() => void execute(() =>
                  downloadDocumentExport(token, selected, doc.filename, format, doc.active_version_id!), true)}>
                  <Download size={18} aria-hidden="true"/>{t("Download results")}
                </button>
              </div>
            </> : !canReview ? <><h2>{t("Awaiting review")}</h2><p>{t("An authorized reviewer must check this document.")}</p></>
              : needsReview ? <FieldCheck key={active.id} field={active} name={label(active)}
                doc={doc} token={token} user={user} remaining={pending.length}
                busy={busy} sourceLoaded={loaded === page && page === active.page_num}
                onSave={save} onDirty={setDirty} onCancel={focusId ? () => choose("") : undefined}/>
              : canApprove ? <>
                <h2>{t("Final check")}</h2>
                <p>{t("Check the results below against the source before releasing this version.")}</p>
              </> : blocked && <>
                <h2>{t("More information needed")}</h2>
                <p>{message ? t(message) : detailsRequired
                  ? t("No structured fields found. Open the archive to mark the values on the page.")
                  : t("Complete the remaining checks in the archive.")}</p>
                {hasArchive && <button className="btn btn-primary" onClick={onDetails}>{t("Continue in archive")}</button>}
              </>}
            {notice && <p role="status" className="cw-notice">{notice}</p>}
            {doc.fields.length > 0 && <div className="cw-output">
              <h3>{t("Extracted fields")} <span>({doc.fields.length})</span></h3>
              <ul>{doc.fields.map(field => {
                const isActive = active?.id === field.id;
                const unresolved = field.status === "perlu_verifikasi";
                const text = <>
                  <span>{label(field)}</span>
                  <strong>{field.field_value ?? t("Not found")}</strong>
                  <small data-pending={unresolved}>
                    {unresolved ? t("To check") : field.reviewed_by ? t("Checked") : statusLabel(field.status)}
                  </small>
                </>;
                return <li key={field.id}>
                  {canRead ? <button aria-current={isActive ? "true" : undefined} disabled={busy || isActive || dirty}
                    onClick={() => choose(field.id)}>{text}</button> : <div>{text}</div>}
                </li>;
              })}</ul>
            </div>}
            {member && <Members doc={doc} index={memberIndex} label={name => translatedLabel(labels[name]) ?? humanizeFieldName(name)}
              token={token} canReview={!!canReview && !ready} busy={busy} onVerify={verifyMember}
              onSaved={async () => reload()}
              onPick={i => { setMemberPick(i); setManualPage(members[i].page_num); }}/>}
            {canApprove && <div className="cw-approve">
              <label><input type="checkbox" checked={verified} disabled={busy || loaded !== page}
                onChange={e => setVerified(e.target.checked)}/>{t("I checked the results against the source document.")}</label>
              <button className="btn btn-primary" disabled={busy || !verified || loaded !== page}
                onClick={() => void execute(() => request<void>(token,
                  workflow(selected) + "/" + encodeURIComponent(run.version_id) + "/approve", {method: "POST"}))}>
                {t("Approve and forward")}
              </button>
            </div>}
          </section>
        </div>
      </>}
  </>;
}
