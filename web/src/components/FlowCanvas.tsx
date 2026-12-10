import { PageKey } from "../api/client";
import { DocumentFlow, FlowLoopTrace, FlowState, FlowStep } from "../api/flow";
import { formatPercent, plainDuration } from "../labels";

const STATE_LABELS: Record<FlowState, string> = {
  done: "Done",
  skipped: "Skipped",
  attention: "Needs attention",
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
                    {STATE_LABELS[step.state]}
                  </span>
                  <span className={`flow-compute-tag${isGpu ? " flow-compute-gpu" : ""}`}>
                    {isGpu ? "GPU" : "CPU"}
                  </span>
                </div>
                <h3 className={`flow-node-title${isGpu ? " flow-node-title-gpu" : ""}`}>{step.title}</h3>
                <p className="flow-node-sub">{step.subtitle}</p>
                <p className="flow-node-detail">{step.detail}</p>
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

/** Exact Slide 5 two-row 10-step timeline ("Of ten steps, only OCR uses the GPU"). */
export function TenStepTimeline({ summary, steps }: TenStepProps) {
  const reading = steps.filter((s) => s.phase === "pembacaan");
  const checking = steps.filter((s) => s.phase === "pemahaman");
  const fallbackReading = reading.length > 0 ? reading : steps.slice(0, 5);
  const fallbackChecking = checking.length > 0 ? checking : steps.slice(5);

  return (
    <section className="flow-sheet" aria-label="10-step processing timeline">
      <header className="flow-sheet-head">
        <div>
          <h2>Of ten steps, only OCR uses the GPU</h2>
          <p className="flow-sheet-summary">{summary}</p>
        </div>
        <div className="flow-legend" aria-label="Stage legend">
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-gpu" aria-hidden="true" />
            GPU stage (OCR)
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-done" aria-hidden="true" />
            Done (CPU)
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-warn" aria-hidden="true" />
            Needs attention
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-skip" aria-hidden="true" />
            Skipped
          </span>
        </div>
      </header>

      <div className="flow-rows">
        <TimelineRow eyebrow="Reading (Steps 1 to 5)" steps={fallbackReading} />
        <TimelineRow eyebrow="Understanding and checking (Steps 6 to 10)" steps={fallbackChecking} />
      </div>

      <p className="flow-sheet-foot">
        Each document version is published in one atomic transaction. Completed pages are checkpointed encrypted in PostgreSQL so an interrupted job resumes without re-reading.
      </p>
    </section>
  );
}

interface LoopMapProps {
  flow: DocumentFlow;
  trace: FlowLoopTrace;
  onNavigate?: (page: PageKey) => void;
  onExport?: (format: "json" | "csv") => void;
  exportBusy?: boolean;
}

/** Slide 6 & Slide 7 continuation: how this document moves through 1 Read -> 2 Learn -> 3 Release. */
export function DocumentLoopMap({ flow, trace, onNavigate, onExport, exportBusy }: LoopMapProps) {
  const needsReview = flow.status === "needs_review" || trace.flagged_values_open > 0;
  const isGolden = trace.label_split === "golden_holdout";

  return (
    <section className="flow-sheet" aria-label="Document position in the Read, Learn, and Release loop">
      <header className="flow-sheet-head">
        <div>
          <h2>How this file moves through Read, Learn, and Release</h2>
          <p className="flow-sheet-summary">
            Officers review only flagged values and random spot checks, while label versioning, drift monitoring, two-gate checks, and rollback run automatically.
          </p>
        </div>
      </header>

      <div className="flow-loop-grid">
        {/* 1 READ */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">1</span>
            <div>
              <h3>Read</h3>
              <p>Runs on every uploaded document</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box flow-box-active">
              <div className="flow-box-title">OCR pipeline</div>
              <div className="flow-box-body">
                Live model: <strong>{trace.live_model_version}</strong> ({trace.ocr_summary}).
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">Rule checks</div>
              <div className="flow-box-body">
                {trace.auto_accepted_values} passed automatically, {trace.flagged_values_open} flagged for review (threshold {Math.round(trace.live_review_threshold * 100)}%).
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${needsReview ? " flow-box-highlight" : ""}`}>
              <div className="flow-box-title">Officer review</div>
              <div className="flow-box-body">
                {needsReview
                  ? `${trace.flagged_values_open} flagged values waiting for officer verification with source image crops.`
                  : trace.officer_reviews_count > 0
                    ? `${trace.officer_reviews_count} officer reviews recorded on this document.`
                    : "No values held on the review desk."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${flow.ready_for_export ? " flow-box-ok" : ""}`}>
              <div className="flow-box-title">Final output</div>
              <div className="flow-box-body">
                {flow.ready_for_export
                  ? "Ready to export (auto-accepted and officer-corrected values)."
                  : "Held from full export until officer review is completed."}
              </div>
            </div>
          </div>

          <div className="flow-loop-actions">
            {needsReview && onNavigate && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
                Open Review &amp; Audit
              </button>
            )}
            {flow.ready_for_export && onExport && (
              <>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("json")}>
                  Download JSON
                </button>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("csv")}>
                  Download CSV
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
              <h3>Learn</h3>
              <p>Turns officer work into versioned training labels</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">Spot check</div>
              <div className="flow-box-body">
                {trace.spot_checks_count > 0
                  ? `${trace.spot_checks_count} values on this file were audited via random spot check.`
                  : "Audits a random sample of auto-accepted values to catch errors that slip past rules."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.labels_recorded > 0 ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">Label store</div>
              <div className="flow-box-body">
                {trace.labels_recorded} validated labels recorded from this file (officer fixes &amp; spot checks). Deterministic split:{" "}
                <strong>{isGolden ? "Frozen golden holdout (never trained on)" : "AutoML train split"}</strong>.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">Drift monitor</div>
              <div className="flow-box-body">
                Tracks flag rate and spot-check error rate continuously to detect quality drift.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">AutoML training</div>
              <div className="flow-box-body">
                Retunes review thresholds and builds a candidate version from the train split when drift or label volume triggers it.
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                Audit Spot Checks
              </button>
            </div>
          )}
        </article>

        {/* 3 RELEASE */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">3</span>
            <div>
              <h3>Release</h3>
              <p>A new model goes live only after passing two gates</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">Gate 1: Frozen golden test set</div>
              <div className="flow-box-body">
                Candidate must record 0 wrong values passed on the frozen golden holdout that is never used during training.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.shadow_comparison ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">Gate 2: Shadow run</div>
              <div className="flow-box-body">
                {trace.shadow_comparison ? (
                  <>
                    Compared with <strong>{trace.shadow_comparison.shadow_version_tag}</strong>: agreement{" "}
                    <strong>{formatPercent(trace.shadow_comparison.agreement_rate)}</strong> (live flags{" "}
                    {trace.shadow_comparison.live_flagged_count} vs shadow {trace.shadow_comparison.shadow_flagged_count}).
                  </>
                ) : (
                  "No shadow model has compared this document yet. Shadow runs never alter live output."
                )}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box flow-box-ok">
              <div className="flow-box-title">Model registry &amp; rollback</div>
              <div className="flow-box-body">
                Live version: <strong>{trace.live_model_version}</strong>. Deployed releases feed directly back into the OCR pipeline (Step 1 Read), with one-step rollback.
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                Manage AutoML &amp; Models
              </button>
            </div>
          )}
        </article>
      </div>
    </section>
  );
}
