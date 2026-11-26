import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  DocumentDetail,
  DocumentSummary,
  ExtractedFieldItem,
  KKMemberItem,
  UserProfile,
  fetchDocumentDetail,
  fetchDocuments,
  replaceDocumentVersion,
  submitReviewPatch,
  uploadDocumentFile,
} from "../api/client";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";

interface Props {
  token: string;
  user: UserProfile;
}

interface UploadItemProgress {
  name: string;
  sizeKb: number;
  state: "waiting" | "uploading" | "queued" | "error";
  detail: string;
}

function statusBadgeClass(status: string): string {
  if (status === "ready" || status === "terverifikasi") return "badge badge-ready";
  if (status === "perlu_verifikasi") return "badge badge-review";
  if (status === "failed") return "badge badge-danger";
  return "badge badge-neutral";
}

function statusLabel(status: string): string {
  switch (status) {
    case "ready":
      return "Siap";
    case "perlu_verifikasi":
      return "Perlu Review";
    case "terverifikasi":
      return "Terverifikasi";
    case "processing":
      return "Sedang Diproses";
    case "queued":
      return "Dalam Antrean";
    case "failed":
      return "Gagal";
    default:
      return status;
  }
}

export function DocumentsPage({ token, user }: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState<string | null>(null);
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [markAsDemo, setMarkAsDemo] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<UploadItemProgress[]>([]);
  const [autoPollEnabled, setAutoPollEnabled] = useState(true);

  const [versionFile, setVersionFile] = useState<File | null>(null);
  const [versionBusy, setVersionBusy] = useState(false);
  const [versionMessage, setVersionMessage] = useState<string | null>(null);

  const [editingTarget, setEditingTarget] = useState<{
    targetType: "field" | "kk_member";
    targetId: string;
    label: string;
    value: string;
  } | null>(null);
  const [reviewReason, setReviewReason] = useState("Verifikasi manual petugas terhadap dokumen sumber");
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewNotice, setReviewNotice] = useState<string | null>(null);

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
        setListError(err instanceof Error ? err.message : "Gagal memuat daftar dokumen.");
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
        setDetailError(err instanceof Error ? err.message : "Gagal memuat rincian dokumen.");
      } finally {
        if (!silent) setLoadingDetail(false);
      }
    },
    [token]
  );

  useEffect(() => {
    void loadList(false);
  }, [loadList]);

  useEffect(() => {
    if (!selectedDocId) {
      setDetail(null);
      return;
    }
    void loadDetail(selectedDocId, false);
  }, [selectedDocId, loadDetail]);

  const hasActiveJobs = documents.some((d) => d.status === "queued" || d.status === "processing");

  useEffect(() => {
    if (!hasActiveJobs || !autoPollEnabled) return;
    const timer = window.setInterval(() => {
      void loadList(true);
      if (selectedDocId) {
        void loadDetail(selectedDocId, true);
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, autoPollEnabled, selectedDocId, loadList, loadDetail]);

  async function handleBatchUpload(e: FormEvent) {
    e.preventDefault();
    if (selectedFiles.length === 0) {
      setUploadProgress([
        {
          name: "Belum ada berkas",
          sizeKb: 0,
          state: "error",
          detail: "Pilih minimal satu berkas PDF, PNG, JPEG, DOCX, atau XLSX sebelum mengunggah.",
        },
      ]);
      return;
    }

    setUploading(true);
    const initial: UploadItemProgress[] = selectedFiles.map((f) => ({
      name: f.name,
      sizeKb: Math.max(1, Math.round(f.size / 1024)),
      state: "waiting",
      detail: "Menunggu giliran unggah",
    }));
    setUploadProgress(initial);

    let lastCreatedId: string | null = null;
    for (let i = 0; i < selectedFiles.length; i += 1) {
      const file = selectedFiles[i];
      setUploadProgress((prev) =>
        prev.map((item, idx) => (idx === i ? { ...item, state: "uploading", detail: "Mengunggah dan validasi struktur..." } : item))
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
                  detail: `Masuk antrean (${res.page_count} halaman terdeteksi, status: ${res.status})`,
                }
              : item
          )
        );
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Gagal mengunggah berkas";
        setUploadProgress((prev) =>
          prev.map((item, idx) => (idx === i ? { ...item, state: "error", detail: msg } : item))
        );
      }
    }

    setUploading(false);
    setSelectedFiles([]);
    const fileInput = document.getElementById("batch-upload-files") as HTMLInputElement | null;
    if (fileInput) fileInput.value = "";
    await loadList(false);
    if (lastCreatedId) {
      setSelectedDocId(lastCreatedId);
    }
  }

  async function handleReplaceVersion(e: FormEvent) {
    e.preventDefault();
    if (!detail || !versionFile) return;
    setVersionBusy(true);
    setVersionMessage(null);
    try {
      const res = await replaceDocumentVersion(token, detail.document_id, versionFile);
      setVersionMessage(`Versi v${res.version_num} berhasil diunggah dan masuk antrean pemrosesan ulang.`);
      setVersionFile(null);
      const vInput = document.getElementById("replace-version-file") as HTMLInputElement | null;
      if (vInput) vInput.value = "";
      await loadList(true);
      await loadDetail(detail.document_id, false);
    } catch (err) {
      setVersionMessage(err instanceof Error ? err.message : "Gagal mengganti versi dokumen.");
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
      });
      setReviewNotice(`Perubahan pada ${editingTarget.label} berhasil disimpan ke jejak audit.`);
      setEditingTarget(null);
      await loadList(true);
      await loadDetail(detail.document_id, false);
    } catch (err) {
      setReviewNotice(err instanceof Error ? err.message : "Gagal menyimpan review.");
    } finally {
      setReviewBusy(false);
    }
  }

  const fieldsNeedingReview: ExtractedFieldItem[] = (detail?.fields || []).filter((f) => f.status === "perlu_verifikasi");
  const kkNeedingReview: KKMemberItem[] = (detail?.kk_members || []).filter((m) => m.status === "perlu_verifikasi" || !m.row_valid);

  return (
    <div>
      <div className="page-intro">
        <div>
          <h1 className="page-title">Manajemen Dokumen, OCR, dan Verifikasi Bukti</h1>
          <p className="page-lead">
            Unggah batch berkas PDF, PNG, JPEG, DOCX, atau XLSX ke antrean pemrosesan lokal, pantau tahapan ekstraksi dan OCR per
            halaman, serta periksa field yang memerlukan verifikasi terhadap crop sumber.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center" }}>
          <button type="button" className="btn" onClick={() => void loadList(false)}>
            Segarkan Daftar
          </button>
          {hasActiveJobs && (
            <button
              type="button"
              className="btn"
              aria-pressed={autoPollEnabled}
              onClick={() => setAutoPollEnabled((v) => !v)}
            >
              {autoPollEnabled ? "Jeda Pembaruan Otomatis" : "Lanjutkan Pembaruan Otomatis"}
            </button>
          )}
        </div>
      </div>

      {canUpload && (
        <section className="panel" aria-labelledby="upload-heading" style={{ marginBottom: "20px" }}>
          <h2 id="upload-heading" className="panel-title">
            Unggah Batch Dokumen Baru (PDF, PNG, JPEG, DOCX, XLSX)
          </h2>
          <form onSubmit={(e) => void handleBatchUpload(e)}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "14px", alignItems: "end" }}>
              <div className="field-group">
                <label htmlFor="batch-upload-files" className="field-label">
                  Pilih satu atau beberapa berkas dokumen (maks. 20 berkas per batch)
                </label>
                <input
                  id="batch-upload-files"
                  type="file"
                  multiple
                  accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx,application/pdf,image/png,image/jpeg"
                  className="field-input"
                  onChange={(e) => setSelectedFiles(Array.from(e.target.files || []))}
                />
              </div>

              <div className="field-group">
                <label
                  htmlFor="mark-demo-checkbox"
                  style={{ display: "flex", alignItems: "center", gap: "8px", minHeight: "44px", fontWeight: 600, fontSize: "0.875rem" }}
                >
                  <input
                    id="mark-demo-checkbox"
                    type="checkbox"
                    checked={markAsDemo}
                    onChange={(e) => setMarkAsDemo(e.target.checked)}
                    style={{ width: "18px", height: "18px" }}
                  />
                  Tandai berkas sintetis ini sebagai DATA DEMO
                </label>
              </div>

              <div>
                <button type="submit" className="btn btn-primary" disabled={uploading}>
                  {uploading ? "Mengunggah Batch..." : "Unggah Batch ke Antrean"}
                </button>
              </div>
            </div>
          </form>

          {uploadProgress.length > 0 && (
            <div style={{ marginTop: "14px" }} aria-live="polite">
              <h3 style={{ margin: "0 0 8px", fontSize: "0.92rem" }}>Progres Unggah per Berkas</h3>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Nama Berkas</th>
                      <th>Ukuran</th>
                      <th>Status</th>
                      <th>Keterangan</th>
                    </tr>
                  </thead>
                  <tbody>
                    {uploadProgress.map((item, idx) => (
                      <tr key={`${item.name}-${idx}`}>
                        <td>{item.name}</td>
                        <td className="mono-num">{item.sizeKb > 0 ? `${item.sizeKb} KB` : "-"}</td>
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
                            {item.state === "queued"
                              ? "Masuk Antrean"
                              : item.state === "uploading"
                                ? "Mengunggah"
                                : item.state === "error"
                                  ? "Gagal"
                                  : "Menunggu"}
                          </span>
                        </td>
                        <td>{item.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </section>
      )}

      <div className="split-documents">
        <section className="panel" aria-labelledby="doc-list-heading">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", marginBottom: "12px" }}>
            <h2 id="doc-list-heading" className="panel-title" style={{ margin: 0 }}>
              Koleksi Dokumen Terotorisasi ({documents.length})
            </h2>
          </div>

          {loadingList && (
            <div className="state-box" role="status">
              Memuat daftar dokumen dan status antrean...
            </div>
          )}

          {listError && (
            <div className="state-box state-error" role="alert">
              <strong>Gagal memuat dokumen:</strong> {listError}
            </div>
          )}

          {!loadingList && !listError && documents.length === 0 && (
            <div className="state-box">
              Belum ada dokumen pada tenant ini. Gunakan formulir unggah batch di atas untuk menambahkan PDF, PNG, JPEG, DOCX, atau XLSX.
            </div>
          )}

          {!loadingList && documents.length > 0 && (
            <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
              {documents.map((doc) => {
                const isSelected = doc.document_id === selectedDocId;
                return (
                  <button
                    key={doc.document_id}
                    type="button"
                    className="doc-row-btn"
                    aria-pressed={isSelected}
                    onClick={() => setSelectedDocId(doc.document_id)}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "8px", width: "100%", flexWrap: "wrap" }}>
                      <strong style={{ fontSize: "0.95rem", wordBreak: "break-word" }}>
                        {doc.filename} <span className="mono-num">(v{doc.version})</span>
                      </strong>
                      <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                        {doc.is_demo_data && <span className="badge badge-demo">DATA DEMO</span>}
                        <span className={statusBadgeClass(doc.status)}>{statusLabel(doc.status)}</span>
                      </div>
                    </div>

                    <div style={{ fontSize: "0.83rem", color: "var(--text-secondary)", display: "flex", gap: "12px", flexWrap: "wrap" }}>
                      <span>Jenis: {doc.doc_type}</span>
                      <span className="mono-num">Halaman: {doc.page_count}</span>
                      <span className="mono-num">Perlu OCR: {doc.ocr_pages_count}</span>
                    </div>

                    <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                      Tahap: <strong>{doc.current_stage}</strong>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="panel" aria-labelledby="doc-detail-heading">
          <h2 id="doc-detail-heading" className="panel-title">
            Rincian Ekstraksi, Status Halaman, dan Review Field
          </h2>

          {loadingDetail && (
            <div className="state-box" role="status">
              Memuat rincian ekstraksi dan daftar halaman dokumen...
            </div>
          )}

          {detailError && (
            <div className="state-box state-error" role="alert">
              <strong>Gagal memuat rincian:</strong> {detailError}
            </div>
          )}

          {!loadingDetail && !detailError && !detail && (
            <div className="state-box">
              Pilih salah satu dokumen di panel kiri untuk melihat progres OCR, hasil ekstraksi field, serta daftar item yang perlu direview.
            </div>
          )}

          {!loadingDetail && detail && (
            <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
              <div className="panel-subtle">
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "10px", flexWrap: "wrap" }}>
                  <div>
                    <h3 style={{ margin: "0 0 4px", fontSize: "1.05rem" }}>
                      {detail.filename} <span className="mono-num">(Versi v{detail.version})</span>
                    </h3>
                    <p style={{ margin: 0, fontSize: "0.86rem", color: "var(--text-secondary)" }}>
                      Tahap aktif: <strong>{detail.current_stage}</strong> | Klasifikasi: <strong>{detail.doc_type}</strong> | Sensitivitas:{" "}
                      <strong>{detail.sensitivity}</strong>
                    </p>
                  </div>
                  <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                    {detail.is_demo_data && <span className="badge badge-demo">DATA DEMO</span>}
                    <span className={statusBadgeClass(detail.status)}>{statusLabel(detail.status)}</span>
                  </div>
                </div>

                <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", marginTop: "12px", fontSize: "0.88rem" }}>
                  <span className="mono-num">Total halaman: {detail.page_count}</span>
                  <span className="mono-num">Halaman OCR: {detail.ocr_pages_count}</span>
                  <span className="mono-num">Halaman selesai: {detail.processed_pages_count}</span>
                </div>

                {detail.error_message && (
                  <div className="state-box state-error" role="alert" style={{ marginTop: "10px" }}>
                    <strong>Pesan kesalahan pemrosesan:</strong> {detail.error_message}
                  </div>
                )}

                <div style={{ marginTop: "12px", display: "flex", gap: "8px", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      setEvidenceTarget({
                        documentId: detail.document_id,
                        filename: detail.filename,
                        pageNum: 1,
                        version: detail.version,
                      })
                    }
                  >
                    Buka Halaman Sumber 1
                  </button>
                </div>
              </div>

              {(fieldsNeedingReview.length > 0 || kkNeedingReview.length > 0) && (
                <div className="state-box" style={{ borderColor: "var(--accent)", backgroundColor: "var(--accent-bg)", color: "var(--accent-fg)" }}>
                  <strong>Perhatian Verifikasi:</strong> Terdapat {fieldsNeedingReview.length} field dan {kkNeedingReview.length} baris anggota KK
                  berstatus <code>perlu_verifikasi</code>. Buka crop sumber untuk memeriksa akurasi karakter sebelum menyetujui nilai.
                </div>
              )}

              {reviewNotice && (
                <div className="state-box" role="status">
                  {reviewNotice}
                </div>
              )}

              {editingTarget && canReview && (
                <form onSubmit={(e) => void handleSaveReview(e)} className="panel-subtle">
                  <h3 style={{ margin: "0 0 10px", fontSize: "0.95rem" }}>Koreksi Manual: {editingTarget.label}</h3>
                  <div style={{ display: "grid", gap: "10px" }}>
                    <div className="field-group">
                      <label htmlFor="review-new-value" className="field-label">
                        Nilai Terverifikasi
                      </label>
                      <input
                        id="review-new-value"
                        type="text"
                        className="field-input"
                        value={editingTarget.value}
                        onChange={(e) => setEditingTarget({ ...editingTarget, value: e.target.value })}
                        required
                      />
                    </div>
                    <div className="field-group">
                      <label htmlFor="review-reason" className="field-label">
                        Alasan Koreksi (Tercatat pada Audit Log)
                      </label>
                      <input
                        id="review-reason"
                        type="text"
                        className="field-input"
                        value={reviewReason}
                        onChange={(e) => setReviewReason(e.target.value)}
                        required
                      />
                    </div>
                    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                      <button type="submit" className="btn btn-primary" disabled={reviewBusy}>
                        {reviewBusy ? "Menyimpan..." : "Simpan Hasil Verifikasi"}
                      </button>
                      <button type="button" className="btn" onClick={() => setEditingTarget(null)}>
                        Batal
                      </button>
                    </div>
                  </div>
                </form>
              )}

              <div>
                <h3 style={{ margin: "0 0 8px", fontSize: "0.98rem" }}>
                  Hasil Ekstraksi Field Terstruktur ({detail.fields.length})
                </h3>
                {detail.fields.length === 0 ? (
                  <div className="state-box">
                    Dokumen ini merupakan dokumen naratif/SOP umum tanpa pasangan field formulir KTP/sertifikat, atau ekstraksi belum selesai.
                  </div>
                ) : (
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Nama Field</th>
                          <th>Nilai</th>
                          <th>Status</th>
                          <th>Keyakinan</th>
                          <th>Tindakan Bukti & Review</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.fields.map((f) => (
                          <tr key={f.id}>
                            <td>
                              <strong>{f.field_name}</strong>
                              <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>Hal. {f.page_num}</div>
                            </td>
                            <td className="mono-num">{f.field_value || "(kosong)"}</td>
                            <td>
                              <span className={statusBadgeClass(f.status)}>{statusLabel(f.status)}</span>
                            </td>
                            <td className="mono-num">{(f.confidence * 100).toFixed(1)}%</td>
                            <td>
                              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  className="btn"
                                  onClick={() =>
                                    setEvidenceTarget({
                                      documentId: detail.document_id,
                                      filename: detail.filename,
                                      pageNum: f.page_num,
                                      evidenceId: f.id,
                                      version: detail.version,
                                    })
                                  }
                                >
                                  Buka Crop
                                </button>
                                {canReview && (
                                  <button
                                    type="button"
                                    className="btn"
                                    onClick={() =>
                                      setEditingTarget({
                                        targetType: "field",
                                        targetId: f.id,
                                        label: `Field ${f.field_name}`,
                                        value: f.field_value || "",
                                      })
                                    }
                                  >
                                    Verifikasi Nilai
                                  </button>
                                )}
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {detail.kk_members.length > 0 && (
                <div>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.98rem" }}>
                    Tabel Anggota Kartu Keluarga ({detail.kk_members.length} Baris)
                  </h3>
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Baris</th>
                          <th>Nama Lengkap</th>
                          <th>NIK</th>
                          <th>Tempat / Tanggal Lahir</th>
                          <th>Status</th>
                          <th>Bukti & Review</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.kk_members.map((m) => (
                          <tr key={m.id}>
                            <td className="mono-num">{m.row_index}</td>
                            <td>{m.nama_lengkap || "-"}</td>
                            <td className="mono-num">{m.nik || "-"}</td>
                            <td>
                              {m.tempat_lahir || "-"}, {m.tanggal_lahir || "-"}
                            </td>
                            <td>
                              <span className={statusBadgeClass(m.status)}>{statusLabel(m.status)}</span>
                            </td>
                            <td>
                              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                                <button
                                  type="button"
                                  className="btn"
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
                                  Buka Bukti
                                </button>
                                {canReview && (
                                  <button
                                    type="button"
                                    className="btn"
                                    onClick={() =>
                                      setEditingTarget({
                                        targetType: "kk_member",
                                        targetId: m.id,
                                        label: `Anggota KK baris ${m.row_index}`,
                                        value: m.nik || "",
                                      })
                                    }
                                  >
                                    Koreksi NIK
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

              <div>
                <h3 style={{ margin: "0 0 8px", fontSize: "0.98rem" }}>Rincian Pemrosesan per Halaman ({detail.pages.length})</h3>
                {detail.pages.length === 0 ? (
                  <div className="state-box">Halaman sedang dijadwalkan pada worker ingest lokal.</div>
                ) : (
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Halaman</th>
                          <th>Metode Ekstraksi</th>
                          <th>Jenis Halaman</th>
                          <th>Status</th>
                          <th>Durasi</th>
                          <th>Pratinjau</th>
                        </tr>
                      </thead>
                      <tbody>
                        {detail.pages.map((p) => (
                          <tr key={p.page_num}>
                            <td className="mono-num">{p.page_num}</td>
                            <td>{p.extraction_method || "menunggu"}</td>
                            <td>{p.page_doc_type || "-"}</td>
                            <td>{statusLabel(p.status)}</td>
                            <td className="mono-num">{p.processing_ms !== null ? `${p.processing_ms} ms` : "-"}</td>
                            <td>
                              <button
                                type="button"
                                className="btn"
                                onClick={() =>
                                  setEvidenceTarget({
                                    documentId: detail.document_id,
                                    filename: detail.filename,
                                    pageNum: p.page_num,
                                    version: detail.version,
                                  })
                                }
                              >
                                Buka Halaman {p.page_num}
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {canUpload && (
                <form onSubmit={(e) => void handleReplaceVersion(e)} className="panel-subtle">
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.95rem" }}>Perbarui Versi Dokumen (Supersede Versi Lama)</h3>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: "10px", alignItems: "end" }}>
                    <div className="field-group">
                      <label htmlFor="replace-version-file" className="field-label">
                        Pilih berkas pengganti untuk {detail.filename}
                      </label>
                      <input
                        id="replace-version-file"
                        type="file"
                        accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                        className="field-input"
                        onChange={(e) => setVersionFile(e.target.files?.[0] || null)}
                      />
                    </div>
                    <div>
                      <button type="submit" className="btn" disabled={versionBusy || !versionFile}>
                        {versionBusy ? "Mengunggah Versi..." : "Simpan Versi Baru"}
                      </button>
                    </div>
                  </div>
                  {versionMessage && (
                    <p style={{ margin: "8px 0 0", fontSize: "0.85rem" }} role="status">
                      {versionMessage}
                    </p>
                  )}
                </form>
              )}
            </div>
          )}
        </section>
      </div>

      <EvidenceModal token={token} target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </div>
  );
}
