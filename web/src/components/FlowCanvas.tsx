import { apiMessage, traceDetail } from "../i18n/apiMessages";
import { t } from "../i18n";
import { type ExportFormat, PageKey } from "../api/client";
import { DocumentFlow, FlowLoopTrace, FlowState, FlowStep } from "../api/flow";
import { formatPercent, plainDuration } from "../labels";

const STATE_LABELS: Record<FlowState, string> = {
  done: "Completed",
  skipped: "Skipped",
  attention: "Check required",
  waiting: "In progress",
  idle: "Not started",
};

function TimelineRow({
  eyebrow,
  steps,
}: {
  eyebrow: string;
  steps: FlowStep[];
}) {
  return (
    <div className="flow-row-block">
      <div className="flow-row-eyebrow">{eyebrow}</div>
      <ol className="flow-rail" aria-label={eyebrow}>
        {steps.map((step) => {
          const isGpu = step.compute === "gpu";
          return (
            <li
              key={step.id}
              className={`flow-rail-step${isGpu ? " flow-rail-step-gpu" : ""}`}
              data-state={step.state}
              data-compute={step.compute}
            >
              <div className="flow-rail-head">
                <span className="flow-rail-dot" aria-hidden="true">
                  {step.step_number}
                </span>
                <span className="flow-rail-track" aria-hidden="true" />
              </div>

              <div className="flow-rail-card">
                <div className="flow-rail-meta">
                  <span className="flow-node-state">
                    <i aria-hidden="true" />
                    {t(STATE_LABELS[step.state])}
                  </span>
                  <span className={`flow-compute-tag${isGpu ? " flow-compute-gpu" : ""}`}>
                    {step.id === "ocr_gpu" ? "OCR" : "CPU"}
                  </span>
                </div>
                <h3 className={`flow-node-title${isGpu ? " flow-node-title-gpu" : ""}`}>{apiMessage(step.title)}</h3>
                <p className="flow-node-sub">{apiMessage(step.subtitle)}</p>
                <p className="flow-node-detail">{traceDetail(step.detail)}</p>
                {step.duration_ms !== null && step.state !== "skipped" && (
                  <span className="flow-node-time">{plainDuration(step.duration_ms)}</span>
                )}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

interface TenStepProps {
  summary: string;
  steps: FlowStep[];
}

/** The fixed step key ocr_gpu identifies the optional imaging lane in the legacy API. */
export function TenStepTimeline({ summary, steps }: TenStepProps) {
  const reading = steps.filter((s) => s.phase === "pembacaan");
  const checking = steps.filter((s) => s.phase === "pemahaman");
  const fallbackReading = reading.length > 0 ? reading : steps.slice(0, 5);
  const fallbackChecking = checking.length > 0 ? checking : steps.slice(5);

  return (
    <section className="flow-sheet" aria-label={t("10-step processing timeline")}>
      <header className="flow-sheet-head">
        <div>
          <h2>{t("Processing trace by version")}</h2>
          <p className="flow-sheet-summary">{summary}</p>
        </div>
        <div className="flow-legend" aria-label={t("Stage legend")}>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-gpu" aria-hidden="true" />
            {t("OCR path")}
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-done" aria-hidden="true" />
            {t("Completed")}
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-warn" aria-hidden="true" />
            {t("Check required")}
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-skip" aria-hidden="true" />
            {t("Skipped")}
          </span>
        </div>
      </header>

      <div className="flow-rows">
        <TimelineRow eyebrow="Pembacaan halaman" steps={fallbackReading} />
        <TimelineRow eyebrow="Ekstraksi, pemeriksaan, dan status" steps={fallbackChecking} />
      </div>

      <p className="flow-sheet-foot">
        {t("Pages are encrypted in local storage. PostgreSQL records their location and status so a worker can resume processing.")}
      </p>
    </section>
  );
}

interface LoopMapProps {
  flow: DocumentFlow;
  trace: FlowLoopTrace;
  onNavigate?: (page: PageKey) => void;
  onExport?: (format: ExportFormat) => void;
  exportBusy?: boolean;
}

/** Slide 6 & Slide 7 continuation: how this document moves through 1 Read -> 2 Learn -> 3 Release. */
export function DocumentLoopMap({ flow, trace, onNavigate, onExport, exportBusy }: LoopMapProps) {
  const needsReview = flow.status === "needs_review" || trace.flagged_values_open > 0;
  const isGolden = trace.label_split === "golden_holdout";

  return (
    <section className="flow-sheet" aria-label={t("Document position in the Read, Learn, and Release loop")}>
      <header className="flow-sheet-head">
        <div>
          <h2>{t("Documents, feedback and releases")}</h2>
          <p className="flow-sheet-summary">
            {t("Document processing ends when the status is set. Authorized users can run audits and change thresholds separately.")}
          </p>
        </div>
      </header>

      <div className="flow-loop-grid">
        {/* 1 READ */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">1</span>
            <div>
              <h3>{t("Processing")}</h3>
              <p>{t("Per document")}</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box flow-box-active">
              <div className="flow-box-title">{t("Current configuration")}</div>
              <div className="flow-box-body">
                <strong>{trace.ocr_summary}</strong>. {trace.live_model_version
                  ? (t("Active version") + " ") + trace.live_model_version + "." : t("No active version in the registry.")}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">{t("Rule checks")}</div>
              <div className="flow-box-body">
                {trace.auto_accepted_values} {t("automatically accepted,")} {trace.flagged_values_open} {t("awaiting verification.")}
                {trace.live_review_threshold != null && (" " + t("Current threshold") + " ") + Math.round(trace.live_review_threshold * 100) + "%."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${needsReview ? " flow-box-highlight" : ""}`}>
              <div className="flow-box-title">{t("Human review")}</div>
              <div className="flow-box-body">
                {needsReview
                  ? t("Values to check: {0}. Also review the document status.", trace.flagged_values_open)
                  : trace.officer_reviews_count > 0
                    ? t("Reviewer actions recorded: {0}.", trace.officer_reviews_count)
                    : t("No values awaiting verification.")}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${flow.ready_for_export ? " flow-box-ok" : ""}`}>
              <div className="flow-box-title">{t("Output")}</div>
              <div className="flow-box-body">
                {flow.ready_for_export
                  ? t("This version is ready to use.")
                  : t("Export becomes available once the document is ready.")}
              </div>
            </div>
          </div>

          <div className="flow-loop-actions">
            {needsReview && onNavigate && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
                {t("Open review")}
              </button>
            )}
            {flow.ready_for_export && onExport && (
              <>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("json")}>
                  {t("Download JSON")}
                </button>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("csv")}>
                  {t("Download CSV")}
                </button>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("xlsx")}>
                  {t("Download XLSX")}
                </button>
              </>
            )}
          </div>
        </article>

        {/* 2 LEARN */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">2</span>
            <div>
              <h3>{t("Feedback")}</h3>
              <p>{t("Based on review results")}</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">{t("Spot checks")}</div>
              <div className="flow-box-body">
                {trace.spot_checks_count > 0
                  ? t("Values audited at random: {0}.", trace.spot_checks_count)
                  : t("No spot checks on this version yet.")}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.labels_recorded > 0 ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">{t("Verified labels")}</div>
              <div className="flow-box-body">
                {trace.labels_recorded} {t("labels recorded. Dataset")}{" "}
                <strong>{isGolden ? t("held-out test") : "pelatihan"}</strong>.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">{t("Quality monitoring")}</div>
              <div className="flow-box-body">
                {t("Review rates and audit corrections help identify changes in quality.")}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">{t("Threshold tuning")}</div>
              <div className="flow-box-body">
                {t("An authorized reviewer starts threshold tuning. OCR model weights stay unchanged.")}
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                {t("Open spot checks")}
              </button>
            </div>
          )}
        </article>

        {/* 3 RELEASE */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">3</span>
            <div>
              <h3>{t("Threshold release")}</h3>
              <p>{t("Two checks before release approval")}</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">{t("1. Held-out evaluation")}</div>
              <div className="flow-box-body">
                {t("Test the threshold on separate labels. Hold the release if labels are missing or any incorrect values pass.")}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.shadow_comparison ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">{t("2. Shadow run")}</div>
              <div className="flow-box-body">
                {trace.shadow_comparison ? (
                  <>
                    {t("Agreement with")} <strong>{trace.shadow_comparison.shadow_version_tag}</strong>{" "}
                    {t("of")} <strong>{formatPercent(trace.shadow_comparison.agreement_rate)}</strong>{t(". Review flags")} {trace.shadow_comparison.live_flagged_count} {t("on the live version and")} {trace.shadow_comparison.shadow_flagged_count} {t("on the shadow version.")}
                  </>
                ) : (
                  t("No threshold comparison yet. Simulations do not change results.")
                )}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box flow-box-ok">
              <div className="flow-box-title">{t("Registry and rollback")}</div>
              <div className="flow-box-body">
                {trace.live_model_version && <>{t("Active version")} <strong>{trace.live_model_version}</strong>. </>}
                {t("Only authorized users can promote or roll back a version.")}
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                {t("Open AutoML and models")}
              </button>
            </div>
          )}
        </article>
      </div>
    </section>
  );
}
