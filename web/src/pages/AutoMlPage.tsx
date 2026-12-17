import { t, decimal, unit } from "../i18n";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { UserProfile } from "../api/client";
import {
  MlOverview,
  ModelVersionItem,
  deployModelVersion,
  evaluateModelVersion,
  fetchMlOverview,
  rollbackModelVersion,
  startShadowRun,
  triggerAutoMlTrain,
} from "../api/ops";
import { engineLabel } from "../components/ReadingResultPanels";
import { AgentMonitor } from "../components/AgentProcessing";
import { formatPercent, formatSeconds, formatTimestamp, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
}

function qualityVerdictPlain(lowerBound: number | null, samples: number): string {
  if (samples === 0 || lowerBound === null) return t("No audit samples yet");
  if (samples < 30) return t("Needs more checks");
  if (lowerBound >= 0.95) return t("Reliable");
  if (lowerBound >= 0.85) return t("Good, keep monitoring");
  return t("Retuning recommended");
}

function triggerReasonLabel(reason: string): string {
  if (reason === "manual") return t("Manual trigger");
  if (reason === "drift_alert") return t("Drift alert");
  return reason;
}

export function AutoMlPage({ token, user }: Props) {
  const [data, setData] = useState<MlOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [targetEngine, setTargetEngine] = useState<string>("");
  const [triggerReason, setTriggerReason] = useState<"manual" | "drift_alert">("manual");
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [confirmRollback, setConfirmRollback] = useState(false);
  const [notice, setNotice] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const canManage = user.permissions.includes("doc:review");

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchMlOverview(token);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Failed to load AutoML and model registry data."));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  async function handleRunTrain(e: FormEvent) {
    e.preventDefault();
    if (!canManage || busyAction) return;
    setBusyAction("train");
    setNotice(null);
    try {
      await triggerAutoMlTrain(token, {
        trigger_reason: triggerReason,
        target_engine: targetEngine || null,
      });
      setNotice({
        tone: "ok",
        text: t("AutoML tuning finished. The new candidate version has been registered in the Model Registry."),
      });
      await loadOverview();
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : t("Failed to run AutoML tuning."),
      });
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRowAction(
    actionKey: string,
    fn: () => Promise<Record<string, unknown>>,
    successText: string
  ) {
    if (!canManage || busyAction) return;
    setBusyAction(actionKey);
    setNotice(null);
    try {
      await fn();
      setNotice({ tone: "ok", text: successText });
      setConfirmRollback(false);
      await loadOverview();
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : t("Action failed on server."),
      });
    } finally {
      setBusyAction(null);
    }
  }

  if (loading && !data) {
    return (
      <div className="state-box" role="status">
        {t("Loading Drift Monitor, Label Store, Shadow Run, and Model Registry...")}
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="state-box state-error" role="alert">
        <strong>{t("Failed to load AutoML & Models page.")}</strong> {error}
        <div className="state-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()}>
            {t("Retry")}
          </button>
        </div>
      </div>
    );
  }

  if (!data) return null;

  const { drift, label_store, registry, recent_runs, shadow_summary } = data;
  const liveVersion = registry.find((m) => m.status === "live") ?? null;
  const shadowVersion = registry.find((m) => m.status === "shadow") ?? null;
  const latestCandidate = registry.find((m) => m.status === "candidate") ?? null;
  const hasArchivedPrevious = registry.some((m) => m.status === "archived");

  const splitTotal = Math.max(1, label_store.train_split_count + label_store.golden_holdout_count);
  const trainPct = Math.round((label_store.train_split_count / splitTotal) * 100);
  const goldenPct = 100 - trainPct;

  const focusVersion: ModelVersionItem | null = shadowVersion ?? latestCandidate ?? liveVersion;
  const gate1State: "passed" | "active" | "blocked" | "idle" = focusVersion?.golden_eval
    ? focusVersion.golden_eval.passed
      ? "passed"
      : "blocked"
    : latestCandidate
      ? "active"
      : "idle";

  const gate2State: "passed" | "active" | "idle" = shadow_summary.ready_to_promote
    ? "passed"
    : shadow_summary.active_version_id
      ? "active"
      : "idle";

  const gate3State: "passed" | "active" = shadow_summary.ready_to_promote ? "active" : "passed";

  function canDeployRow(row: ModelVersionItem): { ok: boolean; reason: string } {
    if (!canManage) return { ok: false, reason: t("Account does not have model release permission.") };
    if (!row.golden_eval || !row.golden_eval.passed) {
      return {
        ok: false,
        reason: t("Must pass Gate 1 (Frozen Golden Set with 0 wrong values passed) first."),
      };
    }
    if (row.status !== "shadow") {
      return {
        ok: false,
        reason: t("Must pass Gate 2 (parallel Shadow Run) before promoting to Live."),
      };
    }
    const isCurrentShadow = shadow_summary.active_version_id === row.id;
    const shadowReady = isCurrentShadow
      ? shadow_summary.ready_to_promote
      : (row.shadow_metrics?.documents_compared ?? 0) > 0;
    if (!shadowReady) {
      return {
        ok: false,
        reason: t("Waiting for Shadow Run comparisons to satisfy Gate 2 before deployment."),
      };
    }
    return { ok: true, reason: t("Ready to promote to production.") };
  }

  return (
    <div className="page-stack">
      <div className="page-intro">
        <div>
          <h1 className="page-title">{t("AutoML and model releases")}</h1>
          <p className="page-lead">
            {t("Monitor quality changes, review verified labels and test candidates before approving a release.")}
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void loadOverview()} disabled={loading}>
          {loading ? t("Loading...") : t("Refresh")}
        </button>
      </div>

      {notice && (
        <div
          className={notice.tone === "error" ? "state-box state-error" : "state-box state-ok"}
          role={notice.tone === "error" ? "alert" : "status"}
        >
          {notice.text}
        </div>
      )}

      {!canManage && (
        <div className="state-box state-attention">
          {t("This account has read-only access. Tuning, gate evaluation, release, and rollback controls are disabled.")}
        </div>
      )}

      {canManage && !loading && <AgentMonitor token={token} />}

      {/* Part 2: Learn (Drift Monitor + Label Store + AutoML Tuning) */}
      <section aria-labelledby="part-learn-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="part-learn-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              {t("Part 2: Learn (Drift Monitor, Label Store, and AutoML Tuning)")}
            </h2>
            <p className="section-caption">
              {t("Tracks whether flag rates or spot-check errors are rising, then retunes thresholds and candidate configurations from verified labels.")}
            </p>
          </div>
          <span className={statusBadgeClass(drift.status)}>{t("Drift Status:")} {statusLabel(drift.status)}</span>
        </div>

        <div className="ml-two-col">
          {/* Drift Monitor Card */}
          <article className="panel">
            <div className="section-header-inline">
              <h3 className="panel-title" style={{ margin: 0 }}>
                {t("Drift Monitor")}
              </h3>
              <span className={statusBadgeClass(drift.status)}>{statusLabel(drift.status)}</span>
            </div>

            <div className="drift-metrics-grid">
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Flag rate")}</span>
                <span className="mini-stat-val">{formatPercent(drift.flag_rate, 1)}</span>
                <span className="mini-stat-sub">{t("Threshold:")} {formatPercent(drift.flag_rate_threshold, 1)}</span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Spot-check error rate")}</span>
                <span className="mini-stat-val">{formatPercent(drift.audit_error_rate, 1)}</span>
                <span className="mini-stat-sub">
                  {t("Threshold:")} {formatPercent(drift.audit_error_threshold, 1)} ({drift.audit_samples} {t("samples)")}
                </span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Quality verdict")}</span>
                <span className="mini-stat-val" style={{ fontSize: "0.95rem" }}>
                  {qualityVerdictPlain(drift.bayesian_lower_bound_95, drift.audit_samples)}
                </span>
                <span className="mini-stat-sub">{t("From random officer audits")}</span>
              </div>
            </div>

            {drift.trigger_reasons.length > 0 && (
              <div className="state-box state-attention" style={{ marginTop: "12px" }}>
                <strong>{t("Retrain trigger reasons:")}</strong>
                <ul style={{ margin: "6px 0 0", paddingLeft: "18px" }}>
                  {drift.trigger_reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            )}

            <details className="tech-details" style={{ marginTop: "10px" }}>
              <summary>{t("Statistical drift details")}</summary>
              <dl>
                <div>
                  <dt>{t("95% credible lower bound (Bayesian)")}</dt>
                  <dd className="mono-num">
                    {drift.bayesian_lower_bound_95 !== null
                      ? formatPercent(drift.bayesian_lower_bound_95, 2)
                      : t("Not enough samples")}
                  </dd>
                </div>
                <div>
                  <dt>{t("Automatic trigger recommendation")}</dt>
                  <dd>{drift.should_trigger_retrain ? t("AutoML tuning recommended") : t("No retrain needed yet")}</dd>
                </div>
              </dl>
            </details>
          </article>

          {/* Label Store + Trigger AutoML Card */}
          <article className="panel">
            <div className="section-header-inline">
              <h3 className="panel-title" style={{ margin: 0 }}>
                {t("Label Store & Frozen Golden Split")}
              </h3>
              <span className="badge badge-brand">{label_store.total_labels} {t("labels")}</span>
            </div>

            <div className="split-bar" aria-hidden="true">
              <div className="split-bar-train" style={{ width: `${trainPct}%` }} />
              <div className="split-bar-golden" style={{ width: `${goldenPct}%` }} />
            </div>

            <div className="drift-metrics-grid">
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Train split")}</span>
                <span className="mini-stat-val">{label_store.train_split_count}</span>
                <span className="mini-stat-sub">
                  {label_store.from_officer_review} {t("reviews,")} {label_store.from_spot_check} {t("spot checks")}
                </span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Frozen Golden Holdout")}</span>
                <span className="mini-stat-val">{label_store.golden_holdout_count}</span>
                <span className="mini-stat-sub">{t("Reserved for Gate 1")}</span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">{t("Latest label")}</span>
                <span className="mini-stat-val" style={{ fontSize: "0.9rem" }}>
                  {formatTimestamp(label_store.latest_label_at)}
                </span>
                <span className="mini-stat-sub">{t("Versioned store")}</span>
              </div>
            </div>

            <p className="section-caption" style={{ marginTop: "10px" }}>
              <strong>{t("Safeguard:")}</strong> {label_store.golden_safeguard}
            </p>

            <form onSubmit={(e) => void handleRunTrain(e)} className="train-form-row">
              <div className="field-group">
                <label htmlFor="automl-engine-select" className="field-label">
                  {t("Target OCR engine")}
                </label>
                <select
                  id="automl-engine-select"
                  className="field-select"
                  value={targetEngine}
                  disabled={!canManage || busyAction !== null}
                  onChange={(e) => setTargetEngine(e.target.value)}
                >
                  <option value="">{t("Use live engine")}</option>
                  <option value="ppocrv5_mobile">PP-OCRv5 mobile</option>
                  <option value="ppocrv6_small">PP-OCRv6 small</option>
                  <option value="ppocrv6_medium">PP-OCRv6 medium</option>
                </select>
              </div>

              <div className="field-group">
                <label htmlFor="automl-reason-select" className="field-label">
                  {t("Trigger reason")}
                </label>
                <select
                  id="automl-reason-select"
                  className="field-select"
                  value={triggerReason}
                  disabled={!canManage || busyAction !== null}
                  onChange={(e) => setTriggerReason(e.target.value as "manual" | "drift_alert")}
                >
                  <option value="manual">{t("Scheduled manual tuning")}</option>
                  <option value="drift_alert">{t("Drift alert follow-up")}</option>
                </select>
              </div>

              <button type="submit" className="btn btn-primary" disabled={!canManage || busyAction !== null}>
                {busyAction === "train" ? t("Running AutoML...") : t("Run AutoML Tuning")}
              </button>
            </form>
          </article>
        </div>
      </section>

      {/* Part 3: Two-Gate Release + Model Registry */}
      <section className="panel" aria-labelledby="part-release-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="part-release-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              {t("Part 3: Two-Gate Model Release")}
            </h2>
            <p className="section-caption">
              {t("Candidates must pass the reference test and threshold simulation before approval.")}
            </p>
          </div>

          {hasArchivedPrevious && canManage && (
            <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
              {!confirmRollback ? (
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  disabled={busyAction !== null}
                  onClick={() => setConfirmRollback(true)}
                >
                  {t("One-Step Rollback")}
                </button>
              ) : (
                <>
                  <span className="section-caption" style={{ fontWeight: 600 }}>
                    {t("Restore the previous live version?")}
                  </span>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={busyAction !== null}
                    onClick={() =>
                      void handleRowAction(
                        "rollback",
                        () => rollbackModelVersion(token),
                        t("Production model was rolled back one step to the previous live version.")
                      )
                    }
                  >
                    {busyAction === "rollback" ? t("Rolling back...") : t("Yes, Roll Back Now")}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={busyAction !== null}
                    onClick={() => setConfirmRollback(false)}
                  >
                    {t("Cancel")}
                  </button>
                </>
              )}
            </div>
          )}
        </div>

        {/* Visual 3-Stage Gate Stepper */}
        <div className="gate-stepper" aria-label={t("Model release gate stages")}>
          <div className="gate-step" data-state={gate1State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">{t("Gate 1: Frozen Golden Set")}</h3>
              <span
                className={
                  gate1State === "passed"
                    ? "badge badge-ready"
                    : gate1State === "blocked"
                      ? "badge badge-danger"
                      : "badge badge-neutral"
                }
              >
                {gate1State === "passed" ? t("Passed") : gate1State === "blocked" ? t("Blocked") : t("Waiting")}
              </span>
            </div>
            <p className="gate-step-desc">
              {t("Test the threshold on held-out labels. No incorrect values may pass.")}
              {focusVersion?.golden_eval
                ? (" " + t("Candidate {0}: {1}/{2} auto-accepted, {3} wrong passed.", focusVersion.version_tag, focusVersion.golden_eval.auto_accepted, focusVersion.golden_eval.total_values, focusVersion.golden_eval.wrong_values_passed))
                : (" " + t("Select a candidate below and click Test threshold."))}
            </p>
          </div>

          <div className="gate-step" data-state={gate2State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">{t("Stage 2 · Review threshold simulation")}</h3>
              <span
                className={
                  gate2State === "passed"
                    ? "badge badge-ready"
                    : gate2State === "active"
                      ? "badge badge-review"
                      : "badge badge-neutral"
                }
              >
                {gate2State === "passed" ? t("Eligible for release review") : gate2State === "active" ? t("Running") : t("Inactive")}
              </span>
            </div>
            <p className="gate-step-desc">
              {t("This simulation compares two thresholds on the same extraction results.")}
              {shadow_summary.active_version_tag
                ? (" " + t("Version {0}: {1} files compared, agreement {2} (live flag rate {3} vs shadow {4}).", shadow_summary.active_version_tag, shadow_summary.documents_compared, formatPercent(shadow_summary.mean_agreement_rate, 1), formatPercent(shadow_summary.live_flag_rate, 1), formatPercent(shadow_summary.shadow_flag_rate, 1)))
                : (" " + t("Start a Shadow Run on a candidate that has passed Gate 1."))}
            </p>
          </div>

          <div className="gate-step" data-state={gate3State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">{t("Version promotion and rollback")}</h3>
              <span className="badge badge-ready">{t("Live")}</span>
            </div>
            <p className="gate-step-desc">
              {t("Current live version:")}{" "}
              <strong className="mono-num">{liveVersion?.version_tag ?? "-"}</strong>{" "}
              {liveVersion ? t("({0}, threshold {1})", engineLabel(liveVersion.ocr_engine), decimal(liveVersion.review_threshold, 2)) : ""}.
              {hasArchivedPrevious
                ? (" " + t("Previous version is archived for instant one-step rollback."))
                : (" " + t("No prior archived version yet."))}
            </p>
          </div>
        </div>

        {/* Model Registry Table */}
        <h3 className="panel-title">{t("Model Registry (")}{registry.length})</h3>
        {registry.length === 0 ? (
          <div className="state-box">
            {t("No model versions registered yet. Run AutoML Tuning above to register your first candidate.")}
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("Version")}</th>
                  <th>{t("Engine & Precision")}</th>
                  <th className="num-right">{t("Threshold")}</th>
                  <th>Status</th>
                  <th>{t("Gate 1 (Golden Set)")}</th>
                  <th>{t("Gate 2 (Shadow)")}</th>
                  <th className="num-right">{t("Actions")}</th>
                </tr>
              </thead>
              <tbody>
                {registry.map((row) => {
                  const gate1Passed = row.golden_eval?.passed === true;
                  const deployCheck = canDeployRow(row);
                  return (
                    <tr key={row.id}>
                      <td>
                        <div className="mono-num" style={{ fontWeight: 700 }}>
                          {row.version_tag}
                        </div>
                        <div className="section-caption">
                          {row.training_label_count} {t("labels ·")} {formatTimestamp(row.created_at)}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{engineLabel(row.ocr_engine)}</div>
                        <div className="section-caption">
                          {row.precision.toUpperCase()}
                          {row.cascade_enabled ? (" " + t("· Cascade on")) : ""}
                        </div>
                      </td>
                      <td className="num-right mono-num">{decimal(row.review_threshold, 2)}</td>
                      <td>
                        <span className={statusBadgeClass(row.status)}>{statusLabel(row.status)}</span>
                      </td>
                      <td>
                        {row.golden_eval ? (
                          <div>
                            <span className={row.golden_eval.passed ? "badge badge-ready" : "badge badge-danger"}>
                              {row.golden_eval.passed ? t("Passed") : t("Failed")} ({row.golden_eval.wrong_values_passed} {t("wrong)")}
                            </span>
                            <div className="section-caption" style={{ marginTop: "3px" }}>
                              {row.golden_eval.auto_accepted}/{row.golden_eval.total_values} {t("auto")}
                              {row.golden_eval.avg_ms ? ` · ${formatSeconds(row.golden_eval.avg_ms, 2)}` : ""}
                            </div>
                          </div>
                        ) : (
                          <span className="section-caption">{t("Not evaluated")}</span>
                        )}
                      </td>
                      <td>
                        {row.shadow_metrics ? (
                          <div>
                            <strong>{row.shadow_metrics.documents_compared} {unit(row.shadow_metrics.documents_compared, "files")}</strong>
                            <div className="section-caption">
                              {t("Agreement:")} {formatPercent(row.shadow_metrics.mean_agreement_rate, 1)}
                            </div>
                          </div>
                        ) : (
                          <span className="section-caption">{t("Not started")}</span>
                        )}
                      </td>
                      <td className="num-right">
                        <div className="table-actions" style={{ justifyContent: "flex-end" }}>
                          {row.status === "candidate" && (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={!canManage || busyAction !== null}
                                onClick={() =>
                                  void handleRowAction(
                                    `eval-${row.id}`,
                                    () => evaluateModelVersion(token, row.id),
                                    t("Gate 1 evaluation for {0} completed.", row.version_tag)
                                  )
                                }
                              >
                                {busyAction === `eval-${row.id}` ? t("Testing...") : t("Test threshold")}
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={!canManage || !gate1Passed || busyAction !== null}
                                title={
                                  gate1Passed
                                    ? t("Start parallel Shadow Run without modifying live output")
                                    : t("Pass Gate 1 (0 wrong values passed) first")
                                }
                                onClick={() =>
                                  void handleRowAction(
                                    `shadow-${row.id}`,
                                    () => startShadowRun(token, row.id),
                                    t("Shadow Run activated for {0}.", row.version_tag)
                                  )
                                }
                              >
                                {busyAction === `shadow-${row.id}` ? t("Starting...") : t("Start simulation")}
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                disabled
                                title={deployCheck.reason}
                              >
                                {t("Promote version")}
                              </button>
                            </>
                          )}

                          {row.status === "shadow" && (
                            <>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={!canManage || busyAction !== null}
                                onClick={() =>
                                  void handleRowAction(
                                    `eval-${row.id}`,
                                    () => evaluateModelVersion(token, row.id),
                                    t("Gate 1 re-evaluation for {0} completed.", row.version_tag)
                                  )
                                }
                              >
                                {busyAction === `eval-${row.id}` ? t("Testing...") : t("Test threshold")}
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                disabled={!deployCheck.ok || busyAction !== null}
                                title={deployCheck.reason}
                                onClick={() =>
                                  void handleRowAction(
                                    `deploy-${row.id}`,
                                    () => deployModelVersion(token, row.id),
                                    t("Version {0} is now Live in production.", row.version_tag)
                                  )
                                }
                              >
                                {busyAction === `deploy-${row.id}` ? t("Promoting...") : t("Promote version")}
                              </button>
                            </>
                          )}

                          {row.status === "live" && (
                            <span className="section-caption">{t("Live in production")}</span>
                          )}

                          {(row.status === "archived" || row.status === "rolled_back") && (
                            <span className="section-caption">
                              {row.deployed_at ? t("Last live {0}", formatTimestamp(row.deployed_at)) : t("History")}
                            </span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* AutoML Run History & Safeguards Table */}
      <section className="panel" aria-labelledby="runs-heading">
        <div className="section-header-inline">
          <h2 id="runs-heading" className="panel-title" style={{ margin: 0 }}>
            {t("AutoML Tuning History & Safeguards (")}{recent_runs.length})
          </h2>
          <span className="section-caption">{t("Every run stores auditable safeguard verification notes")}</span>
        </div>

        {recent_runs.length === 0 ? (
          <div className="state-box">
            {t("No AutoML runs recorded yet. Choose a target engine in Part 2 and click")} <strong>{t("Run AutoML Tuning")}</strong> {t("to evaluate your first candidate.")}
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>{t("Started")}</th>
                  <th>{t("Trigger")}</th>
                  <th>Status</th>
                  <th>{t("Safeguard")}</th>
                  <th>{t("Summary & Notes")}</th>
                </tr>
              </thead>
              <tbody>
                {recent_runs.map((run) => (
                  <tr key={run.id}>
                    <td className="mono-num">{formatTimestamp(run.started_at)}</td>
                    <td>{triggerReasonLabel(run.trigger_reason)}</td>
                    <td>
                      <span className={statusBadgeClass(run.status)}>{statusLabel(run.status)}</span>
                    </td>
                    <td>
                      <span className={run.safeguard_passed ? "badge badge-ready" : "badge badge-danger"}>
                        {run.safeguard_passed ? t("Safeguard passed") : t("Held")}
                      </span>
                    </td>
                    <td>{run.safeguard_notes || t("Recorded with no extra notes.")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
