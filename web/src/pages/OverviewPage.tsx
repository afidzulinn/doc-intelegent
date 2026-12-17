import { t, locale, useLanguage, decimal, unit } from "../i18n";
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
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return t("< 1 s");
  if (totalSeconds < 60) {
    return `${Math.round(totalSeconds).toLocaleString(locale())} s`;
  }
  const minutes = Math.floor(totalSeconds / 60);
  const remSec = Math.round(totalSeconds % 60);
  if (minutes < 60) {
    return remSec > 0 ? t("{0} min {1} s", minutes, remSec) : t("{0} min", minutes);
  }
  const hours = totalSeconds / 3600;
  return t("{0} hr", hours.toLocaleString(locale(), { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
}

export function OverviewPage({ token, allowedPages, onNavigate }: Props) {
  const language = useLanguage();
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
      setError(err instanceof Error ? err.message : t("Failed to load operational overview."));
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
        ? t("60-document benchmark rate ({0}/doc)", formatSeconds(measuredBenchMs, 2))
        : measuredLiveMs !== null
          ? t("workspace average ({0}/doc)", formatSeconds(measuredLiveMs, 2))
          : t("baseline assumption 0.30 s/doc");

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
  }, [data, simVolume, simMode, simServer, simReviewPct, language]);

  if (loading && !data) {
    return (
      <div className="state-box" role="status">
        {t("Loading operational overview, queue status, and local benchmark data...")}
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="state-box state-error" role="alert">
        <strong>{t("Failed to load operational overview.")}</strong> {error}
        <div className="state-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()}>
            {t("Retry")}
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
    synth.available && synth.ms_per_document ? t("60-document benchmark") : t("workspace document average");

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
          <h1 className="page-title">{t("Operations overview")}</h1>
          <p className="page-lead">
            {t("Track the queue, review workload, reading accuracy and processing capacity.")}
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()} disabled={loading}>
            {loading ? t("Loading...") : t("Refresh")}
          </button>
          {allowedPages.includes("dokumen") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("dokumen")}>
              {t("Upload & Read Documents")}
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="state-box state-error" role="alert">
          {t("Failed to refresh latest data:")} {error}
        </div>
      )}

      {/* Section 1: Slide 1 Executive KPI Strip */}
      <section aria-label={t("Key operational figures")}>
        <div className="kpi-strip">
          <article className="kpi-cell">
            <span className="kpi-label">{t("Documents & Queue")}</span>
            <span className="kpi-value">{queue.total_documents.toLocaleString(locale())}</span>
            <p className="kpi-sub">
              {queue.ready} {t("ready,")} {queue.needs_review} {t(queue.needs_review === 1 ? "needs review" : "need review")}
              {activeInFlight > 0 ? t(", {0} in flight", activeInFlight) : t(", {0} {1}", queue.total_pages, unit(queue.total_pages, "pages"))}.
            </p>
          </article>

          <article className="kpi-cell kpi-cell-priority">
            <span className="kpi-label">{t("Officer Review Rate")}</span>
            <span className="kpi-value">
              {review_metrics.review_rate !== null ? formatPercent(review_metrics.review_rate, 1) : "-"}
            </span>
            <p className="kpi-sub">
              {openFlagged > 0
                ? t("{0} {1} awaiting verification.", openFlagged, unit(openFlagged, "values"))
                : t("No open flagged values waiting for review.")}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">{t("Benchmark Accuracy")}</span>
            <span className="kpi-value">
              {synth.available && synth.values_checked
                ? `${synth.auto_correct ?? 0} / ${synth.values_checked}`
                : "-"}
            </span>
            <p className="kpi-sub">
              {synth.available
                ? t("Auto-accepted accurately with {0} wrong values passed on {1} test files.", synth.wrong_passed ?? 0, synth.documents ?? 0)
                : t("60-document benchmark results are not present on this server.")}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">{t("Reading Speed")}</span>
            <span className="kpi-value">{speedMs !== null ? formatSeconds(speedMs, 2) : "-"}</span>
            <p className="kpi-sub">
              {speedMs !== null
                ? t("Per document ({0}), {1} on {2} {3}.", speedSourceLabel, engineLabel(loop_status.live_ocr_engine), deviceLabel(loop_status.live_ocr_device), loop_status.live_ocr_precision.toUpperCase())
                : t("Live engine: {0} ({1}).", engineLabel(loop_status.live_ocr_engine), deviceLabel(loop_status.live_ocr_device))}
            </p>
          </article>
        </div>

        <div className="priority-callout" style={{ marginTop: "14px" }}>
          <div className="priority-callout-copy">
            <strong>{t("Primary operational priority: cut the share of documents officers must review")}</strong>
            <span>
              {t("Use spot checks to monitor incorrect approvals as you reduce the share of documents needing review.")}
            </span>
          </div>
          {allowedPages.includes("tinjauan") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
              {openFlagged > 0 ? t("Open Review Queue ({0})", openFlagged) : t("Open Review & Audit")}
            </button>
          )}
        </div>
      </section>

      {/* Section 2: 3-Part Architecture Flow (1 Read -> 2 Learn -> 3 Release) */}
      <section className="panel" aria-labelledby="loop-flow-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="loop-flow-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              {t("Three-Part Loop: Read, Learn, and Release")}
            </h2>
            <p className="section-caption">
              {t("Every uploaded file is read locally, officer corrections are stored in the Label Store, and model updates pass two safety gates before going live.")}
            </p>
          </div>
          <span className={statusBadgeClass(loop_status.drift_status)}>
            {t("Drift:")} {statusLabel(loop_status.drift_status)}
          </span>
        </div>

        <div className="loop-grid">
          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">1</span>
                <h3 className="loop-card-title">{t("Read Documents")}</h3>
              </div>
              <p className="loop-card-desc">
                {t("Read digital and scanned pages locally, extract structured fields and flag uncertain values.")}
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>{t("Ready documents")}</dt>
                <dd>{queue.ready}</dd>
              </div>
              <div>
                <dt>{t("Queued / processing")}</dt>
                <dd>{activeInFlight}</dd>
              </div>
              <div>
                <dt>{t("Active workers")}</dt>
                <dd>{queue.active_workers}</dd>
              </div>
            </dl>
            {allowedPages.includes("dokumen") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("dokumen")}>
                {t("Open Documents")}
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">2</span>
                <h3 className="loop-card-title">{t("Learn from Officers")}</h3>
              </div>
              <p className="loop-card-desc">
                {t("Bank officers verify flagged values and random spot checks, adding versioned labels to the Label Store while keeping the Frozen Golden Set untouched.")}
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>{t("Waiting for review")}</dt>
                <dd>{openFlagged} {t("values")}</dd>
              </div>
              <div>
                <dt>{t("Verified labels")}</dt>
                <dd>{loop_status.label_store_count}</dd>
              </div>
              <div>
                <dt>{t("Random audit samples")}</dt>
                <dd>
                  {review_metrics.audit_samples_checked} ({review_metrics.audit_errors_found} {t("fixed)")}
                </dd>
              </div>
            </dl>
            {allowedPages.includes("tinjauan") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                {t("Open Review & Audit")}
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">3</span>
                <h3 className="loop-card-title">{t("Two-Gate Release")}</h3>
              </div>
              <p className="loop-card-desc">
                {t("Candidates must pass the Frozen Golden Test Set (0 wrong values passed) and a parallel Shadow Run before deployment, with one-step rollback.")}
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>{t("Live version")}</dt>
                <dd className="mono-num">{loop_status.live_model_version}</dd>
              </div>
              <div>
                <dt>{t("Frozen Golden Set")}</dt>
                <dd>{loop_status.golden_set_count}</dd>
              </div>
              <div>
                <dt>{t("Shadow Run status")}</dt>
                <dd>{loop_status.shadow_active ? t("Running") : t("Inactive")}</dd>
              </div>
            </dl>
            {allowedPages.includes("siklus") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                {t("Manage AutoML & Models")}
              </button>
            )}
          </article>
        </div>

        <details className="tech-details" style={{ marginTop: "12px" }}>
          <summary>{t("Hardware & offline runtime details")}</summary>
          <dl>
            <div>
              <dt>{t("Processor (CPU)")}</dt>
              <dd>
                {hardware.cpu_name} ({hardware.cpu_threads} {t("threads)")}
              </dd>
            </div>
            <div>
              <dt>{t("System RAM")}</dt>
              <dd>{hardware.ram_total_gb} GB</dd>
            </div>
            <div>
              <dt>{t("Graphics card (GPU)")}</dt>
              <dd>
                {hardware.gpu_name
                  ? t("{0} ({1} MB VRAM)", hardware.gpu_name, hardware.gpu_vram_total_mb ?? "-")
                  : t("Not detected (CPU mode)")}
              </dd>
            </div>
            <div>
              <dt>{t("Live review threshold")}</dt>
              <dd className="mono-num">{decimal(loop_status.live_review_threshold, 2)}</dd>
            </div>
            <div>
              <dt>{t("Network mode")}</dt>
              <dd>{hardware.offline_mode ? t("Strict offline (loopback only)") : t("Local")}</dd>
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
                {t("Breakdown of")} {synth.values_checked ?? 0} {t("Test Values: How Many Passed Automatically?")}
              </h2>
              <p className="section-caption">
                {t("Each square represents 1 measured field from the")} {synth.documents ?? 60}{t("-document benchmark set (KTP, KK, NPWP, and certificates).")}
              </p>
            </div>
            <span className="badge badge-measured">{t("Measured")}</span>
          </div>

          {synth.available && waffleCells.length > 0 ? (
            <div className="waffle-wrap">
              <div
                className="waffle-grid"
                role="img"
                aria-label={t("Grid of {0} test values: {1} auto-accepted correct, {2} verified correct by officer, {3} held, {4} wrong values passed.", waffleCells.length, synth.auto_correct ?? 0, synth.reviewed_correct ?? 0, synth.held ?? 0, synth.wrong_passed ?? 0)}
              >
                {waffleCells.map((kind, idx) => (
                  <span key={idx} className="waffle-cell" data-kind={kind} />
                ))}
              </div>

              <ul className="waffle-legend">
                <li>
                  <span className="waffle-swatch" data-kind="auto" aria-hidden="true" />
                  <span>
                    {t("Auto-accepted correct:")} <strong>{synth.auto_correct ?? 0}</strong> (
                    {formatPercent((synth.auto_correct ?? 0) / waffleCells.length, 1)})
                  </span>
                </li>
                <li>
                  <span className="waffle-swatch" data-kind="reviewed" aria-hidden="true" />
                  <span>
                    {t("Officer-reviewed correct:")} <strong>{synth.reviewed_correct ?? 0}</strong>
                  </span>
                </li>
                {(synth.held ?? 0) > 0 && (
                  <li>
                    <span className="waffle-swatch" data-kind="held" aria-hidden="true" />
                    <span>
                      {t("Held for verification:")} <strong>{synth.held ?? 0}</strong>
                    </span>
                  </li>
                )}
                <li>
                  <span className="waffle-swatch" data-kind="wrong" aria-hidden="true" />
                  <span>
                    {t("Wrong values passed:")} <strong>{synth.wrong_passed ?? 0}</strong>
                  </span>
                </li>
              </ul>
            </div>
          ) : (
            <div className="state-box">
              {t("60-document benchmark data is not present on this local server. Run the reading benchmark script to populate this chart.")}
            </div>
          )}

          {realScans.available && (
            <div className="real-scan-note" style={{ marginTop: "16px" }}>
              <strong>
                {t("Real scanned document test (")}{realScans.documents} {t("files,")} {realScans.pages} {t("pages)")}
              </strong>
              <span>
                {realScans.ready ?? 0} {t("files ready immediately,")} {realScans.needs_review ?? 0} {t("files held for officer review")}
                {realScans.ms_per_page ? t(", rate {0} per page", formatSeconds(realScans.ms_per_page, 2)) : ""}
                {realScans.seconds_total ? (" " + t("(total {0} s)", realScans.seconds_total.toLocaleString(locale(), { maximumFractionDigits: 1 }))) : ""}.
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
                  {t("Reading Speed Optimization per Document")}
                </h2>
                <p className="section-caption">
                  {t("Average reading time per document on the local test machine.")}
                </p>
              </div>
              <span className="badge badge-measured">{t("Measured")}</span>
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
                          <strong>{formatSeconds(row.ms_per_doc, 2)}</strong> ({row.auto_correct} {t("right,")} {row.wrong_passed} {t("wrong passed)")}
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
                      <strong>{formatSeconds(speedMs, 2)}</strong> {t("per document")}
                    </span>
                  </div>
                  <div className="bar-track" aria-hidden="true">
                    <div className="bar-fill bar-fill-best" style={{ width: "36%" }} />
                  </div>
                </div>
              </div>
            ) : (
              <div className="state-box">{t("No speed measurements recorded yet. Upload a document or run a benchmark to measure latency.")}</div>
            )}
          </section>

          <section className="panel" aria-labelledby="vram-heading">
            <div className="section-header-inline">
              <div>
                <h2 id="vram-heading" className="panel-title" style={{ marginBottom: "2px" }}>
                  {Math.round(vramCapMb / 1024)} {t("GB GPU Memory Headroom")}
                </h2>
                <p className="section-caption">
                  {t("Local OCR and optional vision model memory limits stay within the")} {vramCapMb.toLocaleString(locale())} {t("MB GPU budget.")}
                </p>
              </div>
              <span className="badge badge-measured">{t("Measured")}</span>
            </div>

            <div className="vram-bars">
              <div className="bar-row">
                <div className="bar-row-top">
                  <span className="bar-row-label">{t("Local OCR working budget")}</span>
                  <span className="bar-row-meta">
                    <strong>{hardware.ocr_vram_limit_mb.toLocaleString(locale())} MB</strong> ({ocrVramPct}%)
                  </span>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <div className="bar-fill bar-fill-ok" style={{ width: `${ocrVramPct}%` }} />
                </div>
              </div>

              {hardware.vlm_vram_measured_mb !== null && vlmVramPct !== null && (
                <div className="bar-row">
                  <div className="bar-row-top">
                    <span className="bar-row-label">{t("Local vision model (optional)")}</span>
                    <span className="bar-row-meta">
                      <strong>{hardware.vlm_vram_measured_mb.toLocaleString(locale())} MB</strong> ({vlmVramPct}%)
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
                <span>{t("Hardware limit:")} {vramCapMb.toLocaleString(locale())} MB</span>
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
              {t("Batch Capacity & Review Workload Simulator")}
            </h2>
            <p className="section-caption">
              {t("Projected from")} {simulation.baseSource}{t(". All result numbers below are formula estimates, not direct tests on target servers.")}
            </p>
          </div>
          <span className="badge badge-projected">{t("Projected from measured rate")}</span>
        </div>

        <div className="sim-grid">
          <div className="sim-controls">
            <div className="sim-control-block">
              <span className="field-label">{t("1. Documents in one batch")}</span>
              <div className="sim-btn-row" role="group" aria-label={t("Select document volume")}>
                {VOLUME_PRESETS.map((vol) => (
                  <button
                    key={vol}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simVolume === vol}
                    onClick={() => setSimVolume(vol)}
                  >
                    {vol.toLocaleString(locale())} {t("PDFs")}
                  </button>
                ))}
              </div>
            </div>

            <div className="sim-control-block">
              <span className="field-label">{t("2. Upload & queue mode")}</span>
              <div className="sim-btn-row" role="group" aria-label={t("Select upload mode")}>
                {(Object.keys(MODE_INFO) as UploadModeSim[]).map((modeKey) => (
                  <button
                    key={modeKey}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simMode === modeKey}
                    onClick={() => setSimMode(modeKey)}
                  >
                    {t(MODE_INFO[modeKey].label)}
                  </button>
                ))}
              </div>
              <p className="section-caption">{t(MODE_INFO[simMode].note)}</p>
            </div>

            <div className="sim-control-block">
              <span className="field-label">{t("3. Target server")}</span>
              <div className="sim-btn-row" role="group" aria-label={t("Select target server")}>
                {(Object.keys(SERVER_INFO) as TargetServerSim[]).map((srvKey) => (
                  <button
                    key={srvKey}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simServer === srvKey}
                    onClick={() => setSimServer(srvKey)}
                  >
                    {t(SERVER_INFO[srvKey].label)}
                  </button>
                ))}
              </div>
              <p className="section-caption">{t(SERVER_INFO[simServer].note)}</p>
            </div>

            <div className="sim-control-block">
              <label htmlFor="sim-review-slider" className="field-label">
                {t("4. Assumed officer review rate:")} <strong>{simReviewPct}%</strong> ({simulation.docsHeld.toLocaleString(locale())} {t("of")} {simVolume.toLocaleString(locale())} {t("files held)")}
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
                {t("Drag to see how lowering the review rate reduces total officer review hours.")}
              </span>
            </div>
          </div>

          <div className="sim-results" aria-live="polite">
            <div className="sim-result-card">
              <div className="sim-result-label">
                <span>{t("Estimated machine reading time")}</span>
                <span className="badge badge-projected">{t("Estimate")}</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.machineSeconds)}</div>
              <p className="sim-result-note">
                {t("Effective rate")} {formatSeconds(simulation.effectiveMsPerDoc, 2)} {t("per document on")} {t(simulation.server.label)} ({t(MODE_INFO[simMode].label)}).
              </p>
            </div>

            <div className="sim-result-card sim-result-card-accent">
              <div className="sim-result-label">
                <span>{t("Estimated officer review time")}</span>
                <span className="badge badge-projected">{t("Assumes 20 s/file")}</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.officerSeconds)}</div>
              <p className="sim-result-note">
                {simulation.docsHeld.toLocaleString(locale())} {t("documents require review out of")} {simVolume.toLocaleString(locale())} {t("PDFs at a")} {simReviewPct}{t("% review rate.")}
              </p>
            </div>

            <div className="state-box">
              <strong>{t("Primary bottleneck in this scenario:")}</strong>{" "}
              {simulation.officerDominates
                ? t("Reviewer time ({0}) exceeds reading time ({1}). Check the false acceptance rate before reducing reviews.", formatHumanDurationSec(simulation.officerSeconds), formatHumanDurationSec(simulation.machineSeconds))
                : t("Reading time ({0}) dominates. Test parallel workers or hardware with more VRAM.", formatHumanDurationSec(simulation.machineSeconds))}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
