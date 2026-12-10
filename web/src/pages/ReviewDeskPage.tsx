import { FormEvent, KeyboardEvent, useCallback, useEffect, useState } from "react";
import { FieldLabels, PageKey, UserProfile, fetchFieldLabels, submitReviewPatch } from "../api/client";
import { ReviewQueueItem, ReviewQueueResponse, fetchReviewQueue } from "../api/ops";
import { ConfidenceMark } from "../components/ConfidenceMark";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";
import { TeachRegionModal, TeachTarget } from "../components/TeachRegionModal";
import { docTypeLabel, formatTimestamp, humanizeFieldName, statusBadgeClass, statusLabel } from "../labels";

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

function resolveItemLabel(item: ReviewQueueItem, labels: FieldLabels | null): string {
  if (item.target_type === "kk_member") {
    const match = item.field_name.match(/(\d+)$/);
    return match ? `Family Card Row ${match[1]}` : item.field_label;
  }
  return labels?.fields[item.field_name] ?? humanizeFieldName(item.field_name);
}

export function ReviewDeskPage({ token, user, onNavigate }: Props) {
  const [mode, setMode] = useState<QueueMode>("flagged");
  const [queue, setQueue] = useState<ReviewQueueResponse | null>(null);
  const [fieldLabels, setFieldLabels] = useState<FieldLabels | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [drafts, setDrafts] = useState<Record<string, DraftState>>({});
  const [submittingId, setSubmittingId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);
  const [teachTarget, setTeachTarget] = useState<TeachTarget | null>(null);

  const canReview = user.permissions.includes("doc:review");

  useEffect(() => {
    let active = true;
    void fetchFieldLabels(token).then((labels) => {
      if (active) setFieldLabels(labels);
    });
    return () => {
      active = false;
    };
  }, [token]);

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
                  ? "Spot check correction verified against source document"
                  : "Verified against source document",
              expanded: false,
            };
          }
          return next;
        });
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load officer review queue.");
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
        reason: prev[targetId]?.reason ?? "Verified against source document",
        expanded: prev[targetId]?.expanded ?? false,
        ...patch,
      },
    }));
  }

  async function submitItem(item: ReviewQueueItem, displayLabel: string, newValue: string, reason: string) {
    if (!canReview) return;
    setSubmittingId(item.target_id);
    setNotice(null);
    try {
      await submitReviewPatch(token, item.document_id, {
        target_type: item.target_type,
        target_id: item.target_id,
        new_value: newValue,
        reason: reason.trim() || "Verified against source document",
        is_audit_sample: mode === "spot_check",
      });
      setNotice({
        tone: "ok",
        text:
          mode === "spot_check"
            ? `Spot check for ${displayLabel} (${item.filename}) saved to Label Store and Drift Monitor.`
            : `${displayLabel} (${item.filename}) approved and recorded in the audit trail.`,
      });
      await loadQueue(mode);
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Failed to save review.",
      });
    } finally {
      setSubmittingId(null);
    }
  }

  function handleFlaggedSubmit(e: FormEvent, item: ReviewQueueItem, displayLabel: string) {
    e.preventDefault();
    const draft = drafts[item.target_id];
    void submitItem(
      item,
      displayLabel,
      draft?.value ?? item.field_value ?? "",
      draft?.reason ?? "Verified against source document"
    );
  }

  const items = queue?.items ?? [];

  return (
    <div className="page-stack">
      <div className="page-intro">
        <div>
          <h1 className="page-title">Officer Review &amp; Audit Desk</h1>
          <p className="page-lead">
            Verify flagged values held by the system and run random spot checks on auto-accepted values to safeguard accuracy and feed model tuning.
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void loadQueue(mode)} disabled={loading}>
          {loading ? "Refreshing..." : "Refresh Queue"}
        </button>
      </div>

      {/* Label Store vs Golden Holdout Safeguard Banner */}
      <div className="safeguard-banner" role="region" aria-label="Label Store and Golden Holdout safeguard">
        <div>
          <strong>Training Safeguard:</strong> Every approval or correction is versioned in the{" "}
          <strong>Label Store</strong> for AutoML tuning. The <strong>Frozen Golden Set</strong> stays strictly isolated and is never used for training.
        </div>
        {!canReview && (
          <span className="badge badge-review">Read-only mode (no review permission)</span>
        )}
      </div>

      {/* Accessible 2-Tab Queue Switcher */}
      <div>
        <div className="tab-list" role="tablist" aria-label="Review queue mode">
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
            <span>Needs Review</span>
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
            <span>Random Spot Check</span>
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
              Loading {mode === "flagged" ? "flagged values waiting for officer review" : "random spot check samples"}...
            </div>
          )}

          {error && (
            <div className="state-box state-error" role="alert">
              <strong>Failed to load queue.</strong> {error}
              <div className="state-actions">
                <button type="button" className="btn btn-sm" onClick={() => void loadQueue(mode)}>
                  Retry
                </button>
              </div>
            </div>
          )}

          {!loading && !error && items.length === 0 && (
            <div className="state-box">
              <strong>
                {mode === "flagged"
                  ? "No values are waiting for review right now."
                  : "No auto-accepted values are eligible for spot checks yet."}
              </strong>
              <p className="section-caption" style={{ marginTop: "4px" }}>
                {mode === "flagged"
                  ? "All flagged items have been handled. Switch to Random Spot Check to audit auto-accepted values, or upload new documents."
                  : "Upload and finish reading documents first so auto-accepted values enter the random audit pool."}
              </p>
              <div className="state-actions">
                {mode === "flagged" ? (
                  <button type="button" className="btn btn-sm" onClick={() => setMode("spot_check")}>
                    Open Random Spot Check
                  </button>
                ) : (
                  <button type="button" className="btn btn-sm" onClick={() => setMode("flagged")}>
                    View Needs Review
                  </button>
                )}
                <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("dokumen")}>
                  Open Documents Page
                </button>
              </div>
            </div>
          )}

          {!error && items.length > 0 && (
            <div className="review-list">
              {items.map((item) => {
                const displayLabel = resolveItemLabel(item, fieldLabels);
                const draft = drafts[item.target_id] ?? {
                  value: item.field_value ?? "",
                  reason: "Verified against source document",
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
                          <span>Page {item.page_num}</span>
                          {item.created_at && (
                            <>
                              <span>·</span>
                              <span>{formatTimestamp(item.created_at)}</span>
                            </>
                          )}
                        </div>
                        <h2 className="review-card-field">{displayLabel}</h2>
                      </div>

                      <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                        <ConfidenceMark value={item.confidence} />
                        <span className={statusBadgeClass(item.status)}>{statusLabel(item.status)}</span>
                      </div>
                    </div>

                    <div className="review-value-box">
                      <span className="meta-label">Extracted value</span>
                      <div className="review-value-text">
                        {item.field_value ? item.field_value : "(not found / empty)"}
                      </div>
                      {item.evidence_snippet && (
                        <p className="review-snippet">Surrounding text snippet: {item.evidence_snippet}</p>
                      )}
                    </div>

                    {mode === "flagged" ? (
                      <form onSubmit={(e) => handleFlaggedSubmit(e, item, displayLabel)} style={{ display: "grid", gap: "12px" }}>
                        <div className="review-form-grid">
                          <div className="field-group">
                            <label htmlFor={`rev-val-${item.target_id}`} className="field-label">
                              Verified value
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
                              Review note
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
                                  label: displayLabel,
                                  fieldValue: item.field_value,
                                  bbox: item.bbox,
                                })
                              }
                            >
                              View Source Image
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
                                      label: displayLabel,
                                    },
                                  })
                                }
                              >
                                Mark on Page
                              </button>
                            )}
                          </div>

                          <button type="submit" className="btn btn-primary btn-sm" disabled={!canReview || busy}>
                            {busy ? "Saving..." : "Save & Approve"}
                          </button>
                        </div>
                      </form>
                    ) : (
                      <div style={{ display: "grid", gap: "12px" }}>
                        {draft.expanded && (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              void submitItem(item, displayLabel, draft.value, draft.reason);
                            }}
                            className="panel-subtle"
                            style={{ display: "grid", gap: "10px" }}
                          >
                            <div className="review-form-grid">
                              <div className="field-group">
                                <label htmlFor={`spot-val-${item.target_id}`} className="field-label">
                                  Corrected value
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
                                  Audit correction note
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
                                {busy ? "Saving..." : "Save Audit Correction"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                onClick={() => updateDraft(item.target_id, { expanded: false })}
                              >
                                Cancel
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
                                label: displayLabel,
                                fieldValue: item.field_value,
                                bbox: item.bbox,
                              })
                            }
                          >
                            View Source Image
                          </button>

                          <div className="review-action-group">
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={!canReview || busy}
                              aria-expanded={draft.expanded}
                              onClick={() => updateDraft(item.target_id, { expanded: !draft.expanded })}
                            >
                              Correct Value
                            </button>
                            <button
                              type="button"
                              className="btn btn-primary btn-sm"
                              disabled={!canReview || busy}
                              onClick={() =>
                                void submitItem(
                                  item,
                                  displayLabel,
                                  item.field_value ?? "",
                                  "Random spot check confirmed: value matches source document"
                                )
                              }
                            >
                              {busy ? "Saving..." : "Confirm Correct"}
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
