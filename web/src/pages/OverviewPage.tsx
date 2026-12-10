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
    label: "Linear (loket)",
    note: "Satu dokumen diunggah dan ditunggu sampai selesai sebelum berkas berikutnya dikirim.",
  },
  serial: {
    label: "Serial (antrean 1 worker)",
    note: "Banyak dokumen dikirim sekaligus ke antrean, lalu dibaca berurutan oleh satu worker.",
  },
  paralel: {
    label: "Paralel (multi-worker)",
    note: "Batch masuk antrean dan dibaca serentak sesuai jumlah worker yang muat di memori GPU.",
  },
};

const SERVER_INFO: Record<
  TargetServerSim,
  { label: string; vramLabel: string; parallelFactor: number; note: string; isMeasuredBase: boolean }
> = {
  rtx3050: {
    label: "Laptop uji RTX 3050 (4 GB)",
    vramLabel: "4 GB VRAM",
    parallelFactor: 1.4,
    note: "Perangkat acuan terukur lokal (1 worker utama, batas aman 4 GB VRAM).",
    isMeasuredBase: true,
  },
  l40s: {
    label: "Server 1x L40S (48 GB)",
    vramLabel: "48 GB VRAM",
    parallelFactor: 6,
    note: "Proyeksi 6 aliran baca paralel dalam 48 GB VRAM untuk batch harian kantor pusat.",
    isMeasuredBase: false,
  },
  h100: {
    label: "Server 1x H100 (80 GB)",
    vramLabel: "80 GB VRAM",
    parallelFactor: 12,
    note: "Proyeksi 12 aliran baca paralel dalam 80 GB VRAM untuk beban puncak volume besar.",
    isMeasuredBase: false,
  },
};

