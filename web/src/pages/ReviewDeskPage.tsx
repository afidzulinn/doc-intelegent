import { FormEvent, KeyboardEvent, useCallback, useEffect, useState } from "react";
import { PageKey, UserProfile, submitReviewPatch } from "../api/client";
import { ReviewQueueItem, ReviewQueueResponse, fetchReviewQueue } from "../api/ops";
import { ConfidenceMark } from "../components/ConfidenceMark";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";
import { TeachRegionModal, TeachTarget } from "../components/TeachRegionModal";
import { docTypeLabel, formatTimestamp, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
  onNavigate: (page: PageKey) => void;
}

type QueueMode = "flagged" | "spot_check";

interface DraftState {
  value: string;
  reason: string;
  expanded: boolean;
}

export function ReviewDeskPage({ token, user, onNavigate }: Props) {
  const [mode, setMode] = useState<QueueMode>("flagged");
  const [queue, setQueue] = useState<ReviewQueueResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [drafts, setDrafts] = useState<Record<string, DraftState>>({});
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);
  const [teachTarget, setTeachTarget] = useState<TeachTarget | null>(null);

  const canReview = user.permissions.includes("doc:review");

  const loadQueue = useCallback(
    async (targetMode: QueueMode) => {
      setLoading(true);
      setError(null);
      try {
        const res = await fetchReviewQueue(token, targetMode, 30);
        setQueue(res);
        setDrafts((prev) => {
          const next: Record<string, DraftState> = {};
          for (const item of res.items) {
            next[item.target_id] = prev[item.target_id] ?? {
              value: item.field_value ?? "",
              reason:
                targetMode === "spot_check"
                  ? "Koreksi spot check acak sesuai dokumen sumber"
                  : "Sesuai pemeriksaan dokumen sumber",
              expanded: false,
            };
          }
          return next;
        });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Gagal memuat antrean tinjauan petugas.");
      } finally {
        setLoading(false);
      }
    },
    [token]
  );

  useEffect(() => {
    setNotice(null);
    void loadQueue(mode);
  }, [mode, loadQueue]);

  function handleTabKeyDown(e: KeyboardEvent<HTMLButtonElement>) {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      const nextMode: QueueMode = mode === "flagged" ? "spot_check" : "flagged";
      setMode(nextMode);
      const nextBtn = document.getElementById(`review-tab-${nextMode}`);
      nextBtn?.focus();
    }
  }

  function updateDraft(targetId: string, patch: Partial<DraftState>) {
    setDrafts((prev) => ({
      ...prev,
      [targetId]: {
        value: prev[targetId]?.value ?? "",
        reason: prev[targetId]?.reason ?? "Sesuai pemeriksaan dokumen sumber",
        expanded: prev[targetId]?.expanded ?? false,
        ...patch,
      },
    }));
  }

  async function submitItem(item: ReviewQueueItem, newValue: string, reason: string) {
    if (!canReview) return;
    setSubmittingId(item.target_id);
    setNotice(null);
    try {
      await submitReviewPatch(token, item.document_id, {
        target_type: item.target_type,
        target_id: item.target_id,
        new_value: newValue,
        reason: reason.trim() || "Sesuai pemeriksaan dokumen sumber",
        is_audit_sample: mode === "spot_check",
      });
      setNotice({
        tone: "ok",
        text:
          mode === "spot_check"
            ? `Spot check untuk ${item.field_label} (${item.filename}) tersimpan ke Label Store dan Drift Monitor.`
            : `Nilai ${item.field_label} (${item.filename}) disahkan dan dicatat ke jejak audit.`,
      });
      await loadQueue(mode);
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Gagal menyimpan hasil pemeriksaan.",
      });
    } finally {
      setSubmittingId(null);
    }
  }

  function handleFlaggedSubmit(e: FormEvent, item: ReviewQueueItem) {
    e.preventDefault();
    const draft = drafts[item.target_id];
    void submitItem(item, draft?.value ?? item.field_value ?? "", draft?.reason ?? "Sesuai pemeriksaan dokumen sumber");
  }

  const items = queue?.items ?? [];

  return (
    <div className="page-stack">
      <div className="page-intro">
        <div>
          <h1 className="page-title">Meja Tinjauan & Audit Petugas</h1>
          <p className="page-lead">
            Periksa nilai yang ditahan sistem dan lakukan spot check acak pada nilai otomatis untuk menjaga ketepatan serta melatih pembaruan model.
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void loadQueue(mode)} disabled={loading}>
          {loading ? "Menyegarkan..." : "Segarkan Antrean"}
        </button>
      </div>

      {/* Label Store vs Golden Holdout Safeguard Banner */}
      <div className="safeguard-banner" role="region" aria-label="Pengaman Label Store dan Data Emas">
        <div>
          <strong>Pengaman Data Belajar:</strong> Setiap konfirmasi atau koreksi Anda dicatat berversi ke{" "}
          <strong>Label Store</strong> untuk bahan tuning AutoML. Paket uji <strong>Data Emas</strong> tetap terpisah dan tidak tercampur.
        </div>
        {!canReview && (
          <span className="badge badge-review">Mode baca saja (tanpa izin verifikasi)</span>
        )}
      </div>

      {/* Accessible 2-Tab Queue Switcher */}
      <div>
        <div className="tab-list" role="tablist" aria-label="Mode antrean pemeriksaan">
          <button
            id="review-tab-flagged"
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={mode === "flagged"}
            aria-controls="review-panel-list"
            tabIndex={mode === "flagged" ? 0 : -1}
            onClick={() => setMode("flagged")}
            onKeyDown={handleTabKeyDown}
          >
            <span>Perlu Dicek</span>
            <span className="tab-count">{queue?.total_open_flagged ?? 0}</span>
          </button>

          <button
            id="review-tab-spot_check"
            type="button"
            role="tab"
            className="tab-btn"
            aria-selected={mode === "spot_check"}
            aria-controls="review-panel-list"
            tabIndex={mode === "spot_check" ? 0 : -1}
            onClick={() => setMode("spot_check")}
            onKeyDown={handleTabKeyDown}
          >
            <span>Spot Check Acak</span>
            <span className="tab-count">{queue?.total_eligible_spot_check ?? 0}</span>
          </button>
        </div>

        {notice && (
          <div
            className={notice.tone === "error" ? "state-box state-error" : "state-box state-ok"}
            role={notice.tone === "error" ? "alert" : "status"}
            style={{ marginBottom: "14px" }}
          >
            {notice.text}
          </div>
        )}

        <div
          id="review-panel-list"
          role="tabpanel"
          aria-labelledby={`review-tab-${mode}`}
        >
          {loading && !queue && (
            <div className="state-box" role="status">
              Memuat daftar {mode === "flagged" ? "nilai yang perlu dicek petugas" : "sampel spot check acak"}...
            </div>
          )}

          {error && (
            <div className="state-box state-error" role="alert">
              <strong>Gagal memuat antrean.</strong> {error}
              <div className="state-actions">
                <button type="button" className="btn btn-sm" onClick={() => void loadQueue(mode)}>
                  Coba lagi
                </button>
              </div>
            </div>
          )}

          {!loading && !error && items.length === 0 && (
            <div className="state-box">
              <strong>
                {mode === "flagged"
                  ? "Tidak ada nilai yang menunggu pengecekan saat ini."
                  : "Belum ada nilai otomatis yang siap untuk spot check acak."}
              </strong>
              <p className="section-caption" style={{ marginTop: "4px" }}>
                {mode === "flagged"
                  ? "Semua nilai yang ditahan sudah ditangani. Anda bisa beralih ke tab Spot Check Acak untuk mengaudit ketepatan nilai otomatis, atau mengunggah dokumen baru."
                  : "Unggah dan selesaikan pembacaan dokumen terlebih dahulu agar nilai otomatis muncul dalam daftar audit acak."}
              </p>
              <div className="state-actions">
                {mode === "flagged" ? (
                  <button type="button" className="btn btn-sm" onClick={() => setMode("spot_check")}>
                    Buka Spot Check Acak
                  </button>
                ) : (
                  <button type="button" className="btn btn-sm" onClick={() => setMode("flagged")}>
                    Lihat Perlu Dicek
                  </button>
                )}
                <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("dokumen")}>
                  Buka Halaman Dokumen
                </button>
              </div>
            </div>
          )}

          {!error && items.length > 0 && (
            <div className="review-list">
              {items.map((item) => {
                const draft = drafts[item.target_id] ?? {
                  value: item.field_value ?? "",
                  reason: "Sesuai pemeriksaan dokumen sumber",
                  expanded: false,
                };
                const busy = submittingId === item.target_id;
                return (
                  <article key={`${item.target_type}-${item.target_id}`} className="review-card">
                    <div className="review-card-head">
                      <div>
                        <div className="review-card-meta">
                          <strong>{item.filename}</strong>
                          <span>·</span>
                          <span>{docTypeLabel(item.doc_type)}</span>
                          <span>·</span>
                          <span>Halaman {item.page_num}</span>
                          {item.created_at && (
                            <>
                              <span>·</span>
                              <span>{formatTimestamp(item.created_at)}</span>
                            </>
                          )}
                        </div>
                        <h2 className="review-card-field">{item.field_label}</h2>
                      </div>

                      <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                        <ConfidenceMark value={item.confidence} />
                        <span className={statusBadgeClass(item.status)}>{statusLabel(item.status)}</span>
                      </div>
                    </div>

                    <div className="review-value-box">
                      <span className="meta-label">Hasil baca mesin</span>
                      <div className="review-value-text">
                        {item.field_value ? item.field_value : "(tidak tertera / kosong)"}
                      </div>
                      {item.evidence_snippet && (
                        <p className="review-snippet">Potongan teks sekitar: {item.evidence_snippet}</p>
                      )}
                    </div>

                    {mode === "flagged" ? (
                      <form onSubmit={(e) => handleFlaggedSubmit(e, item)} style={{ display: "grid", gap: "12px" }}>
                        <div className="review-form-grid">
                          <div className="field-group">
                            <label htmlFor={`rev-val-${item.target_id}`} className="field-label">
                              Nilai terverifikasi
                            </label>
                            <input
                              id={`rev-val-${item.target_id}`}
                              type="text"
                              className="field-input field-input-compact"
                              value={draft.value}
                              disabled={!canReview || busy}
                              onChange={(e) => updateDraft(item.target_id, { value: e.target.value })}
                              required
                            />
                          </div>
                          <div className="field-group">
                            <label htmlFor={`rev-reason-${item.target_id}`} className="field-label">
                              Catatan pemeriksaan
                            </label>
                            <input
                              id={`rev-reason-${item.target_id}`}
                              type="text"
                              className="field-input field-input-compact"
                              value={draft.reason}
                              disabled={!canReview || busy}
                              onChange={(e) => updateDraft(item.target_id, { reason: e.target.value })}
                              required
                            />
                          </div>
                        </div>

                        <div className="review-card-actions">
                          <div className="review-action-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() =>
                                setEvidenceTarget({
                                  documentId: item.document_id,
                                  filename: item.filename,
                                  pageNum: item.page_num,
                                  evidenceId: item.target_id,
                                  label: item.field_label,
                                  fieldValue: item.field_value,
                                  bbox: item.bbox,
                                })
                              }
                            >
                              Lihat Bukti Gambar
                            </button>
                            {canReview && item.target_type === "field" && (
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() =>
                                  setTeachTarget({
                                    documentId: item.document_id,
                                    filename: item.filename,
                                    pageCount: Math.max(1, item.page_num),
                                    pageNum: item.page_num,
                                    field: {
                                      id: item.target_id,
                                      name: item.field_name,
                                      label: item.field_label,
                                    },
                                  })
                                }
                              >
                                Tandai di Gambar
                              </button>
                            )}
                          </div>

                          <button type="submit" className="btn btn-primary btn-sm" disabled={!canReview || busy}>
                            {busy ? "Menyimpan..." : "Simpan & Sahkan"}
                          </button>
                        </div>
                      </form>
                    ) : (
                      <div style={{ display: "grid", gap: "12px" }}>
                        {draft.expanded && (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              void submitItem(item, draft.value, draft.reason);
                            }}
                            className="panel-subtle"
                            style={{ display: "grid", gap: "10px" }}
                          >
                            <div className="review-form-grid">
                              <div className="field-group">
                                <label htmlFor={`spot-val-${item.target_id}`} className="field-label">
                                  Nilai yang benar
                                </label>
                                <input
                                  id={`spot-val-${item.target_id}`}
                                  type="text"
                                  className="field-input field-input-compact"
                                  value={draft.value}
                                  disabled={!canReview || busy}
                                  onChange={(e) => updateDraft(item.target_id, { value: e.target.value })}
                                  required
                                />
                              </div>
                              <div className="field-group">
                                <label htmlFor={`spot-reason-${item.target_id}`} className="field-label">
                                  Catatan koreksi audit
                                </label>
                                <input
                                  id={`spot-reason-${item.target_id}`}
                                  type="text"
                                  className="field-input field-input-compact"
                                  value={draft.reason}
                                  disabled={!canReview || busy}
                                  onChange={(e) => updateDraft(item.target_id, { reason: e.target.value })}
                                  required
                                />
                              </div>
                            </div>
                            <div className="review-action-group">
                              <button type="submit" className="btn btn-primary btn-sm" disabled={!canReview || busy}>
                                {busy ? "Menyimpan..." : "Simpan Koreksi Audit"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() => updateDraft(item.target_id, { expanded: false })}
                              >
                                Batal
                              </button>
                            </div>
                          </form>
                        )}

                        <div className="review-card-actions">
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              setEvidenceTarget({
                                documentId: item.document_id,
                                filename: item.filename,
                                pageNum: item.page_num,
                                evidenceId: item.target_id,
                                label: item.field_label,
                                fieldValue: item.field_value,
                                bbox: item.bbox,
                              })
                            }
                          >
                            Lihat Bukti Gambar
                          </button>

                          <div className="review-action-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={!canReview || busy}
                              aria-expanded={draft.expanded}
                              onClick={() => updateDraft(item.target_id, { expanded: !draft.expanded })}
                            >
                              Koreksi Nilai
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={!canReview || busy}
                              onClick={() =>
                                void submitItem(
                                  item,
                                  item.field_value ?? "",
                                  "Konfirmasi spot check acak: nilai sesuai dokumen sumber"
                                )
                              }
                            >
                              {busy ? "Menyimpan..." : "Sudah Benar"}
                            </button>
                          </div>
                        </div>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <EvidenceModal token={token} target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
      <TeachRegionModal
        token={token}
        target={teachTarget}
        onClose={() => setTeachTarget(null)}
        onSaved={(message) => {
          setNotice({ tone: "ok", text: message });
          void loadQueue(mode);
        }}
      />
    </div>
  );
}
