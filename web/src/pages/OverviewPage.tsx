import { useCallback, useEffect, useMemo, useState } from "react";
import { PageKey } from "../api/client";
import { OpsOverview, fetchOpsOverview } from "../api/ops";
import { deviceLabel, engineLabel } from "../components/ReadingResultPanels";
import { formatPercent, formatSeconds, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  allowedPages: PageKey[];
  onNavigate: (page: PageKey) => void;
}

type UploadModeSim = "linear" | "serial" | "paralel";
type TargetServerSim = "rtx3050" | "l40s" | "h100";

const VOLUME_PRESETS = [500, 2000, 10000] as const;

const MODE_INFO: Record<UploadModeSim, { label: string; note: string }> = {
  linear: {
    label: "Linear (counter)",
    note: "One document is uploaded and awaited before the next file is sent.",
  },
  serial: {
    label: "Serial (1-worker queue)",
    note: "Many documents are queued at once and read one after another by a single worker.",
  },
  paralel: {
    label: "Parallel (multi-worker)",
    note: "Batches enter the queue and run in parallel across as many workers as fit in GPU memory.",
  },
};

const SERVER_INFO: Record<
  TargetServerSim,
  { label: string; vramLabel: string; parallelFactor: number; note: string; isMeasuredBase: boolean }
> = {
  rtx3050: {
    label: "Test laptop RTX 3050 (4 GB)",
    vramLabel: "4 GB VRAM",
    parallelFactor: 1.4,
    note: "Local measured baseline (1 primary worker within a 4 GB VRAM budget).",
    isMeasuredBase: true,
  },
  l40s: {
    label: "Server 1x L40S (48 GB)",
    vramLabel: "48 GB VRAM",
    parallelFactor: 6,
    note: "Projected 6 parallel reading streams within 48 GB VRAM for daily head-office batches.",
    isMeasuredBase: false,
  },
  h100: {
    label: "Server 1x H100 (80 GB)",
    vramLabel: "80 GB VRAM",
    parallelFactor: 12,
    note: "Projected 12 parallel reading streams within 80 GB VRAM for peak high-volume batches.",
    isMeasuredBase: false,
  },
};

function formatHumanDurationSec(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return "< 1 s";
  if (totalSeconds < 60) {
    return `${Math.round(totalSeconds).toLocaleString("en-US")} s`;
  }
  const minutes = Math.floor(totalSeconds / 60);
  const remSec = Math.round(totalSeconds % 60);
  if (minutes < 60) {
    return remSec > 0 ? `${minutes} min ${remSec} s` : `${minutes} min`;
  }
  const hours = totalSeconds / 3600;
  return `${hours.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} hr`;
}

