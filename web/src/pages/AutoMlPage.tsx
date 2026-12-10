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
import { formatPercent, formatSeconds, formatTimestamp, statusBadgeClass, statusLabel } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
}

function qualityVerdictPlain(lowerBound: number | null, samples: number): string {
  if (samples === 0 || lowerBound === null) return "Belum ada sampel audit";
  if (samples < 30) return "Perlu lebih banyak pengecekan";
  if (lowerBound >= 0.95) return "Bisa diandalkan";
  if (lowerBound >= 0.85) return "Cukup baik, tetap dipantau";
  return "Perlu penyetelan ulang";
}

function triggerReasonLabel(reason: string): string {
  if (reason === "manual") return "Manual petugas";
  if (reason === "drift_alert") return "Peringatan drift";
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
      setError(err instanceof Error ? err.message : "Gagal memuat data AutoML dan registri model.");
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
        text: "Proses tuning AutoML selesai dijalankan. Kandidat model terbaru tercatat di Registri Model.",
      });
      await loadOverview();
    } catch (err) {
      setNotice({
        tone: "error",
        text: err instanceof Error ? err.message : "Gagal menjalankan tuning AutoML.",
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
        text: err instanceof Error ? err.message : "Tindakan gagal diproses server.",
      });
    } finally {
      setBusyAction(null);
    }
  }

  if (loading && !data) {
    return (
      <div className="state-box" role="status">
        Memuat status Drift Monitor, Label Store, Shadow Run, dan Registri Model...
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="state-box state-error" role="alert">
        <strong>Gagal memuat halaman AutoML & Model.</strong> {error}
        <div className="state-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()}>
            Muat ulang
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
    if (!canManage) return { ok: false, reason: "Akun tidak memiliki izin merilis model." };
    if (!row.golden_eval || !row.golden_eval.passed) {
      return {
        ok: false,
        reason: "Wajib lolos Gerbang 1 (Uji Data Emas dengan 0 nilai salah lolos) terlebih dahulu.",
      };
    }
    if (row.status !== "shadow") {
      return {
        ok: false,
        reason: "Wajib melewati Gerbang 2 (Shadow Run paralel) sebelum diterapkan ke Live.",
      };
    }
    const isCurrentShadow = shadow_summary.active_version_id === row.id;
    const shadowReady = isCurrentShadow
      ? shadow_summary.ready_to_promote
      : (row.shadow_metrics?.documents_compared ?? 0) > 0;
    if (!shadowReady) {
      return {
        ok: false,
        reason: "Menunggu hasil pembandingan Shadow Run mencukupi sebelum rilis ke Live.",
      };
    }
    return { ok: true, reason: "Siap diterapkan ke produksi." };
  }

  return (
    <div className="page-stack">
      <div className="page-intro">
        <div>
          <h1 className="page-title">AutoML, Drift & Rilis Model</h1>
          <p className="page-lead">
            Pantau pergeseran kualitas hasil baca, kelola Label Store dan tuning kandidat baru, lalu rilis lewat dua gerbang pengaman dengan rollback satu langkah.
          </p>
        </div>
        <button type="button" className="btn btn-sm" onClick={() => void loadOverview()} disabled={loading}>
          {loading ? "Menyegarkan..." : "Segarkan"}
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
          Akun aktif hanya memiliki akses baca. Tombol tuning, evaluasi gerbang, rilis, dan rollback dinonaktifkan.
        </div>
      )}

      {/* Bagian 2: Belajar (Drift Monitor + Label Store + Tuning AutoML) */}
      <section aria-labelledby="part-learn-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="part-learn-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              Bagian 2: Belajar (Drift Monitor, Label Store, dan Tuning AutoML)
            </h2>
            <p className="section-caption">
              Memantau apakah tingkat penahanan atau kesalahan audit meningkat, lalu menyetel ulang ambang dan konfigurasi kandidat dari label terverifikasi.
            </p>
          </div>
          <span className={statusBadgeClass(drift.status)}>Status Drift: {statusLabel(drift.status)}</span>
        </div>

        <div className="ml-two-col">
          {/* Drift Monitor Card */}
          <article className="panel">
            <div className="section-header-inline">
              <h3 className="panel-title" style={{ margin: 0 }}>
                Pemantau Pergeseran Kualitas (Drift Monitor)
              </h3>
              <span className={statusBadgeClass(drift.status)}>{statusLabel(drift.status)}</span>
            </div>

            <div className="drift-metrics-grid">
              <div className="mini-stat">
                <span className="mini-stat-label">Tingkat penahanan</span>
                <span className="mini-stat-val">{formatPercent(drift.flag_rate, 1)}</span>
                <span className="mini-stat-sub">Batas: {formatPercent(drift.flag_rate_threshold, 1)}</span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">Kesalahan spot check</span>
                <span className="mini-stat-val">{formatPercent(drift.audit_error_rate, 1)}</span>
                <span className="mini-stat-sub">
                  Batas: {formatPercent(drift.audit_error_threshold, 1)} ({drift.audit_samples} sampel)
                </span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">Kesimpulan kualitas</span>
                <span className="mini-stat-val" style={{ fontSize: "0.95rem" }}>
                  {qualityVerdictPlain(drift.bayesian_lower_bound_95, drift.audit_samples)}
                </span>
                <span className="mini-stat-sub">Dari audit acak petugas</span>
              </div>
            </div>

            {drift.trigger_reasons.length > 0 && (
              <div className="state-box state-attention" style={{ marginTop: "12px" }}>
                <strong>Alasan pemicu latih ulang:</strong>
                <ul style={{ margin: "6px 0 0", paddingLeft: "18px" }}>
                  {drift.trigger_reasons.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </div>
            )}

            <details className="tech-details" style={{ marginTop: "10px" }}>
              <summary>Rincian teknis statistik drift</summary>
              <dl>
                <div>
                  <dt>Batas bawah keyakinan 95% (Bayesian)</dt>
                  <dd className="mono-num">
                    {drift.bayesian_lower_bound_95 !== null
                      ? formatPercent(drift.bayesian_lower_bound_95, 2)
                      : "Belum cukup sampel"}
                  </dd>
                </div>
                <div>
                  <dt>Rekomendasi pemicu otomatis</dt>
                  <dd>{drift.should_trigger_retrain ? "Disarankan jalankan tuning AutoML" : "Belum perlu latih ulang"}</dd>
                </div>
              </dl>
            </details>
          </article>

          {/* Label Store + Trigger AutoML Card */}
          <article className="panel">
            <div className="section-header-inline">
              <h3 className="panel-title" style={{ margin: 0 }}>
                Label Store & Pemisahan Data Emas
              </h3>
              <span className="badge badge-brand">{label_store.total_labels} label</span>
            </div>

            <div className="split-bar" aria-hidden="true">
              <div className="split-bar-train" style={{ width: `${trainPct}%` }} />
              <div className="split-bar-golden" style={{ width: `${goldenPct}%` }} />
            </div>

            <div className="drift-metrics-grid">
              <div className="mini-stat">
                <span className="mini-stat-label">Data latih (Train)</span>
                <span className="mini-stat-val">{label_store.train_split_count}</span>
                <span className="mini-stat-sub">
                  {label_store.from_officer_review} tinjauan, {label_store.from_spot_check} spot check
                </span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">Data Emas terkunci</span>
                <span className="mini-stat-val">{label_store.golden_holdout_count}</span>
                <span className="mini-stat-sub">Khusus uji Gerbang 1</span>
              </div>
              <div className="mini-stat">
                <span className="mini-stat-label">Label terakhir</span>
                <span className="mini-stat-val" style={{ fontSize: "0.9rem" }}>
                  {formatTimestamp(label_store.latest_label_at)}
                </span>
                <span className="mini-stat-sub">Tercatat berversi</span>
              </div>
            </div>

            <p className="section-caption" style={{ marginTop: "10px" }}>
              <strong>Pengaman:</strong> {label_store.golden_safeguard}
            </p>

            <form onSubmit={(e) => void handleRunTrain(e)} className="train-form-row">
              <div className="field-group">
                <label htmlFor="automl-engine-select" className="field-label">
                  Mesin OCR target
                </label>
                <select
                  id="automl-engine-select"
                  className="field-select"
                  value={targetEngine}
                  disabled={!canManage || busyAction !== null}
                  onChange={(e) => setTargetEngine(e.target.value)}
                >
                  <option value="">Gunakan mesin aktif</option>
                  <option value="ppocrv5_mobile">PP-OCRv5 mobile</option>
                  <option value="ppocrv6_small">PP-OCRv6 small</option>
                  <option value="ppocrv6_medium">PP-OCRv6 medium</option>
                </select>
              </div>

              <div className="field-group">
                <label htmlFor="automl-reason-select" className="field-label">
                  Alasan pemicu
                </label>
                <select
                  id="automl-reason-select"
                  className="field-select"
                  value={triggerReason}
                  disabled={!canManage || busyAction !== null}
                  onChange={(e) => setTriggerReason(e.target.value as "manual" | "drift_alert")}
                >
                  <option value="manual">Tuning manual terjadwal</option>
                  <option value="drift_alert">Tindak lanjut peringatan drift</option>
                </select>
              </div>

              <button type="submit" className="btn btn-primary" disabled={!canManage || busyAction !== null}>
                {busyAction === "train" ? "Menjalankan Tuning..." : "Jalankan Tuning AutoML"}
              </button>
            </form>
          </article>
        </div>
      </section>

      {/* Bagian 3: Rilis dengan Dua Gerbang + Registri Model */}
      <section className="panel" aria-labelledby="part-release-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="part-release-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              Bagian 3: Rilis Model dengan Dua Gerbang Pengaman
            </h2>
            <p className="section-caption">
              Kandidat tidak pernah langsung menggantikan model produksi sebelum lulus Uji Data Emas dan Shadow Run paralel.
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
                  Rollback 1 Langkah
                </button>
              ) : (
                <>
                  <span className="section-caption" style={{ fontWeight: 600 }}>
                    Kembalikan ke versi aktif sebelumnya?
                  </span>
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    disabled={busyAction !== null}
                    onClick={() =>
                      void handleRowAction(
                        "rollback",
                        () => rollbackModelVersion(token),
                        "Model produksi berhasil dikembalikan 1 langkah ke versi sebelumnya."
                      )
                    }
                  >
                    {busyAction === "rollback" ? "Mengembalikan..." : "Ya, Rollback Sekarang"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={busyAction !== null}
                    onClick={() => setConfirmRollback(false)}
                  >
                    Batal
                  </button>
                </>
              )}
            </div>
          )}
        </div>

        {/* Visual 3-Stage Gate Stepper */}
        <div className="gate-stepper" aria-label="Tahapan gerbang rilis model">
          <div className="gate-step" data-state={gate1State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">Gerbang 1: Uji Data Emas</h3>
              <span
                className={
                  gate1State === "passed"
                    ? "badge badge-ready"
                    : gate1State === "blocked"
                      ? "badge badge-danger"
                      : "badge badge-neutral"
                }
              >
                {gate1State === "passed" ? "Lolos" : gate1State === "blocked" ? "Ditahan" : "Menunggu"}
              </span>
            </div>
            <p className="gate-step-desc">
              Syarat mutlak: <strong>0 nilai salah lolos</strong> pada paket uji Data Emas.
              {focusVersion?.golden_eval
                ? ` Kandidat ${focusVersion.version_tag}: ${focusVersion.golden_eval.auto_accepted}/${focusVersion.golden_eval.total_values} otomatis, ${focusVersion.golden_eval.wrong_values_passed} salah lolos.`
                : " Pilih kandidat di tabel di bawah lalu klik Uji Gerbang 1."}
            </p>
          </div>

          <div className="gate-step" data-state={gate2State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">Gerbang 2: Shadow Run</h3>
              <span
                className={
                  gate2State === "passed"
                    ? "badge badge-ready"
                    : gate2State === "active"
                      ? "badge badge-review"
                      : "badge badge-neutral"
                }
              >
                {gate2State === "passed" ? "Siap Rilis" : gate2State === "active" ? "Berjalan" : "Belum Aktif"}
              </span>
            </div>
            <p className="gate-step-desc">
              Berjalan sejajar tanpa mengubah hasil produksi.
              {shadow_summary.active_version_tag
                ? ` Versi ${shadow_summary.active_version_tag}: ${shadow_summary.documents_compared} dokumen dibanding, kesesuaian ${formatPercent(shadow_summary.mean_agreement_rate, 1)} (penahanan live ${formatPercent(shadow_summary.live_flag_rate, 1)} vs shadow ${formatPercent(shadow_summary.shadow_flag_rate, 1)}).`
                : " Mulai Shadow Run pada kandidat yang telah lolos Gerbang 1."}
            </p>
          </div>

          <div className="gate-step" data-state={gate3State}>
            <div className="gate-step-head">
              <h3 className="gate-step-title">Rilis Produksi & Rollback</h3>
              <span className="badge badge-ready">Aktif</span>
            </div>
            <p className="gate-step-desc">
              Versi live saat ini:{" "}
              <strong className="mono-num">{liveVersion?.version_tag ?? "-"}</strong>{" "}
              {liveVersion ? `(${engineLabel(liveVersion.ocr_engine)}, ambang ${liveVersion.review_threshold.toFixed(2)})` : ""}.
              {hasArchivedPrevious
                ? " Versi sebelumnya tersimpan sebagai arsip untuk rollback 1 langkah."
                : " Belum ada versi arsip sebelumnya."}
            </p>
          </div>
        </div>

        {/* Registri Model Table */}
        <h3 className="panel-title">Registri Model ({registry.length})</h3>
        {registry.length === 0 ? (
          <div className="state-box">
            Belum ada versi model tercatat di registri. Jalankan Tuning AutoML di atas untuk mendaftarkan versi kandidat.
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Versi</th>
                  <th>Mesin & Presisi</th>
                  <th className="num-right">Ambang</th>
                  <th>Status</th>
                  <th>Gerbang 1 (Data Emas)</th>
                  <th>Gerbang 2 (Shadow)</th>
                  <th className="num-right">Aksi</th>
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
                          {row.training_label_count} label · {formatTimestamp(row.created_at)}
                        </div>
                      </td>
                      <td>
                        <div style={{ fontWeight: 600 }}>{engineLabel(row.ocr_engine)}</div>
                        <div className="section-caption">
                          {row.precision.toUpperCase()}
                          {row.cascade_enabled ? " · Cascade aktif" : ""}
                        </div>
                      </td>
                      <td className="num-right mono-num">{row.review_threshold.toFixed(2)}</td>
                      <td>
                        <span className={statusBadgeClass(row.status)}>{statusLabel(row.status)}</span>
                      </td>
                      <td>
                        {row.golden_eval ? (
                          <div>
                            <span className={row.golden_eval.passed ? "badge badge-ready" : "badge badge-danger"}>
                              {row.golden_eval.passed ? "Lolos" : "Gagal"} ({row.golden_eval.wrong_values_passed} salah)
                            </span>
                            <div className="section-caption" style={{ marginTop: "3px" }}>
                              {row.golden_eval.auto_accepted}/{row.golden_eval.total_values} otomatis
                              {row.golden_eval.avg_ms ? ` · ${formatSeconds(row.golden_eval.avg_ms, 2)}` : ""}
                            </div>
                          </div>
                        ) : (
                          <span className="section-caption">Belum diuji</span>
                        )}
                      </td>
                      <td>
                        {row.shadow_metrics ? (
                          <div>
                            <strong>{row.shadow_metrics.documents_compared} dokumen</strong>
                            <div className="section-caption">
                              Cocok: {formatPercent(row.shadow_metrics.mean_agreement_rate, 1)}
                            </div>
                          </div>
                        ) : (
                          <span className="section-caption">Belum jalan</span>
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
                                    `Evaluasi Gerbang 1 untuk ${row.version_tag} selesai.`
                                  )
                                }
                              >
                                {busyAction === `eval-${row.id}` ? "Menguji..." : "Uji Gerbang 1"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-sm"
                                disabled={!canManage || !gate1Passed || busyAction !== null}
                                title={
                                  gate1Passed
                                    ? "Jalankan Shadow Run paralel tanpa mengubah hasil produksi"
                                    : "Loloskan Uji Gerbang 1 (0 nilai salah lolos) terlebih dahulu"
                                }
                                onClick={() =>
                                  void handleRowAction(
                                    `shadow-${row.id}`,
                                    () => startShadowRun(token, row.id),
                                    `Shadow Run untuk ${row.version_tag} diaktifkan.`
                                  )
                                }
                              >
                                {busyAction === `shadow-${row.id}` ? "Memulai..." : "Mulai Shadow Run"}
                              </button>
                              <button
                                type="button"
                                className="btn btn-primary btn-sm"
                                disabled
                                title={deployCheck.reason}
                              >
                                Terapkan ke Live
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
                                    `Evaluasi ulang Gerbang 1 untuk ${row.version_tag} selesai.`
                                  )
                                }
                              >
                                {busyAction === `eval-${row.id}` ? "Menguji..." : "Uji Gerbang 1"}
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
                                    `Versi ${row.version_tag} kini aktif sebagai model Live.`
                                  )
                                }
                              >
                                {busyAction === `deploy-${row.id}` ? "Menerapkan..." : "Terapkan ke Live"}
                              </button>
                            </>
                          )}

                          {row.status === "live" && (
                            <span className="section-caption">Aktif di produksi</span>
                          )}

                          {(row.status === "archived" || row.status === "rolled_back") && (
                            <span className="section-caption">
                              {row.deployed_at ? `Pernah aktif ${formatTimestamp(row.deployed_at)}` : "Riwayat"}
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

      {/* Riwayat AutoML & Safeguard Table */}
      <section className="panel" aria-labelledby="runs-heading">
        <div className="section-header-inline">
          <h2 id="runs-heading" className="panel-title" style={{ margin: 0 }}>
            Riwayat Tuning AutoML & Catatan Pengaman ({recent_runs.length})
          </h2>
          <span className="section-caption">Setiap proses tuning menyimpan bukti pemeriksaan safeguard</span>
        </div>

        {recent_runs.length === 0 ? (
          <div className="state-box">
            Belum ada riwayat tuning AutoML. Pilih mesin target di Bagian 2 lalu klik <strong>Jalankan Tuning AutoML</strong> untuk memulai evaluasi kandidat pertama.
          </div>
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Waktu Mulai</th>
                  <th>Pemicu</th>
                  <th>Status</th>
                  <th>Safeguard</th>
                  <th>Ringkasan & Catatan</th>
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
                        {run.safeguard_passed ? "Lolos pengaman" : "Tertahan"}
                      </span>
                    </td>
                    <td>{run.safeguard_notes || "Tercatat tanpa catatan tambahan."}</td>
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
