import { DragEvent, FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  DocumentDetail,
  DocumentSummary,
  ExtractedFieldItem,
  KKMemberItem,
  UserProfile,
  downloadDocumentExport,
  fetchDocumentDetail,
  fetchFieldLabels,
  FieldLabels,
  fetchDocuments,
  replaceDocumentVersion,
  submitReviewPatch,
  uploadDocumentFile,
} from "../api/client";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";
import { FieldsTable } from "../components/FieldsTable";
import { AgentProcessing } from "../components/AgentProcessing";
import { LessonsPanel } from "../components/LessonsPanel";
import {
  DetectedTablesSection,
  ExtractedTextViewer,
  GenericPairsSection,
  SpeedSummaryBar,
  StructuredJsonPanel,
  formatDurationParts,
} from "../components/ReadingResultPanels";
import { TeachRegionModal, TeachTarget } from "../components/TeachRegionModal";
import { docTypeLabel, stageLabel, statusBadgeClass, statusLabel } from "../labels";
import { QualityPanel } from "../components/QualityPanel";

interface Props {
  token: string;
  user: UserProfile;
  initialId:string;
  onSelect:(id:string)=>void;
}

interface UploadItemProgress {
  name: string;
  sizeKb: number;
  state: "waiting" | "uploading" | "queued" | "error";
  detail: string;
}

const SENSITIVITY_HUMAN: Record<string, string> = {
  general: "General",
  confidential: "Confidential",
  sensitive_pii: "Personal Data (PII)",
};