export function OverviewPage({ token, allowedPages, onNavigate }: Props) {
  const [data, setData] = useState<OpsOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [simVolume, setSimVolume] = useState<number>(2000);
  const [simMode, setSimMode] = useState<UploadModeSim>("paralel");
  const [simServer, setSimServer] = useState<TargetServerSim>("l40s");
  const [simReviewPct, setSimReviewPct] = useState<number>(15);
  const [reviewPctTouched, setReviewPctTouched] = useState(false);

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchOpsOverview(token);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load operational overview.");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  // Seed simulator review rate from real observed data (or measured benchmark rate) until user drags the slider
  useEffect(() => {
    if (!data || reviewPctTouched) return;
    if (data.review_metrics.review_rate !== null) {
      const pct = Math.min(40, Math.max(1, Math.round(data.review_metrics.review_rate * 100)));
      setSimReviewPct(pct);
      return;
    }
    const bench = data.benchmarks.synthetic_60;
    if (bench.available && bench.values_checked && bench.auto_correct !== undefined && bench.values_checked > 0) {
      const rate = (bench.values_checked - bench.auto_correct) / bench.values_checked;
      setSimReviewPct(Math.min(40, Math.max(1, Math.round(rate * 100))));
    }
  }, [data, reviewPctTouched]);

  const waffleCells = useMemo(() => {
    const bench = data?.benchmarks.synthetic_60;
    if (!bench?.available || !bench.values_checked || bench.values_checked <= 0) return [];
    const total = bench.values_checked;
    const autoN = Math.max(0, bench.auto_correct ?? 0);
    const revN = Math.max(0, bench.reviewed_correct ?? 0);
    const heldN = Math.max(0, bench.held ?? 0);
    const wrongN = Math.max(0, bench.wrong_passed ?? 0);
    const cells: Array<"auto" | "reviewed" | "held" | "wrong"> = [];
    for (let i = 0; i < autoN && cells.length < total; i += 1) cells.push("auto");
    for (let i = 0; i < revN && cells.length < total; i += 1) cells.push("reviewed");
    for (let i = 0; i < heldN && cells.length < total; i += 1) cells.push("held");
    for (let i = 0; i < wrongN && cells.length < total; i += 1) cells.push("wrong");
    while (cells.length < total) cells.push("held");
    return cells;
  }, [data]);

  const simulation = useMemo(() => {
    const measuredBenchMs = data?.benchmarks.synthetic_60.available
      ? data.benchmarks.synthetic_60.ms_per_document ?? null
      : null;
    const measuredLiveMs = data?.queue.avg_ms_per_document ?? null;
    const baseMs = measuredBenchMs ?? measuredLiveMs ?? 300;
    const baseSource =
      measuredBenchMs !== null
        ? `60-document benchmark rate (${formatSeconds(measuredBenchMs, 2)}/doc)`
        : measuredLiveMs !== null
          ? `workspace average (${formatSeconds(measuredLiveMs, 2)}/doc)`
          : "baseline assumption 0.30 s/doc";

    const server = SERVER_INFO[simServer];
    let effectiveMsPerDoc = baseMs;
    if (simMode === "linear") {
      effectiveMsPerDoc = baseMs + 150;
    } else if (simMode === "serial") {
      effectiveMsPerDoc = baseMs;
    } else {
      effectiveMsPerDoc = baseMs / server.parallelFactor;
    }

    const machineSeconds = (simVolume * effectiveMsPerDoc) / 1000;
    const docsHeld = Math.round((simVolume * simReviewPct) / 100);
    const officerSeconds = docsHeld * 20; // Assumption: 20 seconds per document verified by an officer
    const officerDominates = officerSeconds > machineSeconds;

    return {
      baseMs,
      baseSource,
      effectiveMsPerDoc,
      machineSeconds,
      docsHeld,
      officerSeconds,
      officerDominates,
      server,
    };
  }, [data, simVolume, simMode, simServer, simReviewPct]);

  if (loading && !data) {
    return (
      <div className="state-box" role="status">
        Loading operational overview, queue status, and local benchmark data...
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="state-box state-error" role="alert">
        <strong>Failed to load operational overview.</strong> {error}
        <div className="state-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()}>
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (!data) return null;

  const { queue, review_metrics, loop_status, hardware, benchmarks } = data;
  const openFlagged = review_metrics.flagged_fields_open + review_metrics.flagged_members_open;
  const activeInFlight = queue.queued + queue.processing;
  const synth = benchmarks.synthetic_60;
  const realScans = benchmarks.real_scans;
  const speedMs = synth.available && synth.ms_per_document ? synth.ms_per_document : queue.avg_ms_per_document;
  const speedSourceLabel =
    synth.available && synth.ms_per_document ? "60-document benchmark" : "workspace document average";

  const progression = synth.available && synth.progression && synth.progression.length > 0 ? synth.progression : [];
  const maxProgMs = progression.reduce((acc, item) => Math.max(acc, item.ms_per_doc), 1);
  const minProgMs = progression.reduce((acc, item) => Math.min(acc, item.ms_per_doc), Infinity);

  const vramCapMb = hardware.gpu_vram_total_mb ?? 4096;
  const ocrVramPct = Math.min(100, Math.round((hardware.ocr_vram_limit_mb / vramCapMb) * 100));
  const vlmVramPct =
    hardware.vlm_vram_measured_mb !== null
      ? Math.min(100, Math.round((hardware.vlm_vram_measured_mb / vramCapMb) * 100))
      : null;

  return (
    <div className="page-stack">
      <div className="page-intro">
        <div>
          <h1 className="page-title">Operational Overview</h1>
          <p className="page-lead">
            Monitor the local document queue, officer review load, measured reading accuracy, and batch processing capacity.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()} disabled={loading}>
            {loading ? "Refreshing..." : "Refresh"}
          </button>
          {allowedPages.includes("dokumen") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("dokumen")}>
              Upload &amp; Read Documents
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="state-box state-error" role="alert">
          Failed to refresh latest data: {error}
        </div>
      )}

      {/* Section 1: Slide 1 Executive KPI Strip */}
      <section aria-label="Key operational figures">
        <div className="kpi-strip">
          <article className="kpi-cell">
            <span className="kpi-label">Documents &amp; Queue</span>
            <span className="kpi-value">{queue.total_documents.toLocaleString("en-US")}</span>
            <p className="kpi-sub">
              {queue.ready} ready, {queue.needs_review} need review
              {activeInFlight > 0 ? `, ${activeInFlight} in flight` : `, ${queue.total_pages} pages`}.
            </p>
          </article>

          <article className="kpi-cell kpi-cell-priority">
            <span className="kpi-label">Officer Review Rate</span>
            <span className="kpi-value">
              {review_metrics.review_rate !== null ? formatPercent(review_metrics.review_rate, 1) : "-"}
            </span>
            <p className="kpi-sub">
              {openFlagged > 0
                ? `${openFlagged} values currently waiting for officer verification.`
                : "No open flagged values waiting for review."}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">Benchmark Accuracy</span>
            <span className="kpi-value">
              {synth.available && synth.values_checked
                ? `${synth.auto_correct ?? 0} / ${synth.values_checked}`
                : "-"}
            </span>
            <p className="kpi-sub">
              {synth.available
                ? `Auto-accepted accurately with ${synth.wrong_passed ?? 0} wrong values passed on ${synth.documents ?? 0} test files.`
                : "60-document benchmark results are not present on this server."}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">Reading Speed</span>
            <span className="kpi-value">{speedMs !== null ? formatSeconds(speedMs, 2) : "-"}</span>
            <p className="kpi-sub">
              {speedMs !== null
                ? `Per document (${speedSourceLabel}), ${engineLabel(loop_status.live_ocr_engine)} on ${deviceLabel(loop_status.live_ocr_device)} ${loop_status.live_ocr_precision.toUpperCase()}.`
                : `Live engine: ${engineLabel(loop_status.live_ocr_engine)} (${deviceLabel(loop_status.live_ocr_device)}).`}
            </p>
          </article>
        </div>

        <div className="priority-callout" style={{ marginTop: "14px" }}>
          <div className="priority-callout-copy">
            <strong>Primary operational priority: cut the share of documents officers must review</strong>
            <span>
              Local OCR already reads at a fraction of a second per document. The largest real-world time savings come from shrinking the officer review queue while keeping 0 wrong values passed.
            </span>
          </div>
          {allowedPages.includes("tinjauan") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
              {openFlagged > 0 ? `Open Review Queue (${openFlagged})` : "Open Review & Audit"}
            </button>
          )}
        </div>
      </section>

      {/* Section 2: 3-Part Architecture Flow (1 Read -> 2 Learn -> 3 Release) */}
      <section className="panel" aria-labelledby="loop-flow-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="loop-flow-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              Three-Part Loop: Read, Learn, and Release
            </h2>
            <p className="section-caption">
              Every uploaded file is read locally, officer corrections are stored in the Label Store, and model updates pass two safety gates before going live.
            </p>
          </div>
          <span className={statusBadgeClass(loop_status.drift_status)}>
            Drift: {statusLabel(loop_status.drift_status)}
          </span>
        </div>

        <div className="loop-grid">
          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">1</span>
                <h3 className="loop-card-title">Read Documents</h3>
              </div>
              <p className="loop-card-desc">
                Separates digital PDFs from scanned pages, runs local GPU OCR, extracts structured fields, and flags uncertain values.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Ready documents</dt>
                <dd>{queue.ready}</dd>
              </div>
              <div>
                <dt>Queued / processing</dt>
                <dd>{activeInFlight}</dd>
              </div>
              <div>
                <dt>Active workers</dt>
                <dd>{queue.active_workers}</dd>
              </div>
            </dl>
            {allowedPages.includes("dokumen") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("dokumen")}>
                Open Documents
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">2</span>
                <h3 className="loop-card-title">Learn from Officers</h3>
              </div>
              <p className="loop-card-desc">
                Bank officers verify flagged values and random spot checks, adding versioned labels to the Label Store while keeping the Frozen Golden Set untouched.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Waiting for review</dt>
                <dd>{openFlagged} values</dd>
              </div>
              <div>
                <dt>Verified labels</dt>
                <dd>{loop_status.label_store_count}</dd>
              </div>
              <div>
                <dt>Random audit samples</dt>
                <dd>
                  {review_metrics.audit_samples_checked} ({review_metrics.audit_errors_found} fixed)
                </dd>
              </div>
            </dl>
            {allowedPages.includes("tinjauan") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                Open Review &amp; Audit
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">3</span>
                <h3 className="loop-card-title">Two-Gate Release</h3>
              </div>
              <p className="loop-card-desc">
                Candidates must pass the Frozen Golden Test Set (0 wrong values passed) and a parallel Shadow Run before deployment, with one-step rollback.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Live version</dt>
                <dd className="mono-num">{loop_status.live_model_version}</dd>
              </div>
              <div>
                <dt>Frozen Golden Set</dt>
                <dd>{loop_status.golden_set_count}</dd>
              </div>
              <div>
                <dt>Shadow Run status</dt>
                <dd>{loop_status.shadow_active ? "Running" : "Inactive"}</dd>
              </div>
            </dl>
            {allowedPages.includes("siklus") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                Manage AutoML &amp; Models
              </button>
            )}
          </article>
        </div>

        <details className="tech-details" style={{ marginTop: "12px" }}>
          <summary>Hardware &amp; offline runtime details</summary>
          <dl>
            <div>
              <dt>Processor (CPU)</dt>
              <dd>
                {hardware.cpu_name} ({hardware.cpu_threads} threads)
              </dd>
            </div>
            <div>
              <dt>System RAM</dt>
              <dd>{hardware.ram_total_gb} GB</dd>
            </div>
            <div>
              <dt>Graphics card (GPU)</dt>
              <dd>
                {hardware.gpu_name
                  ? `${hardware.gpu_name} (${hardware.gpu_vram_total_mb ?? "-"} MB VRAM)`
                  : "Not detected (CPU mode)"}
              </dd>
            </div>
            <div>
              <dt>Live review threshold</dt>
              <dd className="mono-num">{loop_status.live_review_threshold.toFixed(2)}</dd>
            </div>
            <div>
              <dt>Network mode</dt>
              <dd>{hardware.offline_mode ? "Strict offline (loopback only)" : "Local"}</dd>
            </div>
          </dl>
        </details>
      </section>

      {/* Section 3: Asymmetric 2-Column Measured Evidence */}
      <div className="evidence-grid">
        {/* Left: 20x21 Waffle Unit Grid (Slide 15) + Real Scans Summary */}
        <section className="panel" aria-labelledby="waffle-heading">
          <div className="section-header-inline">
            <div>
              <h2 id="waffle-heading" className="panel-title" style={{ marginBottom: "2px" }}>
                Breakdown of {synth.values_checked ?? 0} Test Values: How Many Passed Automatically?
              </h2>
              <p className="section-caption">
                Each square represents 1 measured field from the {synth.documents ?? 60}-document benchmark set (KTP, KK, NPWP, and certificates).
              </p>
            </div>
            <span className="badge badge-measured">Measured</span>
          </div>

          {synth.available && waffleCells.length > 0 ? (
            <div className="waffle-wrap">
              <div
                className="waffle-grid"
                role="img"
                aria-label={`Grid of ${waffleCells.length} test values: ${synth.auto_correct ?? 0} auto-accepted correct, ${synth.reviewed_correct ?? 0} verified correct by officer, ${synth.held ?? 0} held, ${synth.wrong_passed ?? 0} wrong values passed.`}
              >
                {waffleCells.map((kind, idx) => (
                  <span key={idx} className="waffle-cell" data-kind={kind} />
                ))}
              </div>

              <ul className="waffle-legend">
                <li>
                  <span className="waffle-swatch" data-kind="auto" aria-hidden="true" />
                  <span>
                    Auto-accepted correct: <strong>{synth.auto_correct ?? 0}</strong> (
                    {formatPercent((synth.auto_correct ?? 0) / waffleCells.length, 1)})
                  </span>
                </li>
                <li>
                  <span className="waffle-swatch" data-kind="reviewed" aria-hidden="true" />
                  <span>
                    Officer-reviewed correct: <strong>{synth.reviewed_correct ?? 0}</strong>
                  </span>
                </li>
                {(synth.held ?? 0) > 0 && (
                  <li>
                    <span className="waffle-swatch" data-kind="held" aria-hidden="true" />
                    <span>
                      Held for verification: <strong>{synth.held ?? 0}</strong>
                    </span>
                  </li>
                )}
                <li>
                  <span className="waffle-swatch" data-kind="wrong" aria-hidden="true" />
                  <span>
                    Wrong values passed: <strong>{synth.wrong_passed ?? 0}</strong>
                  </span>
                </li>
              </ul>
            </div>
          ) : (
            <div className="state-box">
              60-document benchmark data is not present on this local server. Run the reading benchmark script to populate this chart.
            </div>
          )}

          {realScans.available && (
            <div className="real-scan-note" style={{ marginTop: "16px" }}>
              <strong>
                Real scanned document test ({realScans.documents} files, {realScans.pages} pages)
              </strong>
              <span>
                {realScans.ready ?? 0} files ready immediately, {realScans.needs_review ?? 0} files held for officer review
                {realScans.ms_per_page ? `, rate ${formatSeconds(realScans.ms_per_page, 2)} per page` : ""}
                {realScans.seconds_total ? ` (total ${realScans.seconds_total.toLocaleString("en-US", { maximumFractionDigits: 1 })} s)` : ""}.
              </span>
            </div>
          )}
        </section>

        {/* Right: Speed Optimization Bars (Slide 11) + 4 GB GPU VRAM Headroom (Slide 10) */}
        <div className="evidence-stack">
          <section className="panel" aria-labelledby="speed-prog-heading">
            <div className="section-header-inline">
              <div>
                <h2 id="speed-prog-heading" className="panel-title" style={{ marginBottom: "2px" }}>
                  Reading Speed Optimization per Document
                </h2>
                <p className="section-caption">
                  Measured average time per document on the local test machine while holding 0 wrong values passed.
                </p>
              </div>
              <span className="badge badge-measured">Measured</span>
            </div>

            {progression.length > 0 ? (
              <div className="bar-list">
                {progression.map((row) => {
                  const pct = Math.max(6, Math.round((row.ms_per_doc / maxProgMs) * 100));
                  const isBest = row.ms_per_doc === minProgMs;
                  return (
                    <div key={row.label} className="bar-row">
                      <div className="bar-row-top">
                        <span className="bar-row-label">{row.label}</span>
                        <span className="bar-row-meta">
                          <strong>{formatSeconds(row.ms_per_doc, 2)}</strong> ({row.auto_correct} right, {row.wrong_passed} wrong passed)
                        </span>
                      </div>
                      <div className="bar-track" aria-hidden="true">
                        <div className={isBest ? "bar-fill bar-fill-best" : "bar-fill"} style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : speedMs !== null ? (
              <div className="bar-list">
                <div className="bar-row">
                  <div className="bar-row-top">
                    <span className="bar-row-label">
                      {engineLabel(loop_status.live_ocr_engine)} ({deviceLabel(loop_status.live_ocr_device)})
                    </span>
                    <span className="bar-row-meta">
                      <strong>{formatSeconds(speedMs, 2)}</strong> per document
                    </span>
                  </div>
                  <div className="bar-track" aria-hidden="true">
                    <div className="bar-fill bar-fill-best" style={{ width: "36%" }} />
                  </div>
                </div>
              </div>
            ) : (
              <div className="state-box">No speed measurements recorded yet. Upload a document or run a benchmark to measure latency.</div>
            )}
          </section>

          <section className="panel" aria-labelledby="vram-heading">
            <div className="section-header-inline">
              <div>
                <h2 id="vram-heading" className="panel-title" style={{ marginBottom: "2px" }}>
                  {Math.round(vramCapMb / 1024)} GB GPU Memory Headroom
                </h2>
                <p className="section-caption">
                  Local OCR and optional vision model memory limits stay within the {vramCapMb.toLocaleString("en-US")} MB GPU budget.
                </p>
              </div>
              <span className="badge badge-measured">Measured</span>
            </div>

            <div className="vram-bars">
              <div className="bar-row">
                <div className="bar-row-top">
                  <span className="bar-row-label">Local OCR working budget</span>
                  <span className="bar-row-meta">
                    <strong>{hardware.ocr_vram_limit_mb.toLocaleString("en-US")} MB</strong> ({ocrVramPct}%)
                  </span>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <div className="bar-fill bar-fill-ok" style={{ width: `${ocrVramPct}%` }} />
                </div>
              </div>

              {hardware.vlm_vram_measured_mb !== null && vlmVramPct !== null && (
                <div className="bar-row">
                  <div className="bar-row-top">
                    <span className="bar-row-label">Local vision model (optional)</span>
                    <span className="bar-row-meta">
                      <strong>{hardware.vlm_vram_measured_mb.toLocaleString("en-US")} MB</strong> ({vlmVramPct}%)
                    </span>
                  </div>
                  <div className="bar-track" aria-hidden="true">
                    <div
                      className={vlmVramPct > 90 ? "bar-fill bar-fill-warn" : "bar-fill bar-fill-best"}
                      style={{ width: `${vlmVramPct}%` }}
                    />
                  </div>
                </div>
              )}

              <div className="vram-limit-line">
                <span>0 MB</span>
                <span>Hardware limit: {vramCapMb.toLocaleString("en-US")} MB</span>
              </div>
            </div>
          </section>
        </div>
      </div>

      {/* Section 4: Interactive Capacity & Upload Method Simulator (Slides 16, 18, 22, 24) */}
      <section className="panel" aria-labelledby="sim-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="sim-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              Batch Capacity &amp; Review Workload Simulator
            </h2>
            <p className="section-caption">
              Projected from {simulation.baseSource}. All result numbers below are formula estimates, not direct tests on target servers.
            </p>
          </div>
          <span className="badge badge-projected">Projected from measured rate</span>
        </div>

        <div className="sim-grid">
          <div className="sim-controls">
            <div className="sim-control-block">
              <span className="field-label">1. Documents in one batch</span>
              <div className="sim-btn-row" role="group" aria-label="Select document volume">
                {VOLUME_PRESETS.map((vol) => (
                  <button
                    key={vol}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simVolume === vol}
                    onClick={() => setSimVolume(vol)}
                  >
                    {vol.toLocaleString("en-US")} PDFs
                  </button>
                ))}
              </div>
            </div>

            <div className="sim-control-block">
              <span className="field-label">2. Upload &amp; queue mode</span>
              <div className="sim-btn-row" role="group" aria-label="Select upload mode">
                {(Object.keys(MODE_INFO) as UploadModeSim[]).map((modeKey) => (
                  <button
                    key={modeKey}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simMode === modeKey}
                    onClick={() => setSimMode(modeKey)}
                  >
                    {MODE_INFO[modeKey].label}
                  </button>
                ))}
              </div>
              <p className="section-caption">{MODE_INFO[simMode].note}</p>
            </div>

            <div className="sim-control-block">
              <span className="field-label">3. Target server</span>
              <div className="sim-btn-row" role="group" aria-label="Select target server">
                {(Object.keys(SERVER_INFO) as TargetServerSim[]).map((srvKey) => (
                  <button
                    key={srvKey}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simServer === srvKey}
                    onClick={() => setSimServer(srvKey)}
                  >
                    {SERVER_INFO[srvKey].label}
                  </button>
                ))}
              </div>
              <p className="section-caption">{SERVER_INFO[simServer].note}</p>
            </div>

            <div className="sim-control-block">
              <label htmlFor="sim-review-slider" className="field-label">
                4. Assumed officer review rate: <strong>{simReviewPct}%</strong> ({simulation.docsHeld.toLocaleString("en-US")} of {simVolume.toLocaleString("en-US")} files held)
              </label>
              <input
                id="sim-review-slider"
                type="range"
                min={1}
                max={40}
                step={1}
                value={simReviewPct}
                className="sim-range"
                onChange={(e) => {
                  setReviewPctTouched(true);
                  setSimReviewPct(Number(e.target.value));
                }}
              />
              <span className="section-caption">
                Drag to see how lowering the review rate reduces total officer review hours.
              </span>
            </div>
          </div>

          <div className="sim-results" aria-live="polite">
            <div className="sim-result-card">
              <div className="sim-result-label">
                <span>Estimated machine reading time</span>
                <span className="badge badge-projected">Estimate</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.machineSeconds)}</div>
              <p className="sim-result-note">
                Effective rate {formatSeconds(simulation.effectiveMsPerDoc, 2)} per document on {simulation.server.label} ({MODE_INFO[simMode].label}).
              </p>
            </div>

            <div className="sim-result-card sim-result-card-accent">
              <div className="sim-result-label">
                <span>Estimated officer review time</span>
                <span className="badge badge-projected">Assumes 20 s/file</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.officerSeconds)}</div>
              <p className="sim-result-note">
                {simulation.docsHeld.toLocaleString("en-US")} documents require review out of {simVolume.toLocaleString("en-US")} PDFs at a {simReviewPct}% review rate.
              </p>
            </div>

            <div className="state-box">
              <strong>Primary bottleneck in this scenario:</strong>{" "}
              {simulation.officerDominates
                ? `Officer review time (${formatHumanDurationSec(simulation.officerSeconds)}) exceeds machine reading time (${formatHumanDurationSec(simulation.machineSeconds)}). Reducing the review rate via AutoML yields the largest operational gain.`
                : `Machine reading time (${formatHumanDurationSec(simulation.machineSeconds)}) dominates. Switching to parallel workers or higher-VRAM hardware speeds up batch completion.`}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
