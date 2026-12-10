import { useCallback, useEffect, useRef, useState } from "react";
import {
  DocumentSummary,
  PageKey,
  UserProfile,
  downloadDocumentExport,
  fetchDocuments,
  uploadDocumentFile,
} from "../api/client";
import { DocumentFlow, fetchDocumentFlow } from "../api/flow";
import { DocumentLoopMap, TenStepTimeline } from "../components/FlowCanvas";
import { FlowReadResult } from "../components/FlowReadResult";
import { docTypeLabel, plainDuration, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
  onNavigate?: (page: PageKey) => void;
}

const UPLOAD_ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";
const POLL_MS = 1500;

function ingestSummary(flow: DocumentFlow): string {
  if (flow.status === "ready") {
    return flow.total_ms !== null
      ? `Finished in ${plainDuration(flow.total_ms)} from upload (including queue time). Ready to export.`
      : "Reading finished and ready to export.";
  }
  if (flow.status === "needs_review") {
    return "Reading finished, but the file is held for the Officer Review Desk because one or more values need verification.";
  }
  if (flow.status === "failed") return "Processing stopped with an error. The original file remains safely encrypted.";
  return "Processing in the local queue. This page refreshes automatically.";
}

/** Follow one document through the exact 10-step PPT reference flow and the Read -> Learn -> Release loop. */
export function FlowPage({ token, user, onNavigate }: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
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
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load document list."));
  }, [loadDocuments]);

  useEffect(() => {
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
        if (next.steps.some((s) => s.state === "waiting")) {
          timer = window.setTimeout(load, POLL_MS);
        }
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Failed to load document flow.");
      }
    };
    setFlow(null);
    setExportNotice(null);
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [token, selectedId]);

  async function handleFile(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const uploaded = await uploadDocumentFile(token, file, false);
      await loadDocuments();
      setSelectedId(uploaded.document_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload file.");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function handleExport(format: "json" | "csv") {
    if (!flow) return;
    setExportBusy(true);
    setExportNotice(null);
    try {
      await downloadDocumentExport(token, flow.document_id, flow.filename, format);
      setExportNotice(`Started ${format.toUpperCase()} export download for ${flow.filename}.`);
    } catch (err) {
      setExportNotice(err instanceof Error ? err.message : "Failed to export document.");
    } finally {
      setExportBusy(false);
    }
  }

  return (
    <div className="flow-page">
      <div className="page-intro">
        <div>
          <h1 className="page-title">Document Flow (10 Steps &amp; Model Loop)</h1>
          <p className="page-lead">
            Trace one document across the reference architecture: 5 reading steps (only OCR runs on GPU), 5 understanding and rule-validation steps on CPU, and its link to Officer Review, Label Store, and Model Registry.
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
            Select a document to trace
          </label>
          <select
            id="flow-document"
            className="field-select"
            value={selectedId ?? ""}
            onChange={(e) => setSelectedId(e.target.value || null)}
            disabled={documents.length === 0}
          >
            {documents.length === 0 && <option value="">No documents yet</option>}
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
              {uploading ? "Uploading..." : "Upload PDF or image"}
            </label>
          </>
        )}
      </div>

      {error && (
        <div className="state-box state-error" role="alert">
          {error}
        </div>
      )}
      {exportNotice && (
        <div className="state-box" role="status">
          {exportNotice}
        </div>
      )}
      {!flow && !error && selectedId && (
        <div className="state-box" role="status">
          Loading 10-step document trace...
        </div>
      )}
      {!selectedId && !error && (
        <div className="state-box">
          No documents uploaded yet. Upload a PDF or image to follow its 10-step journey here.
        </div>
      )}

      {flow && (
        <div className="flow-canvas">
          <TenStepTimeline summary={ingestSummary(flow)} steps={flow.steps} />

          {flow.loop_trace && (
            <DocumentLoopMap
              flow={flow}
              trace={flow.loop_trace}
              onNavigate={onNavigate}
              onExport={(fmt) => void handleExport(fmt)}
              exportBusy={exportBusy}
            />
          )}

          <section className="flow-panel" aria-label="Extracted document values">
            <div className="flow-panel-head">
              <h2>Extracted from this document</h2>
              {onNavigate && (
                <button type="button" className="btn btn-sm" onClick={() => onNavigate("dokumen")}>
                  View images &amp; evidence in Documents
                </button>
              )}
            </div>
            <FlowReadResult token={token} documentId={flow.document_id} refreshKey={flow.status} />
          </section>
        </div>
      )}
    </div>
  );
}