export function DocumentsPage({ token, user, initialId, onSelect }: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [reviewCount, setReviewCount] = useState(0);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(initialId || null);
  useEffect(()=>onSelect(selectedDocId??""),[selectedDocId,onSelect]);
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<"all" | "review" | "ready">("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [resultTab, setResultTab] = useState<"extracted" | "text" | "json">("extracted");
  const [showQuality, setShowQuality] = useState(false);
  const [showVersionForm, setShowVersionForm] = useState(false);
  const [dragActive, setDragActive] = useState(false);

  const [markAsDemo, setMarkAsDemo] = useState(false);
  const [uploadMode, setUploadMode] = useState<"single" | "batch">("single");
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<UploadItemProgress[]>([]);
  const [exportBusy, setExportBusy] = useState<"json" | "csv" | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [autoPollEnabled, setAutoPollEnabled] = useState(true);
  const [liveElapsedMs, setLiveElapsedMs] = useState<number | null>(null);
  const processingStartRef = useRef<number | null>(null);

  const [versionFile, setVersionFile] = useState<File | null>(null);
  const [versionBusy, setVersionBusy] = useState(false);
  const [versionMessage, setVersionMessage] = useState<string | null>(null);

  const [editingTarget, setEditingTarget] = useState<{
    targetType: "field" | "kk_member";
    targetId: string;
    label: string;
    value: string;
  } | null>(null);
  const [reviewReason, setReviewReason] = useState("Verified against source document");
  const [isAuditSample, setIsAuditSample] = useState(false);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewNotice, setReviewNotice] = useState<string | null>(null);
  const [teachTarget, setTeachTarget] = useState<TeachTarget | null>(null);
  const [lessonsVersion, setLessonsVersion] = useState(0);

  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);

  const canUpload = user.permissions.includes("doc:upload");
  const canReview = user.permissions.includes("doc:review");

  const loadList = useCallback(
    async (silent = false) => {
      if (!silent) setLoadingList(true);
      setListError(null);
      try {
        const docs = await fetchDocuments(token);
        setDocuments(docs);
        setSelectedDocId((prev) => {
          if (prev && docs.some((d) => d.document_id === prev)) return prev;
          return docs.length > 0 ? docs[0].document_id : null;
        });
      } catch (err) {
        setListError(err instanceof Error ? err.message : "Failed to load document list.");
      } finally {
        if (!silent) setLoadingList(false);
      }
    },
    [token]
  );

  const loadDetail = useCallback(
    async (docId: string, silent = false) => {
      if (!silent) setLoadingDetail(true);
      setDetailError(null);
      try {
        const d = await fetchDocumentDetail(token, docId);
        setDetail(d);
      } catch (err) {
        setDetailError(err instanceof Error ? err.message : "Failed to load document details.");
      } finally {
        if (!silent) setLoadingDetail(false);
      }
    },
    [token]
  );

  useEffect(() => {
    void loadList(false);
  }, [loadList]);

  const [fieldLabels, setFieldLabels] = useState<FieldLabels | null>(null);
  useEffect(() => {
    let active = true;
    void fetchFieldLabels(token).then((labels) => {
      if (active) setFieldLabels(labels);
    });
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    if (!selectedDocId) {
      setDetail(null);
      return;
    }
    setEditingTarget(null);
    setReviewNotice(null);
    setVersionMessage(null);
    setExportError(null);
    setShowVersionForm(false);
    void loadDetail(selectedDocId, false);
  }, [selectedDocId, loadDetail]);

  const hasActiveJobs = documents.some((d) => d.status === "queued" || d.status === "processing");
  const selectedIsBusy = detail?.status === "queued" || detail?.status === "processing";

  useEffect(() => {
    if (!selectedIsBusy) {
      processingStartRef.current = null;
      setLiveElapsedMs(null);
      return;
    }
    if (processingStartRef.current === null) {
      processingStartRef.current = performance.now();
    }
    const tick = window.setInterval(() => {
      if (processingStartRef.current !== null) {
        setLiveElapsedMs(Math.round(performance.now() - processingStartRef.current));
      }
    }, 100);
    return () => window.clearInterval(tick);
  }, [selectedIsBusy, selectedDocId]);

  useEffect(() => {
    if (!hasActiveJobs || !autoPollEnabled) return;
    const timer = window.setInterval(() => {
      void loadList(true);
      if (selectedDocId) {
        void loadDetail(selectedDocId, true);
      }
    }, 600);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, autoPollEnabled, selectedDocId, loadList, loadDetail]);

  const filteredDocuments = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return documents.filter((doc) => {
      if (statusFilter === "review" && doc.status !== "needs_review") return false;
      if (statusFilter === "ready" && doc.status !== "ready") return false;
      if (q && !doc.filename.toLowerCase().includes(q) && !doc.doc_type.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [documents, statusFilter, searchQuery]);

  const reviewDocsCount = useMemo(
    () => documents.filter((d) => d.status === "needs_review").length,
    [documents]
  );

  const avgProcessingMs = useMemo(() => {
    const timed = documents.filter((d) => typeof d.processing_ms === "number" && d.processing_ms > 0);
    if (timed.length === 0) return null;
    const sum = timed.reduce((acc, d) => acc + (d.processing_ms ?? 0), 0);
    return sum / timed.length;
  }, [documents]);

  async function processUploadedFiles(files: File[]) {
    if (files.length === 0 || uploading) return;
    const queueFiles = uploadMode === "single" ? files.slice(0, 1) : files;

    setUploading(true);
    setResultTab("extracted");
    processingStartRef.current = performance.now();
    setLiveElapsedMs(0);
    setUploadProgress(
      queueFiles.map((f) => ({
        name: f.name,
        sizeKb: Math.max(1, Math.round(f.size / 1024)),
        state: "waiting",
        detail: "Waiting in queue",
      }))
    );

    let lastCreatedId: string | null = null;
    if (uploadMode === "batch" && queueFiles.length > 1) {
      const batchSize = 3;
      for (let start = 0; start < queueFiles.length; start += batchSize) {
        const wave = queueFiles.slice(start, start + batchSize);
        await Promise.all(
          wave.map(async (file, offset) => {
            const idx = start + offset;
            setUploadProgress((prev) =>
              prev.map((item, j) => (j === idx ? { ...item, state: "uploading", detail: "Sending to batch queue..." } : item))
            );
            try {
              const res = await uploadDocumentFile(token, file, markAsDemo);
              lastCreatedId = res.document_id;
              setUploadProgress((prev) =>
                prev.map((item, j) =>
                  j === idx
                    ? {
                        ...item,
                        state: "queued",
                        detail: `${res.page_count} ${res.page_count === 1 ? "page" : "pages"} · ${statusLabel(res.status)}`,
                      }
                    : item
                )
              );
            } catch (err) {
              const msg = err instanceof Error ? err.message : "Upload failed";
              setUploadProgress((prev) =>
                prev.map((item, j) => (j === idx ? { ...item, state: "error", detail: msg } : item))
              );
            }
          })
        );
      }
    } else {
      for (let i = 0; i < queueFiles.length; i += 1) {
        const file = queueFiles[i];
        setUploadProgress((prev) =>
          prev.map((item, idx) => (idx === i ? { ...item, state: "uploading", detail: "Uploading & processing..." } : item))
        );
        try {
          const res = await uploadDocumentFile(token, file, markAsDemo);
          lastCreatedId = res.document_id;
          setUploadProgress((prev) =>
            prev.map((item, idx) =>
              idx === i
                ? {
                    ...item,
                    state: "queued",
                    detail: `${res.page_count} ${res.page_count === 1 ? "page" : "pages"} · ${statusLabel(res.status)}`,
                  }
                : item
            )
          );
        } catch (err) {
          const msg = err instanceof Error ? err.message : "Upload failed";
          setUploadProgress((prev) =>
            prev.map((item, idx) => (idx === i ? { ...item, state: "error", detail: msg } : item))
          );
        }
      }
    }

    setUploading(false);
    const fileInput = document.getElementById("batch-upload-files") as HTMLInputElement | null;
    if (fileInput) fileInput.value = "";
    await loadList(false);
    if (lastCreatedId) {
      setSelectedDocId(lastCreatedId);
      void loadDetail(lastCreatedId, false);
    }
  }

  async function handleExport(format: "json" | "csv") {
    if (!detail || exportBusy) return;
    setExportBusy(format);
    setExportError(null);
    try {
      await downloadDocumentExport(token, detail.document_id, detail.filename, format, detail.active_version_id??undefined);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : `Failed to download ${format.toUpperCase()} export.`);
    } finally {
      setExportBusy(null);
    }
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragActive(false);
    if (!canUpload) return;
    const dropped = Array.from(e.dataTransfer.files || []);
    if (dropped.length > 0) {
      void processUploadedFiles(dropped);
    }
  }

  async function handleReplaceVersion(e: FormEvent) {
    e.preventDefault();
    if (!detail || !versionFile) return;
    setVersionBusy(true);
    setVersionMessage(null);
    try {
      const res = await replaceDocumentVersion(token, detail.document_id, versionFile);
      setVersionMessage(`Version v${res.version_num} queued for processing.`);
      setVersionFile(null);
      setShowVersionForm(false);
      await loadList(true);
      await loadDetail(detail.document_id, false);
    } catch (err) {
      setVersionMessage(err instanceof Error ? err.message : "Failed to upload replacement version.");
    } finally {
      setVersionBusy(false);
    }
  }

  async function handleSaveReview(e: FormEvent) {
    e.preventDefault();
    if (!detail || !editingTarget) return;
    setReviewBusy(true);
    setReviewNotice(null);
    try {
      await submitReviewPatch(token, detail.document_id, {
        target_type: editingTarget.targetType,
        target_id: editingTarget.targetId,
        new_value: editingTarget.value,
        reason: reviewReason,
        is_audit_sample: isAuditSample,
      });
      setReviewNotice(`${editingTarget.label} saved to the audit trail.`);
      setReviewCount((n) => n + 1);
      setShowQuality(true);
      setEditingTarget(null);
      setIsAuditSample(false);
      await loadList(true);
      await loadDetail(detail.document_id, false);
    } catch (err) {
      setReviewNotice(err instanceof Error ? err.message : "Failed to save review.");
    } finally {
      setReviewBusy(false);
    }
  }

  const fieldsNeedingReview: ExtractedFieldItem[] = (detail?.fields || []).filter((f) => f.status === "perlu_verifikasi");
  const kkNeedingReview: KKMemberItem[] = (detail?.kk_members || []).filter((m) => m.status === "perlu_verifikasi" || !m.row_valid);
  const activeSchemaVersion = detail?.fields.find((f) => f.schema_version)?.schema_version ?? null;
  const avgSpeed = formatDurationParts(avgProcessingMs);
  const readyDocsCount = documents.filter((d) => d.status === "ready").length;

  return (
    <div>
      {/* Compact Dashboard Header */}
      <div className="workbench-bar">
        <div className="workbench-heading-group">
          <h1 className="page-title">Ekstraksi dokumen</h1>
          <span className="workbench-count mono-num">
            {documents.length} berkas
            {readyDocsCount > 0 ? ` · ${readyDocsCount} siap` : ""}
            {reviewDocsCount > 0 ? ` · ${reviewDocsCount} perlu tinjauan` : ""}
            {avgProcessingMs !== null ? ` · rata-rata ${avgSpeed.seconds} (${avgSpeed.msText})` : ""}
          </span>
        </div>

        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
          <button
            type="button"
            className="btn"
            aria-expanded={showQuality}
            onClick={() => setShowQuality((v) => !v)}
          >
            {showQuality ? "Tutup pengukuran" : "Lihat ketepatan"}
          </button>

          {hasActiveJobs && (
            <button
              type="button"
              className="btn"
              aria-pressed={autoPollEnabled}
              onClick={() => setAutoPollEnabled((v) => !v)}
            >
              {autoPollEnabled ? "Jeda pembaruan" : "Lanjutkan pembaruan"}
            </button>
          )}

          <button type="button" className="btn" onClick={() => void loadList(false)}>
            Perbarui
          </button>

          {canUpload && (
            <>
              <input
                id="batch-upload-files"
                type="file"
                multiple={uploadMode === "batch"}
                accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx,application/pdf,image/png,image/jpeg"
                className="visually-hidden-input"
                onChange={(e) => {
                  const picked = Array.from(e.target.files || []);
                  if (picked.length > 0) {
                    void processUploadedFiles(picked);
                  }
                }}
              />
              <label htmlFor="batch-upload-files" className="btn btn-primary file-trigger-label">
                {uploading ? "Processing..." : uploadMode === "batch" ? "+ Unggah banyak berkas" : "+ Unggah dokumen"}
              </label>
            </>
          )}
        </div>
      </div>

      {/* Recent Upload Progress Tray */}
      {canUpload && uploadProgress.length > 0 && (
        <section className="upload-tray" aria-label="Upload status">
          <div className="table-scroll" aria-live="polite">
            <table className="data-table">
              <thead>
                <tr>
                  <th>File</th>
                  <th className="num-right">Size</th>
                  <th>Status</th>
                  <th>Details</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {uploadProgress.map((item, idx) => (
                  <tr key={`${item.name}-${idx}`}>
                    <td>{item.name}</td>
                    <td className="num-right">{item.sizeKb} KB</td>
                    <td>
                      <span
                        className={
                          item.state === "queued"
                            ? "badge badge-ready"
                            : item.state === "error"
                              ? "badge badge-danger"
                              : "badge badge-review"
                        }
                      >
                        {item.state === "queued" ? "Queued" : item.state === "error" ? "Failed" : "Uploading"}
                      </span>
                    </td>
                    <td>{item.detail}</td>
                    <td className="num-right">
                      {idx === 0 && !uploading && (
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setUploadProgress([])}>
                          Dismiss
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {showQuality && (
        <QualityPanel
          token={token}
          refreshKey={documents.length + reviewCount}
          certificateTypes={fieldLabels?.certificateTypes ?? {}}
        />
      )}

      <LessonsPanel token={token} canForget={canReview} refreshKey={lessonsVersion + reviewCount} certificateTypes={fieldLabels?.certificateTypes ?? {}} />

      {/* Two-Pane Split Dashboard: Upload & File List (Left) | Live Extracted Output & Speed (Right) */}
      <div className="split-documents">
        {/* Left Rail: Instant Dropzone + Document Ledger */}
        <section className="panel-flush" aria-label="Upload and document list">
          {canUpload && (
            <div
              className={dragActive ? "upload-dropzone upload-dropzone-active" : "upload-dropzone"}
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
            >
              <div className="upload-dropzone-copy">
                <strong>Upload a document to read right away</strong>
                <span>KTP, KK, NPWP, sertifikat, faktur, surat, atau dokumen lain dalam format PDF, PNG, JPG, DOCX, XLSX.</span>
              </div>
              <div className="upload-mode-bar">
                <div className="segmented-group" role="group" aria-label="Document upload mode">
                  <button
                    type="button"
                    className="segmented-btn"
                    aria-pressed={uploadMode === "single"}
                    onClick={() => setUploadMode("single")}
                  >
                    Single (Counter)
                  </button>
                  <button
                    type="button"
                    className="segmented-btn"
                    aria-pressed={uploadMode === "batch"}
                    onClick={() => setUploadMode("batch")}
                  >
                    Batch (Queue)
                  </button>
                </div>
              </div>
              <p className="upload-mode-caption">
                {uploadMode === "single"
                  ? "Pilih satu berkas untuk langsung diperiksa."
                  : "Pilih beberapa berkas untuk diproses dalam antrean lokal."}
              </p>
              <div className="upload-dropzone-actions">
                <label htmlFor="batch-upload-files" className="btn btn-primary btn-sm file-trigger-label">
                  {uploading ? "Uploading..." : uploadMode === "batch" ? "Pilih beberapa berkas" : "Pilih satu berkas"}
                </label>
                <label htmlFor="mark-demo-checkbox" className="upload-demo-check">
                  <input
                    id="mark-demo-checkbox"
                    type="checkbox"
                    checked={markAsDemo}
                    onChange={(e) => setMarkAsDemo(e.target.checked)}
                  />
                  Mark as demo data
                </label>
              </div>
            </div>
          )}
          <div className="doc-list-toolbar">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <div className="segmented-group" role="group" aria-label="Filter documents by status">
                <button
                  type="button"
                  className="segmented-btn"
                  aria-pressed={statusFilter === "all"}
                  onClick={() => setStatusFilter("all")}
                >
                  All ({documents.length})
                </button>
                <button
                  type="button"
                  className="segmented-btn"
                  aria-pressed={statusFilter === "review"}
                  onClick={() => setStatusFilter("review")}
                >
                  Needs review ({reviewDocsCount})
                </button>
                <button
                  type="button"
                  className="segmented-btn"
                  aria-pressed={statusFilter === "ready"}
                  onClick={() => setStatusFilter("ready")}
                >
                  Ready ({documents.filter((d) => d.status === "ready").length})
                </button>
              </div>
            </div>

            <label htmlFor="doc-search-input" className="visually-hidden">
              Cari nama berkas
            </label>
            <input
              id="doc-search-input"
              type="search"
              placeholder="Cari nama berkas..."
              className="field-input field-input-compact"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>

          {loadingList && (
            <div style={{ padding: "16px" }} role="status">
              Loading document list...
            </div>
          )}

          {listError && (
            <div className="state-box state-error" style={{ margin: "12px" }} role="alert">
              {listError}
            </div>
          )}

          {!loadingList && !listError && filteredDocuments.length === 0 && (
            <div style={{ padding: "20px 16px", fontSize: "0.86rem", color: "var(--text-secondary)" }}>
              {documents.length === 0
                ? "Belum ada berkas. Pilih Unggah dokumen untuk mulai."
                : "Tidak ada berkas yang cocok dengan filter."}
            </div>
          )}

          {!loadingList && filteredDocuments.length > 0 && (
            <div className="doc-ledger-scroll">
              {filteredDocuments.map((doc) => {
                const isSelected = doc.document_id === selectedDocId;
                return (
                  <button
                    key={doc.document_id}
                    type="button"
                    className="doc-row-btn"
                    aria-pressed={isSelected}
                    onClick={() => setSelectedDocId(doc.document_id)}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px", width: "100%" }}>
                      <span className="doc-row-title">
                        {doc.filename}{" "}
                        <span className="mono-num" style={{ fontWeight: 400, color: "var(--text-secondary)", fontSize: "0.78rem" }}>
                          v{doc.version}
                        </span>
                      </span>
                      <span className={statusBadgeClass(doc.status)}>{statusLabel(doc.status)}</span>
                    </div>

                    <div className="doc-row-sub">
                      <span>{docTypeLabel(doc.doc_type)}</span>
                      <span>·</span>
                      <span className="mono-num">{doc.page_count} {doc.page_count === 1 ? "pg" : "pgs"}</span>
                      {typeof doc.processing_ms === "number" && doc.processing_ms > 0 && (
                        <>
                          <span>·</span>
                          <span className="mono-num doc-row-speed">
                            {formatDurationParts(doc.processing_ms).short} ({Math.round(doc.processing_ms)} ms)
                          </span>
                        </>
                      )}
                      {doc.is_demo_data && <span className="badge badge-demo">DEMO</span>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Right Pane: Document Inspector Sheet */}
        <section className="panel" aria-label="Selected document details">
          {loadingDetail && (
            <div className="state-box" role="status">
              Loading document details...
            </div>
          )}

          {detailError && (
            <div className="state-box state-error" role="alert">
              {detailError}
            </div>
          )}

          {!loadingDetail && !detailError && !detail && (
            <div className="state-box">Pilih berkas di sebelah kiri untuk memeriksa nilai dan halaman sumber.</div>
          )}

          {!loadingDetail && detail && (
            <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
              {/* Sheet Header */}
              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "12px", flexWrap: "wrap" }}>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                    <h2 style={{ margin: 0, fontFamily: "var(--font-serif)", fontSize: "1.2rem" }}>{detail.filename}</h2>
                    <span className="mono-num" style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                      v{detail.version}
                    </span>
                    <span className={statusBadgeClass(detail.status)}>{statusLabel(detail.status)}</span>
                    {detail.is_demo_data && <span className="badge badge-demo">DEMO DATA</span>}
                  </div>

                  <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={exportBusy !== null || detail.status!=="ready"}
                      onClick={() => void handleExport("json")}
                    >
                      {exportBusy === "json" ? "Mengunduh..." : "Unduh JSON"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={exportBusy !== null || detail.status!=="ready"}
                      onClick={() => void handleExport("csv")}
                    >
                      {exportBusy === "csv" ? "Mengunduh..." : "Unduh CSV"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() =>
                        setEvidenceTarget({
                          documentId: detail.document_id,
                          filename: detail.filename,
                          pageNum: 1,
                          version: detail.version,
                        })
                      }
                    >
                      View Page 1
                    </button>
                    {canUpload && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        aria-expanded={showVersionForm}
                        onClick={() => setShowVersionForm((v) => !v)}
                      >
                        Replace Version
                      </button>
                    )}
                  </div>
                </div>

                {exportError && (
                  <div className="state-box state-error" role="alert" style={{ marginTop: "10px" }}>
                    {exportError}
                  </div>
                )}

                {/* Speed & OCR Engine Banner */}
                <SpeedSummaryBar detail={detail} liveElapsedMs={liveElapsedMs} />

                {/* Clean 4-item Metadata Strip */}
                <div className="meta-strip">
                  <div className="meta-item">
                    <span className="meta-label">Type</span>
                    <span className="meta-value">{docTypeLabel(detail.doc_type)}</span>
                  </div>
                  <div className="meta-item">
                    <span className="meta-label">Access</span>
                    <span className="meta-value">{SENSITIVITY_HUMAN[detail.sensitivity] ?? detail.sensitivity}</span>
                  </div>
                  <div className="meta-item">
                    <span className="meta-label">Pages</span>
                    <span className="meta-value">
                      {detail.page_count} {detail.page_count === 1 ? "page" : "pages"}
                      {detail.ocr_pages_count > 0 ? ", read from scan (OCR)" : ", digital text"}
                    </span>
                  </div>
                  <div className="meta-item">
                    <span className="meta-label">Stage</span>
                    <span className="meta-value">
                      {stageLabel(detail.status, detail.processed_pages_count, detail.page_count, detail.error_message)}
                    </span>
                  </div>
                </div>

                {/* Result View Switcher */}
                <div className="segmented-group" role="tablist" aria-label="Extraction result view">
                  <button
                    type="button"
                    role="tab"
                    className="segmented-btn"
                    aria-selected={resultTab === "extracted"}
                    aria-pressed={resultTab === "extracted"}
                    onClick={() => setResultTab("extracted")}
                  >
                    Hasil ekstraksi
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className="segmented-btn"
                    aria-selected={resultTab === "text"}
                    aria-pressed={resultTab === "text"}
                    onClick={() => setResultTab("text")}
                  >
                    Teks lengkap ({detail.pages.length})
                  </button>
                  <button
                    type="button"
                    role="tab"
                    className="segmented-btn"
                    aria-selected={resultTab === "json"}
                    aria-pressed={resultTab === "json"}
                    onClick={() => setResultTab("json")}
                  >
                    JSON dan data teknis
                  </button>
                </div>

                {detail.error_message && (
                  <div className="state-box state-error" role="alert">
                    <strong>Processing error:</strong> {detail.error_message}
                  </div>
                )}
              </div>

              {detail.active_version_id && <AgentProcessing token={token} user={user}
                documentId={detail.document_id} versionId={detail.active_version_id} />}

              {/* Optional Replace Version Drawer */}
              {canUpload && showVersionForm && (
                <form onSubmit={(e) => void handleReplaceVersion(e)} className="panel-subtle">
                  <div className="section-header-inline">
                    <strong style={{ fontSize: "0.88rem" }}>Upload Replacement Version (v{detail.version + 1})</strong>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowVersionForm(false)}>
                      Close
                    </button>
                  </div>
                  <div style={{ display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
                    <input
                      id="replace-version-file"
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                      className="field-input field-input-compact"
                      style={{ flex: "1 1 240px" }}
                      onChange={(e) => setVersionFile(e.target.files?.[0] || null)}
                    />
                    <button type="submit" className="btn btn-primary btn-sm" disabled={!versionFile || versionBusy}>
                      {versionBusy ? "Uploading..." : "Save New Version"}
                    </button>
                  </div>
                </form>
              )}

              {versionMessage && (
                <div className="state-box" role="status">
                  {versionMessage}
                </div>
              )}

              {(fieldsNeedingReview.length > 0 || kkNeedingReview.length > 0) && (
                <div className="state-box state-attention">
                  <strong>Officer review required:</strong> {fieldsNeedingReview.length} {fieldsNeedingReview.length === 1 ? "value" : "values"}
                  {kkNeedingReview.length > 0 ? ` and ${kkNeedingReview.length} family member rows` : ""} need verification. Compare with the source image before approving.
                </div>
              )}

              {reviewNotice && (
                <div className="state-box" role="status">
                  {reviewNotice}
                </div>
              )}

              {/* Inline Review Editor */}
              {editingTarget && canReview && (
                <form onSubmit={(e) => void handleSaveReview(e)} className="panel-subtle" style={{ border: "1px solid var(--primary)" }}>
                  <div className="section-header-inline">
                    <strong style={{ fontSize: "0.9rem" }}>Review Value: {editingTarget.label}</strong>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "10px" }}>
                    <div className="field-group">
                      <label htmlFor="review-new-value" className="field-label">
                        Nilai terverifikasi
                      </label>
                      <input
                        id="review-new-value"
                        type="text"
                        className="field-input field-input-compact"
                        value={editingTarget.value}
                        onChange={(e) => setEditingTarget({ ...editingTarget, value: e.target.value })}
                        required
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor="review-reason" className="field-label">
                        Audit note
                      </label>
                      <input
                        id="review-reason"
                        type="text"
                        className="field-input field-input-compact"
                        value={reviewReason}
                        onChange={(e) => setReviewReason(e.target.value)}
                        required
                      />
                    </div>
                  </div>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "12px", flexWrap: "wrap", marginTop: "10px" }}>
                    <label
                      htmlFor="review-audit-sample"
                      style={{ display: "inline-flex", alignItems: "center", gap: "6px", fontSize: "0.81rem" }}
                    >
                      <input
                        id="review-audit-sample"
                        type="checkbox"
                        checked={isAuditSample}
                        onChange={(e) => setIsAuditSample(e.target.checked)}
                        style={{ width: "15px", height: "15px" }}
                      />
                      Tandai sebagai sampel audit acak
                    </label>
                    <div style={{ display: "flex", gap: "6px" }}>
                      <button type="submit" className="btn btn-primary btn-sm" disabled={reviewBusy}>
                        {reviewBusy ? "Menyimpan..." : "Simpan"}
                      </button>
                      <button type="button" className="btn btn-sm" onClick={() => setEditingTarget(null)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                </form>
              )}

              {resultTab === "extracted" && (
                <>
                  {/* Structured Fields Table */}
                  {(detail.fields.length > 0 || (detail.kk_members.length === 0 && (detail.generic_pairs?.length ?? 0) === 0)) && (
                    <div>
                      <div className="section-header-inline">
                        <h3 className="panel-title" style={{ margin: 0 }}>
                          Nilai terstruktur ({detail.fields.length})
                        </h3>
                        {activeSchemaVersion && <span className="section-caption mono-num">Schema {activeSchemaVersion}</span>}
                        {canReview && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => setTeachTarget({ documentId: detail.document_id, filename: detail.filename, pageCount: detail.page_count, pageNum: 1 })}
                          >
                            Tambah kolom dari halaman
                          </button>
                        )}
                      </div>

                      <FieldsTable
                        fields={detail.fields}
                        labels={fieldLabels}
                        canReview={canReview}
                        onEvidence={(f) =>
                          setEvidenceTarget({ documentId: detail.document_id, filename: detail.filename, pageNum: f.page_num, evidenceId: f.id, version: detail.version })
                        }
                        onEdit={(f, label) => setEditingTarget({ targetType: "field", targetId: f.id, label, value: f.field_value || "" })}
                        onTeach={(f, label) =>
                          setTeachTarget({
                            documentId: detail.document_id,
                            filename: detail.filename,
                            pageCount: detail.page_count,
                            pageNum: f.page_num,
                            field: { id: f.id, name: f.field_name, label },
                          })
                        }
                      />
                    </div>
                  )}

                  {/* KK Members Table */}
                  {detail.kk_members.length > 0 && (
                    <div>
                      <div className="section-header-inline">
                        <h3 className="panel-title" style={{ margin: 0 }}>
                          Family Card (KK) Members ({detail.kk_members.length} rows)
                        </h3>
                      </div>
                      <div className="table-scroll">
                        <table className="data-table">
                          <thead>
                            <tr>
                              <th>#</th>
                              <th>Full Name</th>
                              <th>NIK</th>
                              <th>Birth</th>
                              <th>Status</th>
                              <th className="num-right">Actions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {detail.kk_members.map((m) => (
                              <tr key={m.id}>
                                <td className="mono-num">{m.row_index}</td>
                                <td style={{ fontWeight: 600 }}>{m.nama_lengkap || "-"}</td>
                                <td className="mono-num">{m.nik || "-"}</td>
                                <td>
                                  {m.tempat_lahir || "-"}, {m.tanggal_lahir || "-"}
                                </td>
                                <td>
                                  <span className={statusBadgeClass(m.status)}>{statusLabel(m.status)}</span>
                                </td>
                                <td className="num-right">
                                  <div className="table-actions" style={{ justifyContent: "flex-end" }}>
                                    <button
                                      type="button"
                                      className="btn btn-sm"
                                      onClick={() =>
                                        setEvidenceTarget({
                                          documentId: detail.document_id,
                                          filename: detail.filename,
                                          pageNum: m.page_num,
                                          evidenceId: m.id,
                                          version: detail.version,
                                        })
                                      }
                                    >
                                      Evidence
                                    </button>
                                    {canReview && (
                                      <button
                                        type="button"
                                        className="btn btn-sm"
                                        onClick={() =>
                                          setEditingTarget({
                                            targetType: "kk_member",
                                            targetId: m.id,
                                            label: `KK Row #${m.row_index}`,
                                            value: m.nik || "",
                                          })
                                        }
                                      >
                                        Correct NIK
                                      </button>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}

                  {/* Auto-detected generic key-value pairs for unstructured documents */}
                  {(detail.generic_pairs?.length ?? 0) > 0 && (
                    <GenericPairsSection pairs={detail.generic_pairs ?? []} />
                  )}

                  {/* Auto-detected tables from OCR word layout */}
                  {(detail.detected_tables?.length ?? 0) > 0 && (
                    <DetectedTablesSection tables={detail.detected_tables ?? []} />
                  )}

                  {/* For general/unstructured documents, show read text directly in the main view */}
                  {detail.fields.length === 0 && detail.kk_members.length === 0 && (
                    <ExtractedTextViewer pages={detail.pages} compact />
                  )}
                </>
              )}

              {resultTab === "text" && <ExtractedTextViewer pages={detail.pages} />}

              {resultTab === "json" && (
                <>
                  <StructuredJsonPanel detail={detail} />

                  {detail.pages.length > 0 && (
                    <div className="table-scroll">
                      <table className="data-table">
                        <thead>
                          <tr>
                            <th>Pg.</th>
                            <th>Extraction Method</th>
                            <th>Page Type</th>
                            <th>Status</th>
                            <th className="num-right">Words</th>
                            <th className="num-right">Duration</th>
                            <th className="num-right">Preview</th>
                          </tr>
                        </thead>
                        <tbody>
                          {detail.pages.map((p) => (
                            <tr key={p.page_num}>
                              <td className="mono-num">{p.page_num}</td>
                              <td className="mono-num">{p.extraction_method || "pending"}</td>
                              <td>{docTypeLabel(p.page_doc_type ?? "") || "-"}</td>
                              <td>{statusLabel(p.status)}</td>
                              <td className="num-right mono-num">{p.word_count ?? "-"}</td>
                              <td className="num-right mono-num">
                                {p.processing_ms !== null
                                  ? `${formatDurationParts(p.processing_ms).seconds} (${Math.round(p.processing_ms)} ms)`
                                  : "-"}
                              </td>
                              <td className="num-right">
                                <button
                                  type="button"
                                  className="btn btn-sm"
                                  onClick={() =>
                                    setEvidenceTarget({
                                      documentId: detail.document_id,
                                      filename: detail.filename,
                                      pageNum: p.page_num,
                                      version: detail.version,
                                    })
                                  }
                                >
                                  Page {p.page_num}
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </section>
      </div>

      <EvidenceModal token={token} target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
      <TeachRegionModal
        token={token}
        target={teachTarget}
        onClose={() => setTeachTarget(null)}
        onSaved={(message) => {
          setReviewNotice(message);
          setLessonsVersion((v) => v + 1);
          if (detail) void loadDetail(detail.document_id, false);
          void loadList();
        }}
      />
    </div>
  );
}
