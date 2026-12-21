import { useEffect, useId, useRef, useState } from "react";
import { ArrowRight, CircleAlert, CircleCheck, Clock3, Download, File, LockKeyhole, Search, Upload } from "lucide-react";
import {
  ApiError, fetchDocumentTypes, fetchDocuments, uploadDocumentFile,
  type DocumentSummary, type DocumentTypeOption, type UserProfile,
} from "../api/client";
import { locale, t, unit } from "../i18n";
import { docTypeLabel, statusLabel } from "../labels";
import { UPLOAD_ACCEPT, UPLOAD_FORMATS } from "../upload";
import { DocumentReview } from "./DocumentReview";
import "../styles/workspace.css";

type OpenFile = (id: string) => void;
interface Props {
  token: string;
  user: UserProfile;
  selected: string;
  onOpen: OpenFile;
  onBack: () => void;
  onDetails: () => void;
  onStudio: () => void;
}

const GROUPS: Record<string, string> = {identitas: "Identity", kesehatan: "Health", perdagangan: "Trade", umum: "Other"};

/** Which documents to read. None selected detects each page and splits the file per detected document. */
function TypePicker({token, value, onChange, disabled}: {
  token: string; value: string[]; onChange: (keys: string[]) => void; disabled: boolean;
}) {
  const [types, setTypes] = useState<DocumentTypeOption[]>([]);
  const id = useId();
  useEffect(() => {
    let live = true;
    fetchDocumentTypes(token).then(list => { if (live) setTypes(list); }, () => undefined);
    return () => { live = false; };
  }, [token]);
  if (!types.length) return null;
  const groups = [...new Set(types.map(type => type.group))];
  const toggle = (key: string) => onChange(value.includes(key) ? value.filter(k => k !== key) : [...value, key]);
  return <fieldset className="cw-types" disabled={disabled} aria-describedby={id + "-hint"}>
    <legend>{t("Documents to read")}</legend>
    <p id={id + "-hint"}>{value.length
      ? t("Each selected document in the file is read on its own. Other pages are skipped.")
      : t("None selected: the type of each page is detected automatically and the file is split into one document per detected document.")}</p>
    {groups.map(group => <div key={group} className="cw-type-group" role="group" aria-labelledby={id + group}>
      <span id={id + group}>{t(GROUPS[group] ?? group)}</span>
      {types.filter(type => type.group === group).map(type => <label key={type.key}>
        <input type="checkbox" checked={value.includes(type.key)} onChange={() => toggle(type.key)}/>
        {docTypeLabel(type.key)}
      </label>)}
    </div>)}
    <div className="cw-type-actions">
      <button type="button" className="cw-link" onClick={() => onChange(types.map(type => type.key))}
        disabled={value.length === types.length}>{t("Select all")}</button>
      <button type="button" className="cw-link" onClick={() => onChange([])} disabled={!value.length}>
        {t("Clear selection")}</button>
    </div>
  </fieldset>;
}

function UploadArea({token, onOpen}: {token: string; onOpen: OpenFile}) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [kinds, setKinds] = useState<string[]>([]);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);

  async function upload(files: FileList | null) {
    if (busy || !files?.length) return;
    if (files.length !== 1) {
      setError(t("Drop one file at a time. No files were uploaded."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await uploadDocumentFile(token, files[0], false, kinds);
      if (mounted.current) onOpen(result.document_id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : t("Upload interrupted. Check recent documents before trying again."));
    } finally {
      setBusy(false);
    }
  }

  return <section className="cw-upload" data-drag={drag} aria-busy={busy}
    onDragOver={e => { e.preventDefault(); setDrag(true); }}
    onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDrag(false); }}
    onDrop={e => { e.preventDefault(); setDrag(false); void upload(e.dataTransfer.files); }}>
    <svg className="cw-paper" viewBox="0 0 92 94" fill="none" stroke="currentColor"
      strokeLinecap="round" strokeLinejoin="round" strokeWidth="2.5" aria-hidden="true">
      <rect x="6" y="6" width="55" height="70" rx="8" transform="rotate(-9 33 41)"
        fill="var(--brand-soft)" strokeOpacity=".62"/>
      <path d="M38 18h32l18 18v46q0 8-8 8H38q-8 0-8-8V26q0-8 8-8Z" fill="var(--sheet)"/>
      <path d="M70 18v18h18Z" fill="var(--brand-soft)"/>
      <path d="M59 57V37m-8 8 8-8 8 8" strokeWidth="4"/>
      <path d="M42 68h30M42 78h21" strokeOpacity=".36" strokeWidth="4"/>
    </svg>
    <h2>{drag ? t("Release to upload") : <>
      <span className="cw-drop-copy">{t("Drag and drop a document here")}</span>
      <span className="cw-touch-copy">{t("Upload document")}</span>
    </>}</h2>
    <input type="file" hidden ref={input} accept={UPLOAD_ACCEPT} disabled={busy}
      onChange={e => { void upload(e.currentTarget.files); e.currentTarget.value = ""; }}/>
    <button className="btn btn-primary" disabled={busy} onClick={() => input.current?.click()} aria-describedby="cw-types">
      <Upload size={19} aria-hidden="true"/>{busy ? t("Uploading...") : t("Choose file")}
    </button>
    <span id="cw-types">{UPLOAD_FORMATS}</span>
    <TypePicker token={token} value={kinds} onChange={setKinds} disabled={busy}/>
    {error && <p className="cw-error" role="alert">{error}</p>}
  </section>;
}

const filters = [
  ["all", "All"], ["needs_review", "To check"], ["ready", "Ready to download"],
];