function formatHumanDurationSec(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds <= 0) return "< 1 detik";
  if (totalSeconds < 60) {
    return `${Math.round(totalSeconds).toLocaleString("id-ID")} detik`;
  }
  const minutes = Math.floor(totalSeconds / 60);
  const remSec = Math.round(totalSeconds % 60);
  if (minutes < 60) {
    return remSec > 0 ? `${minutes} menit ${remSec} detik` : `${minutes} menit`;
  }
  const hours = totalSeconds / 3600;
  return `${hours.toLocaleString("id-ID", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} jam`;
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
      setError(err instanceof Error ? err.message : "Gagal memuat ringkasan operasional.");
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
        ? `laju uji 60 dokumen (${formatSeconds(measuredBenchMs, 2)}/dokumen)`
        : measuredLiveMs !== null
          ? `rata-rata ruang kerja (${formatSeconds(measuredLiveMs, 2)}/dokumen)`
          : "asumsi acuan 0,30 detik/dokumen";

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
        Memuat ringkasan operasional, status antrean, dan data uji lokal...
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="state-box state-error" role="alert">
        <strong>Gagal memuat ringkasan operasional.</strong> {error}
        <div className="state-actions">
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()}>
            Muat ulang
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
    synth.available && synth.ms_per_document ? "hasil uji 60 dokumen" : "rata-rata dokumen di ruang kerja";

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
          <h1 className="page-title">Ringkasan Operasional</h1>
          <p className="page-lead">
            Pantau antrean dokumen, beban tinjauan petugas, ketepatan pembacaan terukur, serta proyeksi kapasitas pemrosesan lokal.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button type="button" className="btn btn-sm" onClick={() => void loadOverview()} disabled={loading}>
            {loading ? "Menyegarkan..." : "Segarkan"}
          </button>
          {allowedPages.includes("dokumen") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("dokumen")}>
              Unggah & Baca Dokumen
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="state-box state-error" role="alert">
          Gagal menyegarkan data terbaru: {error}
        </div>
      )}

      {/* Section 1: Slide 1 Executive KPI Strip */}
      <section aria-label="Ringkasan angka utama">
        <div className="kpi-strip">
          <article className="kpi-cell">
            <span className="kpi-label">Dokumen & Antrean</span>
            <span className="kpi-value">{queue.total_documents.toLocaleString("id-ID")}</span>
            <p className="kpi-sub">
              {queue.ready} siap dipakai, {queue.needs_review} perlu dicek
              {activeInFlight > 0 ? `, ${activeInFlight} sedang diproses` : `, ${queue.total_pages} halaman`}.
            </p>
          </article>

          <article className="kpi-cell kpi-cell-priority">
            <span className="kpi-label">Tingkat Tinjauan Petugas</span>
            <span className="kpi-value">
              {review_metrics.review_rate !== null ? formatPercent(review_metrics.review_rate, 1) : "-"}
            </span>
            <p className="kpi-sub">
              {openFlagged > 0
                ? `${openFlagged} nilai masih menunggu verifikasi petugas.`
                : "Belum ada nilai terbuka yang menunggu pengecekan."}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">Ketepatan Uji Data</span>
            <span className="kpi-value">
              {synth.available && synth.values_checked
                ? `${synth.auto_correct ?? 0} / ${synth.values_checked}`
                : "-"}
            </span>
            <p className="kpi-sub">
              {synth.available
                ? `Otomatis tepat dengan ${synth.wrong_passed ?? 0} nilai salah lolos pada ${synth.documents ?? 0} dokumen uji.`
                : "Berkas hasil uji 60 dokumen belum tersedia di server ini."}
            </p>
          </article>

          <article className="kpi-cell">
            <span className="kpi-label">Kecepatan Baca</span>
            <span className="kpi-value">{speedMs !== null ? formatSeconds(speedMs, 2) : "-"}</span>
            <p className="kpi-sub">
              {speedMs !== null
                ? `Per dokumen (${speedSourceLabel}), ${engineLabel(loop_status.live_ocr_engine)} di ${deviceLabel(loop_status.live_ocr_device)} ${loop_status.live_ocr_precision.toUpperCase()}.`
                : `Model aktif: ${engineLabel(loop_status.live_ocr_engine)} (${deviceLabel(loop_status.live_ocr_device)}).`}
            </p>
          </article>
        </div>

        <div className="priority-callout" style={{ marginTop: "14px" }}>
          <div className="priority-callout-copy">
            <strong>Prioritas operasional utama: menurunkan porsi dokumen yang harus dicek petugas</strong>
            <span>
              Mesin OCR lokal sudah membaca di kisaran sepersekian detik per dokumen. Penghematan waktu terbesar berasal dari memperkecil antrean tinjauan sambil menjaga 0 nilai salah lolos.
            </span>
          </div>
          {allowedPages.includes("tinjauan") && (
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
              {openFlagged > 0 ? `Buka Antrean Tinjauan (${openFlagged})` : "Buka Tinjauan & Audit"}
            </button>
          )}
        </div>
      </section>

      {/* Section 2: 3-Part Architecture Flow (1 Baca -> 2 Belajar -> 3 Rilis) */}
      <section className="panel" aria-labelledby="loop-flow-heading">
        <div className="section-header-inline">
          <div>
            <h2 id="loop-flow-heading" className="panel-title" style={{ marginBottom: "2px" }}>
              Siklus Kerja 3 Bagian: Baca, Belajar, dan Rilis
            </h2>
            <p className="section-caption">
              Setiap dokumen masuk dibaca secara lokal, koreksi petugas disimpan ke Label Store, lalu pembaruan model melewati dua gerbang sebelum aktif.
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
                <h3 className="loop-card-title">Baca Dokumen</h3>
              </div>
              <p className="loop-card-desc">
                Memisahkan PDF teks asli dan hasil pindai, membaca dengan OCR lokal, mengekstrak kolom penting, lalu menahan nilai yang meragukan.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Dokumen siap dipakai</dt>
                <dd>{queue.ready}</dd>
              </div>
              <div>
                <dt>Antre / diproses</dt>
                <dd>{activeInFlight}</dd>
              </div>
              <div>
                <dt>Worker aktif</dt>
                <dd>{queue.active_workers}</dd>
              </div>
            </dl>
            {allowedPages.includes("dokumen") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("dokumen")}>
                Buka Halaman Dokumen
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">2</span>
                <h3 className="loop-card-title">Belajar dari Petugas</h3>
              </div>
              <p className="loop-card-desc">
                Nilai ragu dan sampel spot check acak dicek oleh petugas bank, lalu dicatat berversi ke Label Store tanpa menyentuh Data Emas.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Menunggu dicek</dt>
                <dd>{openFlagged} nilai</dd>
              </div>
              <div>
                <dt>Label terverifikasi</dt>
                <dd>{loop_status.label_store_count}</dd>
              </div>
              <div>
                <dt>Sampel audit acak</dt>
                <dd>
                  {review_metrics.audit_samples_checked} ({review_metrics.audit_errors_found} koreksi)
                </dd>
              </div>
            </dl>
            {allowedPages.includes("tinjauan") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                Buka Tinjauan & Audit
              </button>
            )}
          </article>

          <article className="loop-card">
            <div>
              <div className="loop-card-head">
                <span className="loop-step-num" aria-hidden="true">3</span>
                <h3 className="loop-card-title">Rilis Dua Gerbang</h3>
              </div>
              <p className="loop-card-desc">
                Kandidat baru wajib lolos Uji Data Emas (0 nilai salah lolos) dan Shadow Run paralel sebelum diaktifkan, dengan rollback 1 langkah.
              </p>
            </div>
            <dl className="loop-metrics">
              <div>
                <dt>Versi aktif</dt>
                <dd className="mono-num">{loop_status.live_model_version}</dd>
              </div>
              <div>
                <dt>Data Emas terkunci</dt>
                <dd>{loop_status.golden_set_count}</dd>
              </div>
              <div>
                <dt>Status Shadow Run</dt>
                <dd>{loop_status.shadow_active ? "Sedang berjalan" : "Tidak aktif"}</dd>
              </div>
            </dl>
            {allowedPages.includes("siklus") && (
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                Kelola AutoML & Model
              </button>
            )}
          </article>
        </div>

        <details className="tech-details" style={{ marginTop: "12px" }}>
          <summary>Rincian perangkat keras & mode offline</summary>
          <dl>
            <div>
              <dt>Prosesor</dt>
              <dd>
                {hardware.cpu_name} ({hardware.cpu_threads} thread)
              </dd>
            </div>
            <div>
              <dt>Memori RAM</dt>
              <dd>{hardware.ram_total_gb} GB</dd>
            </div>
            <div>
              <dt>Kartu grafis (GPU)</dt>
              <dd>
                {hardware.gpu_name
                  ? `${hardware.gpu_name} (${hardware.gpu_vram_total_mb ?? "-"} MB VRAM)`
                  : "Tidak terdeteksi (mode CPU)"}
              </dd>
            </div>
            <div>
              <dt>Ambang tinjauan aktif</dt>
              <dd className="mono-num">{loop_status.live_review_threshold.toFixed(2)}</dd>
            </div>
            <div>
              <dt>Mode jaringan</dt>
              <dd>{hardware.offline_mode ? "Offline penuh (hanya loopback lokal)" : "Lokal"}</dd>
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
                Sebaran {synth.values_checked ?? 0} Nilai Uji: Berapa yang Langsung Tepat?
              </h2>
              <p className="section-caption">
                Setiap kotak mewakili 1 nilai terukur pada paket uji {synth.documents ?? 60} dokumen (KTP, KK, NPWP, dan sertifikat).
              </p>
            </div>
            <span className="badge badge-measured">Terukur</span>
          </div>

          {synth.available && waffleCells.length > 0 ? (
            <div className="waffle-wrap">
              <div
                className="waffle-grid"
                role="img"
                aria-label={`Grid ${waffleCells.length} nilai uji: ${synth.auto_correct ?? 0} langsung tepat otomatis, ${synth.reviewed_correct ?? 0} tepat setelah dicek petugas, ${synth.held ?? 0} ditahan, ${synth.wrong_passed ?? 0} salah lolos.`}
              >
                {waffleCells.map((kind, idx) => (
                  <span key={idx} className="waffle-cell" data-kind={kind} />
                ))}
              </div>

              <ul className="waffle-legend">
                <li>
                  <span className="waffle-swatch" data-kind="auto" aria-hidden="true" />
                  <span>
                    Otomatis tepat: <strong>{synth.auto_correct ?? 0}</strong> (
                    {formatPercent((synth.auto_correct ?? 0) / waffleCells.length, 1)})
                  </span>
                </li>
                <li>
                  <span className="waffle-swatch" data-kind="reviewed" aria-hidden="true" />
                  <span>
                    Dicek petugas dan tepat: <strong>{synth.reviewed_correct ?? 0}</strong>
                  </span>
                </li>
                {(synth.held ?? 0) > 0 && (
                  <li>
                    <span className="waffle-swatch" data-kind="held" aria-hidden="true" />
                    <span>
                      Ditahan untuk verifikasi: <strong>{synth.held ?? 0}</strong>
                    </span>
                  </li>
                )}
                <li>
                  <span className="waffle-swatch" data-kind="wrong" aria-hidden="true" />
                  <span>
                    Salah lolos: <strong>{synth.wrong_passed ?? 0}</strong>
                  </span>
                </li>
              </ul>
            </div>
          ) : (
            <div className="state-box">
              Data benchmark 60 dokumen belum ditemukan di server lokal. Jalankan skrip benchmark membaca untuk mengisi sebaran nilai uji.
            </div>
          )}

          {realScans.available && (
            <div className="real-scan-note" style={{ marginTop: "16px" }}>
              <strong>
                Uji pindaian dokumen nyata ({realScans.documents} berkas, {realScans.pages} halaman)
              </strong>
              <span>
                {realScans.ready ?? 0} berkas langsung siap dipakai, {realScans.needs_review ?? 0} berkas ditahan untuk dicek petugas
                {realScans.ms_per_page ? `, laju ${formatSeconds(realScans.ms_per_page, 2)} per halaman` : ""}
                {realScans.seconds_total ? ` (total ${realScans.seconds_total.toLocaleString("id-ID", { maximumFractionDigits: 1 })} detik)` : ""}.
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
                  Optimasi Kecepatan Baca per Dokumen
                </h2>
                <p className="section-caption">
                  Perbandingan waktu baca rata-rata per dokumen pada mesin uji lokal tanpa mengorbankan batas 0 salah lolos.
                </p>
              </div>
              <span className="badge badge-measured">Terukur</span>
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
                          <strong>{formatSeconds(row.ms_per_doc, 2)}</strong> ({row.auto_correct} tepat, {row.wrong_passed} salah lolos)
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
                      <strong>{formatSeconds(speedMs, 2)}</strong> per dokumen
                    </span>
                  </div>
                  <div className="bar-track" aria-hidden="true">
                    <div className="bar-fill bar-fill-best" style={{ width: "36%" }} />
                  </div>
                </div>
              </div>
            ) : (
              <div className="state-box">Belum ada data kecepatan terukur. Unggah dokumen atau jalankan benchmark untuk merekam durasi baca.</div>
            )}
          </section>

          <section className="panel" aria-labelledby="vram-heading">
            <div className="section-header-inline">
              <div>
                <h2 id="vram-heading" className="panel-title" style={{ marginBottom: "2px" }}>
                  Batas Memori GPU {Math.round(vramCapMb / 1024)} GB
                </h2>
                <p className="section-caption">
                  Alokasi memori OCR dan model visual lokal dijaga di bawah kapasitas kartu grafis {vramCapMb.toLocaleString("id-ID")} MB.
                </p>
              </div>
              <span className="badge badge-measured">Terukur</span>
            </div>

            <div className="vram-bars">
              <div className="bar-row">
                <div className="bar-row-top">
                  <span className="bar-row-label">Batas kerja mesin OCR lokal</span>
                  <span className="bar-row-meta">
                    <strong>{hardware.ocr_vram_limit_mb.toLocaleString("id-ID")} MB</strong> ({ocrVramPct}%)
                  </span>
                </div>
                <div className="bar-track" aria-hidden="true">
                  <div className="bar-fill bar-fill-ok" style={{ width: `${ocrVramPct}%` }} />
                </div>
              </div>

              {hardware.vlm_vram_measured_mb !== null && vlmVramPct !== null && (
                <div className="bar-row">
                  <div className="bar-row-top">
                    <span className="bar-row-label">Model visual lokal (opsional)</span>
                    <span className="bar-row-meta">
                      <strong>{hardware.vlm_vram_measured_mb.toLocaleString("id-ID")} MB</strong> ({vlmVramPct}%)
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
                <span>Batas perangkat: {vramCapMb.toLocaleString("id-ID")} MB</span>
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
              Simulator Kapasitas Batch dan Beban Tinjauan
            </h2>
            <p className="section-caption">
              Proyeksi dari {simulation.baseSource}. Semua angka di kotak hasil adalah estimasi rumus, bukan uji langsung pada server tujuan.
            </p>
          </div>
          <span className="badge badge-projected">Estimasi dari laju terukur</span>
        </div>

        <div className="sim-grid">
          <div className="sim-controls">
            <div className="sim-control-block">
              <span className="field-label">1. Jumlah dokumen dalam satu batch</span>
              <div className="sim-btn-row" role="group" aria-label="Pilih volume dokumen">
                {VOLUME_PRESETS.map((vol) => (
                  <button
                    key={vol}
                    type="button"
                    className="btn btn-sm"
                    aria-pressed={simVolume === vol}
                    onClick={() => setSimVolume(vol)}
                  >
                    {vol.toLocaleString("id-ID")} PDF
                  </button>
                ))}
              </div>
            </div>

            <div className="sim-control-block">
              <span className="field-label">2. Cara unggah dan antrean</span>
              <div className="sim-btn-row" role="group" aria-label="Pilih cara unggah">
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
              <span className="field-label">3. Perangkat target</span>
              <div className="sim-btn-row" role="group" aria-label="Pilih perangkat target">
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
                4. Asumsi tingkat tinjauan petugas: <strong>{simReviewPct}%</strong> ({simulation.docsHeld.toLocaleString("id-ID")} dari {simVolume.toLocaleString("id-ID")} berkas ditahan)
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
                Geser untuk melihat dampak penurunan tingkat tinjauan terhadap jam kerja petugas.
              </span>
            </div>
          </div>

          <div className="sim-results" aria-live="polite">
            <div className="sim-result-card">
              <div className="sim-result-label">
                <span>Estimasi waktu baca mesin</span>
                <span className="badge badge-projected">Estimasi</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.machineSeconds)}</div>
              <p className="sim-result-note">
                Laju efektif {formatSeconds(simulation.effectiveMsPerDoc, 2)} per dokumen pada {simulation.server.label} ({MODE_INFO[simMode].label}).
              </p>
            </div>

            <div className="sim-result-card sim-result-card-accent">
              <div className="sim-result-label">
                <span>Estimasi jam kerja tinjauan petugas</span>
                <span className="badge badge-projected">Asumsi 20 dtk/berkas</span>
              </div>
              <div className="sim-result-value">{formatHumanDurationSec(simulation.officerSeconds)}</div>
              <p className="sim-result-note">
                {simulation.docsHeld.toLocaleString("id-ID")} dokumen perlu dicek dari {simVolume.toLocaleString("id-ID")} PDF pada tingkat tinjauan {simReviewPct}%.
              </p>
            </div>

            <div className="state-box">
              <strong>Hambatan utama pada skenario ini:</strong>{" "}
              {simulation.officerDominates
                ? `Waktu tinjauan petugas (${formatHumanDurationSec(simulation.officerSeconds)}) lebih lama daripada waktu baca mesin (${formatHumanDurationSec(simulation.machineSeconds)}). Menurunkan porsi tinjauan melalui AutoML memberi penghematan terbesar.`
                : `Waktu baca mesin (${formatHumanDurationSec(simulation.machineSeconds)}) mendominasi. Beralih ke antrean paralel atau server VRAM lebih besar mempercepat penyelesaian batch.`}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
