import { t } from "../i18n";
import { apiMessage } from "../i18n/apiMessages";
import { UPLOAD_ACCEPT, UPLOAD_FORMATS } from "../upload";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  DocumentSummary,
  type ExportFormat,
  PageKey,
  UserProfile,
  downloadDocumentExport,
  fetchDocuments,
  uploadDocumentFile,
} from "../api/client";
import { DocumentFlow, fetchDocumentFlow } from "../api/flow";
import { DocumentLoopMap, TenStepTimeline } from "../components/FlowCanvas";
import { WorkflowStudio } from "../workflow/WorkflowStudio";
import { AgentProcessing } from "../components/AgentProcessing";
import { FlowReadResult } from "../components/FlowReadResult";
import { docTypeLabel, plainDuration, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
  documentId: string;
  onSelect: (id:string)=>void;
  onNavigate?: (page: PageKey) => void;
}

const POLL_MS = 1500;

function ingestSummary(flow: DocumentFlow): string {
  if (flow.status === "ready") {
    return flow.total_ms !== null
      ? t("Completed in {0}, including queue time. The document is ready for export.", plainDuration(flow.total_ms))
      : t("The document has been read and is ready for export.");
  }
  if (flow.status === "needs_review") {
    return t("The document is awaiting human review.");
  }
  if (flow.status === "failed") return t("Processing failed. The source file remains encrypted.");
  if (flow.status === "cancelled") return t("Job cancelled.");
  return t("Waiting for local processing. Status updates automatically.");
}

export function FlowPage(props: Props) {
  const [inspect,setInspect] = useState(false);
  const {documentId,onSelect:setDocumentId}=props;
  const scope = JSON.stringify([props.user.tenant_id,props.user.user_id]);
  const openTrace = () => setInspect(true);
  if (!inspect) return <WorkflowStudio key={scope} scope={scope} onDocuments={openTrace}
    workspace={{token:props.token,user:props.user,documentId,select:setDocumentId,inspect:openTrace}}/>;
  return <DocumentTrace key={scope} {...props} initialDocumentId={documentId}
    onBack={id=>{setDocumentId(id??"");setInspect(false);}}/>;
}

function DocumentTrace({ token, user, onNavigate, onBack, onSelect, initialDocumentId }: Props & {
  onBack: (id:string|null) => void; initialDocumentId:string;
}) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(initialDocumentId || null);
  const [flow, setFlow] = useState<DocumentFlow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportNotice, setExportNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const canUpload = user.permissions.includes("doc:upload");

  const loadDocuments = useCallback(async () => {
    const list = await fetchDocuments(token);
    setDocuments(list);
    return list;
  }, [token]);

  useEffect(() => {
    loadDocuments()
      .then((list) => setSelectedId((current) => current ?? list[0]?.document_id ?? null))
      .catch((err) => setError(err instanceof Error ? err.message : t("Could not load the document list.")));
  }, [loadDocuments]);

  useEffect(() => {
    onSelect(selectedId??"");
    if (!selectedId) {
      setFlow(null);
      return;
    }
    let active = true;
    let timer: number | undefined;
    const load = async () => {
      try {
        const next = await fetchDocumentFlow(token, selectedId);
        if (!active) return;
        setFlow(next);
        setError(null);
        if (["queued","processing"].includes(next.status)) {
          timer = window.setTimeout(load, POLL_MS);
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : t("Could not load the document trace."));
      }
    };
    setFlow(null);
    setExportNotice(null);
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [token, selectedId,onSelect]);

  async function handleFile(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const uploaded = await uploadDocumentFile(token, file, false);
      await loadDocuments();
      setSelectedId(uploaded.document_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Failed to upload file."));
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function handleExport(format: ExportFormat) {
    if (!flow) return;
    setExportBusy(true);
    setExportNotice(null);
    try {
      await downloadDocumentExport(token, flow.document_id, flow.filename, format, flow.version_id);
      setExportNotice(t("Started the {0} download for {1}.", format.toUpperCase(), flow.filename));
    } catch (err) {
      setExportNotice(err instanceof Error ? err.message : t("Failed to export document."));
    } finally {
      setExportBusy(false);
    }
  }

  return (
    <div className="flow-page">
      <div className="page-intro">
        <div>
          <button type="button" className="btn btn-sm" onClick={()=>onBack(selectedId)}>{t("Back to canvas")}</button>
          <h1 className="page-title">{t("Document trace")}</h1>
          <p className="page-lead">
            {t("These records show actual processing. Editing the canvas does not change how files are processed.")}
          </p>
        </div>
        {flow && (
          <div className="flow-intro-badges">
            <span className={statusBadgeClass(flow.status)}>{statusLabel(flow.status)}</span>
            <span className="flow-type-pill">{docTypeLabel(flow.doc_type)}</span>
          </div>
        )}
      </div>

      <div className="flow-picker">
        <div className="field-group">
          <label className="field-label" htmlFor="flow-document">
            {t("Select a document")}
          </label>
          <select
            id="flow-document"
            className="field-select"
            value={selectedId ?? ""}
            onChange={(e) => setSelectedId(e.target.value || null)}
            disabled={documents.length === 0}
          >
            {documents.length === 0 && <option value="">{t("No documents yet")}</option>}
            {documents.map((d) => (
              <option key={d.document_id} value={d.document_id}>
                {d.filename} ({docTypeLabel(d.doc_type)})
              </option>
            ))}
          </select>
        </div>
        {canUpload && (
          <>
            <input
              ref={fileInput}
              id="flow-upload"
              type="file"
              accept={UPLOAD_ACCEPT}
              className="visually-hidden-input"
              onChange={(e) => void handleFile(e.target.files?.[0])}
            />
            <label htmlFor="flow-upload" className="btn btn-primary file-trigger-label" aria-disabled={uploading}>
              {uploading ? t("Uploading...") : t("Upload document")}
            </label>
          </>
        )}
      </div>

      {error && (
        <div className="state-box state-error" role="alert">
          {apiMessage(error)}
        </div>
      )}
      {exportNotice && (
        <div className="state-box" role="status">
          {exportNotice}
        </div>
      )}
      {!flow && !error && selectedId && (
        <div className="state-box" role="status">
          {t("Loading document trace...")}
        </div>
      )}
      {!selectedId && !error && (
        <div className="state-box">
          {t("Upload a document to see its processing trace. Supported formats include {0}.", UPLOAD_FORMATS)}
        </div>
      )}

      {flow && (
        <div className="flow-canvas">
          <TenStepTimeline summary={ingestSummary(flow)} steps={flow.steps} />
          <AgentProcessing key={flow.document_id + flow.status} token={token} user={user} documentId={flow.document_id} />

          {flow.loop_trace && (
            <DocumentLoopMap
              flow={flow}
              trace={flow.loop_trace}
              onNavigate={onNavigate}
              onExport={(fmt) => void handleExport(fmt)}
              exportBusy={exportBusy}
            />
          )}

          <section className="flow-panel" aria-label={t("Document extraction results")}>
            <div className="flow-panel-head">
              <h2>{t("Extraction results")}</h2>
              {onNavigate && (
                <button type="button" className="btn btn-sm" onClick={() => onNavigate("dokumen")}>
                  {t("View evidence in Documents")}
                </button>
              )}
            </div>
            {["ready","needs_review"].includes(flow.status) &&
              <FlowReadResult token={token} documentId={flow.document_id} versionId={flow.version_id} refreshKey={flow.status} />}
          </section>
        </div>
      )}
    </div>
  );
}