function DocumentRow({doc, onOpen, reviewer, duplicate}: {
  doc: DocumentSummary; onOpen: OpenFile; reviewer: boolean; duplicate: boolean;
}) {
  const ready = doc.status === "ready";
  const review = doc.status === "needs_review";
  const busy = ["processing", "queued"].includes(doc.status);
  const Icon = ready ? CircleCheck : busy ? Clock3 : CircleAlert;
  const action = ready ? t("Download") : review && reviewer ? t("Check") : t("Open");
  const state = ready ? t("Ready to download") : review ? t("To check")
    : doc.status === "processing" ? t("In progress") : statusLabel(doc.status);
  return <li>
    <button className="cw-row" onClick={() => onOpen(doc.document_id)}>
      <span className="cw-name"><File size={21} aria-hidden="true"/><span>{doc.filename}
        {duplicate && doc.created_at && <time dateTime={doc.created_at}>
          {new Date(doc.created_at).toLocaleString(locale(), {dateStyle: "medium", timeStyle: "medium"})}
        </time>}
      </span></span>
      <span className="cw-pages">{doc.page_count} <span>{unit(doc.page_count, "pages")}</span></span>
      <span className="cw-state" data-status={doc.status}><Icon size={18} aria-hidden="true"/>{state}</span>
      <span className="cw-action">{action}{ready ? <Download size={17} aria-hidden="true"/> : <ArrowRight size={17} aria-hidden="true"/>}</span>
    </button>
  </li>;
}

function RecentDocuments({token, onOpen, reviewer}: {token: string; onOpen: OpenFile; reviewer: boolean}) {
  const [docs, setDocs] = useState<DocumentSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [limit, setLimit] = useState(10);

  useEffect(() => {
    let live = true;
    let timer: number | undefined;
    async function load() {
      try {
        const list = await fetchDocuments(token);
        if (!live) return;
        setDocs(list);
        setFailed(false);
        if (list.some(d => ["queued", "processing"].includes(d.status))) timer = window.setTimeout(load, 2500);
      } catch {
        if (live) setFailed(true);
      }
    }
    const reload = () => setRefresh(n => n + 1);
    window.addEventListener("focus", reload);
    void load();
    return () => { live = false; window.clearTimeout(timer); window.removeEventListener("focus", reload); };
  }, [token, refresh]);

  const matches = docs?.filter(d => (filter === "all" || d.status === filter)
    && d.filename.toLowerCase().includes(query.trim().toLowerCase())) ?? [];
  const names = new Map<string, number>();
  docs?.forEach(d => names.set(d.filename, (names.get(d.filename) ?? 0) + 1));
  return <section className="cw-list" aria-labelledby="cw-recent">
    <header className="cw-bar">
      <h2 id="cw-recent">{t("Recent documents")}</h2>
      <label className="cw-search"><Search size={18} aria-hidden="true"/>
        <input type="search" value={query} onChange={e => { setQuery(e.target.value); setLimit(10); }}
          aria-label={t("Search documents")} placeholder={t("Search documents")}/>
      </label>
    </header>
    <div className="cw-filters" role="group" aria-label={t("Document status")}>
      {filters.map(([key, label]) => <button key={key} aria-pressed={filter === key}
        onClick={() => { setFilter(key); setLimit(10); }}>{t(label)}</button>)}
    </div>
    {failed ? <div className="cw-empty" role="alert">{t("Could not load the document list.")}
      <button className="btn" onClick={() => { setFailed(false); setDocs(null); setRefresh(n => n + 1); }}>{t("Retry")}</button>
    </div> : !docs ? <p role="status" className="cw-empty">{t("Loading documents...")}</p>
    : !matches.length ? <div role="status" className="cw-empty">
      {docs.length ? t("No matching documents.") : t("No documents yet.")}
      {!!docs.length && <button className="cw-link" onClick={() => { setQuery(""); setFilter("all"); }}>{t("Clear filters")}</button>}
    </div> : <>
      <div className="cw-row cw-head" aria-hidden="true">
        <span>{t("Document name")}</span><span>{t("Pages")}</span><span>{t("Status")}</span>
      </div>
      <ul>{matches.slice(0, limit).map(doc =>
        <DocumentRow key={doc.document_id} doc={doc} onOpen={onOpen} reviewer={reviewer}
          duplicate={(names.get(doc.filename) ?? 0) > 1}/>)}</ul>
      {limit < matches.length && <button className="cw-link" onClick={() => setLimit(n => n + 10)}>{t("Show more documents")}</button>}
    </>}
  </section>;
}

export function ClientWorkspace(props: Props) {
  const {user, token, selected, onOpen} = props;
  const upload = user.permissions.includes("doc:upload");
  const reviewer = user.permissions.includes("doc:review");
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [selected]);
  return <div className="cw" key={user.tenant_id + "/" + user.user_id}>
    {selected ? <DocumentReview key={selected} {...props}/> : <>
      <header className="cw-intro">
        <div><h1>{t("Process documents")}</h1>
          <p>{upload && reviewer ? t("Upload a file, check the fields, then download the results.")
            : upload ? t("Upload a file and follow its progress here.") : t("Open a document to see its results.")}</p>
        </div>
        <span className="cw-local"><LockKeyhole size={17} aria-hidden="true"/>{t("Processed locally")}</span>
      </header>
      {upload && <UploadArea token={token} onOpen={onOpen}/>}
      <RecentDocuments token={token} onOpen={onOpen} reviewer={reviewer}/>
    </>}
  </div>;
}
