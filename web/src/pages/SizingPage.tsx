import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  calculateSizingApi,
  downloadBenchmarkCsv,
  fetchBenchmarkCatalog,
} from "../api/client";

interface Props {
  token: string;
}

interface MatrixRow {
  run_id: string;
  configuration_id: string;
  experiment_type?: string;
  hardware: string;
  hardware_variant?: string;
  vram_available_mib?: number;
  model: string;
  runtime: string;
  pages_corpus?: number;
  scan_ratio: number;
  concurrency: number;
  ocr_active: boolean;
  n_samples: number;
  status_label: "TERUKUR" | "PROYEKSI" | "BELUM DIUJI";
  chat_p95_ms: number | null;
  goodput_rps: number | null;
  scan_pages_per_hour: number | null;
  ingest_total_pages_per_hour?: number | null;
  peak_vram_mib: number | null;
  basis_note?: string;
  vram_screening?: {
    weights_gib: number;
    kv_cache_gib: number;
    runtime_buffer_gib: number;
    estimated_total_vram_gib: number;
    usable_vram_gib: number;
    fits_memory_budget: boolean;
  };
}

interface CalcForm {
  dokumen_per_hari: number;
  rata_rata_halaman_per_dokumen: number;
  proporsi_scan: number;
  jendela_ingest_jam: number;
  faktor_waktu_efektif: number;
  headroom: number;
  request_di_menit_sibuk: number;
  target_p95_ms: number;
}

const DEFAULT_CALC: CalcForm = {
  dokumen_per_hari: 600,
  rata_rata_halaman_per_dokumen: 4,
  proporsi_scan: 0.35,
  jendela_ingest_jam: 8,
  faktor_waktu_efektif: 0.85,
  headroom: 0.25,
  request_di_menit_sibuk: 24,
  target_p95_ms: 3000,
};

function labelBadgeClass(label: string): string {
  if (label === "TERUKUR") return "badge badge-measured";
  if (label === "PROYEKSI") return "badge badge-projected";
  return "badge badge-untested";
}

export function SizingPage({ token }: Props) {
  const [rows, setRows] = useState<MatrixRow[]>([]);
  const [allHardwareNames, setAllHardwareNames] = useState<string[]>([]);
  const [presets, setPresets] = useState<Record<string, { label: string; input: CalcForm }>>({});
  const [arrivalCurve, setArrivalCurve] = useState<Array<Record<string, unknown>>>([]);
  const [ingestStages, setIngestStages] = useState<Record<string, unknown>>({});
  const [hostEnv, setHostEnv] = useState<Record<string, unknown> | null>(null);

  const [filterHw, setFilterHw] = useState<string>("all");
  const [filterModel, setFilterModel] = useState<string>("");
  const [filterStatus, setFilterStatus] = useState<string>("all");
  const [filterPages, setFilterPages] = useState<string>("");
  const [filterScanRatio, setFilterScanRatio] = useState<string>("");
  const [filterOcr, setFilterOcr] = useState<string>("all");
  const [filterConc, setFilterConc] = useState<string>("");

  const [loadingCatalog, setLoadingCatalog] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  const [calcInput, setCalcInput] = useState<CalcForm>(DEFAULT_CALC);
  const [calcLoading, setCalcLoading] = useState(false);
  const [calcError, setCalcError] = useState<string | null>(null);
  const [calcResult, setCalcResult] = useState<{
    targets: Record<string, number>;
    profile_evaluations: Array<Record<string, unknown>>;
  } | null>(null);

  const loadCatalog = useCallback(
    async (params: Record<string, string>) => {
      setLoadingCatalog(true);
      setCatalogError(null);
      try {
        const data = await fetchBenchmarkCatalog(token, params);
        const fetchedRows = (data.rows || []) as MatrixRow[];
        setRows(fetchedRows);
        const profiles = (data.gpu_profiles || {}) as Record<string, unknown>;
        setAllHardwareNames(Object.keys(profiles));
        setPresets((data.preset_scenarios || {}) as Record<string, { label: string; input: CalcForm }>);
        setArrivalCurve((data.arrival_rate_curve || []) as Array<Record<string, unknown>>);
        setIngestStages((data.ingest_stage_breakdown || {}) as Record<string, unknown>);
        setHostEnv((data.host_environment || null) as Record<string, unknown> | null);
      } catch (err) {
        setCatalogError(err instanceof Error ? err.message : "Gagal memuat matriks benchmark kapasitas.");
      } finally {
        setLoadingCatalog(false);
      }
    },
    [token]
  );

  const runCalculation = useCallback(
    async (formValues: CalcForm) => {
      setCalcLoading(true);
      setCalcError(null);
      try {
        const res = await calculateSizingApi(token, formValues as unknown as Record<string, number>);
        setCalcResult({
          targets: (res.targets || {}) as Record<string, number>,
          profile_evaluations: (res.profile_evaluations || []) as Array<Record<string, unknown>>,
        });
      } catch (err) {
        setCalcError(err instanceof Error ? err.message : "Perhitungan kapasitas gagal.");
      } finally {
        setCalcLoading(false);
      }
    },
    [token]
  );

  useEffect(() => {
    void loadCatalog({});
    void runCalculation(DEFAULT_CALC);
  }, [loadCatalog, runCalculation]);

  function handleFilterSubmit(e: FormEvent) {
    e.preventDefault();
    void loadCatalog({
      hardware: filterHw,
      model: filterModel.trim(),
      status_label: filterStatus,
      pages_corpus: filterPages.trim(),
      scan_ratio: filterScanRatio.trim(),
      ocr_active: filterOcr,
      concurrency: filterConc.trim(),
    });
  }

  function handleResetFilters() {
    setFilterHw("all");
    setFilterModel("");
    setFilterStatus("all");
    setFilterPages("");
    setFilterScanRatio("");
    setFilterOcr("all");
    setFilterConc("");
    void loadCatalog({});
  }

  function handleCalcSubmit(e: FormEvent) {
    e.preventDefault();
    void runCalculation(calcInput);
  }

  const measuredRtxRows = rows.filter((r) => r.status_label === "TERUKUR" && r.goodput_rps !== null);
  const bestMeasuredGoodput = measuredRtxRows.reduce((acc, r) => Math.max(acc, Number(r.goodput_rps || 0)), 0);
  const targetGoodputWithHeadroom = Number(calcResult?.targets?.target_chat_rps_with_headroom || 0.5);
  const chartMax = Math.max(bestMeasuredGoodput, targetGoodputWithHeadroom, 0.5) * 1.2;

  const standaloneIngest = (ingestStages.standalone_ingest || null) as Record<string, unknown> | null;
  const concurrentIngest = (ingestStages.concurrent_with_chat || null) as Record<string, unknown> | null;
  const standaloneStageMs = (standaloneIngest?.stage_ms || null) as Record<string, unknown> | null;

  return (
    <div>
      <div className="page-intro">
        <div>
          <h1 className="page-title">Matriks Benchmark Perangkat dan Kalkulator Kapasitas Server</h1>
          <p className="page-lead">
            Membaca berkas matriks JSON/CSV tunggal yang sama dengan laporan PDF. Memisahkan pengukuran nyata RTX 3050 4 GB
            (<code>TERUKUR</code>), screening memori KV-cache dan target validasi pilot (<code>PROYEKSI</code>), serta
            performa server L4/L40/H100 yang belum diuji langsung (<code>BELUM DIUJI</code>) tanpa ekstrapolasi rasio FLOPS/VRAM.
          </p>
        </div>
        <div>
          <button type="button" className="btn" onClick={() => void downloadBenchmarkCsv(token)}>
            Unduh Matriks CSV
          </button>
        </div>
      </div>

      {hostEnv && (
        <div className="kpi-strip">
          <div className="panel-subtle">
            <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>GPU Host Terverifikasi</div>
            <div style={{ fontWeight: 700, marginTop: "2px" }}>
              {String(hostEnv.gpu_detected || "NVIDIA GeForce RTX 3050 Laptop GPU, 4096 MiB")}
            </div>
            <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
              {String(hostEnv.gpu_partition_or_vm || "Dedicated Laptop GPU")}
            </div>
          </div>
          <div className="panel-subtle">
            <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>CPU, OS, dan RAM Host</div>
            <div style={{ fontWeight: 700, marginTop: "2px" }}>
              {String(hostEnv.os || "Windows")} ({String(hostEnv.cpu_logical_cores || "-")} thread logis)
            </div>
            <div className="mono-num" style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
              RAM Sistem: {String(hostEnv.ram_total_gib || 16)} GiB
            </div>
          </div>
          <div className="panel-subtle">
            <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>Pemisahan Bottleneck Terukur</div>
            <div style={{ fontWeight: 700, marginTop: "2px" }}>OCR terikat CPU, Chat terikat VRAM 4 GB</div>
            <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }}>
              GPU lebih besar menaikkan concurrency LLM, bukan otomatis kapasitas OCR CPU
            </div>
          </div>
        </div>
      )}

      <div className="split-sizing">
        <section className="panel" aria-labelledby="sizing-calc-heading">
          <h2 id="sizing-calc-heading" className="panel-title">
            Kalkulator Kapasitas Beban Kerja (Rumus A8)
          </h2>

          {Object.keys(presets).length > 0 && (
            <div style={{ marginBottom: "14px" }}>
              <div style={{ fontSize: "0.83rem", fontWeight: 600, marginBottom: "6px" }}>Muat Skenario Beban Klien:</div>
              <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
                {Object.entries(presets).map(([key, sc]) => (
                  <button
                    key={key}
                    type="button"
                    className="btn"
                    onClick={() => {
                      setCalcInput(sc.input);
                      void runCalculation(sc.input);
                    }}
                  >
                    Beban {key.charAt(0).toUpperCase() + key.slice(1)}
                  </button>
                ))}
              </div>
            </div>
          )}

          <form onSubmit={handleCalcSubmit} style={{ display: "grid", gap: "10px" }}>
            <div className="field-group">
              <label htmlFor="inp-doc-day" className="field-label">
                Dokumen per Hari
              </label>
              <input
                id="inp-doc-day"
                type="number"
                min={1}
                step="any"
                className="field-input mono-num"
                value={calcInput.dokumen_per_hari}
                onChange={(e) => setCalcInput({ ...calcInput, dokumen_per_hari: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-pages-doc" className="field-label">
                Rata-rata Halaman per Dokumen
              </label>
              <input
                id="inp-pages-doc"
                type="number"
                min={1}
                step="any"
                className="field-input mono-num"
                value={calcInput.rata_rata_halaman_per_dokumen}
                onChange={(e) => setCalcInput({ ...calcInput, rata_rata_halaman_per_dokumen: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-scan-ratio" className="field-label">
                Proporsi Scan OCR (0.0 sampai 1.0)
              </label>
              <input
                id="inp-scan-ratio"
                type="number"
                min={0}
                max={1}
                step={0.05}
                className="field-input mono-num"
                value={calcInput.proporsi_scan}
                onChange={(e) => setCalcInput({ ...calcInput, proporsi_scan: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-window-hours" className="field-label">
                Jendela Ingest Harian (Jam)
              </label>
              <input
                id="inp-window-hours"
                type="number"
                min={0.5}
                max={24}
                step={0.5}
                className="field-input mono-num"
                value={calcInput.jendela_ingest_jam}
                onChange={(e) => setCalcInput({ ...calcInput, jendela_ingest_jam: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-eff-factor" className="field-label">
                Faktor Waktu Efektif (0.1 sampai 1.0)
              </label>
              <input
                id="inp-eff-factor"
                type="number"
                min={0.2}
                max={1}
                step={0.05}
                className="field-input mono-num"
                value={calcInput.faktor_waktu_efektif}
                onChange={(e) => setCalcInput({ ...calcInput, faktor_waktu_efektif: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-headroom" className="field-label">
                Headroom Kapasitas (contoh: 0.25 = +25%)
              </label>
              <input
                id="inp-headroom"
                type="number"
                min={0}
                max={3}
                step={0.05}
                className="field-input mono-num"
                value={calcInput.headroom}
                onChange={(e) => setCalcInput({ ...calcInput, headroom: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-rpm" className="field-label">
                Request Chat di Menit Sibuk (req/menit)
              </label>
              <input
                id="inp-rpm"
                type="number"
                min={0}
                step="any"
                className="field-input mono-num"
                value={calcInput.request_di_menit_sibuk}
                onChange={(e) => setCalcInput({ ...calcInput, request_di_menit_sibuk: Number(e.target.value) })}
                required
              />
            </div>

            <div className="field-group">
              <label htmlFor="inp-p95" className="field-label">
                Target Latensi Chat p95 (ms)
              </label>
              <input
                id="inp-p95"
                type="number"
                min={100}
                step={100}
                className="field-input mono-num"
                value={calcInput.target_p95_ms}
                onChange={(e) => setCalcInput({ ...calcInput, target_p95_ms: Number(e.target.value) })}
                required
              />
            </div>

            <button type="submit" className="btn btn-primary" disabled={calcLoading}>
              {calcLoading ? "Menghitung..." : "Hitung Kebutuhan Kapasitas"}
            </button>
          </form>

          {calcError && (
            <div className="state-box state-error" role="alert" style={{ marginTop: "12px" }}>
              {calcError}
            </div>
          )}

          {calcResult && (
            <div className="panel-subtle" style={{ marginTop: "14px" }} aria-live="polite">
              <h3 style={{ margin: "0 0 8px", fontSize: "0.95rem" }}>Hasil Target Throughput Harian</h3>
              <dl style={{ margin: 0, display: "grid", gridTemplateColumns: "1fr auto", gap: "6px 10px", fontSize: "0.85rem" }}>
                <dt>Total halaman / hari:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.total_halaman_per_hari}
                </dd>
                <dt>Halaman scan OCR / hari:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.halaman_scan_per_hari}
                </dd>
                <dt>Jam efektif ingest:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.jam_efektif} jam
                </dd>
                <dt>Target total halaman / jam:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.target_total_halaman_per_jam} hal/jam
                </dd>
                <dt>Target scan OCR / jam:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.target_scan_per_jam} hal/jam
                </dd>
                <dt>Target chat RPS murni:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.target_chat_rps} req/dtk
                </dd>
                <dt>Target chat RPS + headroom:</dt>
                <dd className="mono-num" style={{ margin: 0, fontWeight: 700 }}>
                  {calcResult.targets.target_chat_rps_with_headroom} req/dtk
                </dd>
              </dl>
            </div>
          )}
        </section>

        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
          {calcResult && (
            <section className="panel" aria-labelledby="calc-eval-heading">
              <h2 id="calc-eval-heading" className="panel-title">
                Kebutuhan Replika vs Throughput Minimum yang Wajib Dibuktikan Saat Pilot
              </h2>

              <div style={{ marginBottom: "16px" }}>
                <svg
                  role="img"
                  aria-label="Diagram perbandingan goodput terukur RTX 3050 dibanding target minimum pilot dengan legenda TERUKUR dan PROYEKSI"
                  viewBox="0 0 640 165"
                  style={{ width: "100%", height: "auto", border: "1px solid var(--border-color)", borderRadius: "6px", background: "var(--bg-subtle)" }}
                >
                  <defs>
                    <pattern id="projectedHatch" width="8" height="8" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
                      <rect width="8" height="8" fill="var(--chart-projected-fill)" />
                      <line x1="0" y1="0" x2="0" y2="8" stroke="var(--chart-projected-stroke)" strokeWidth="2.5" />
                    </pattern>
                  </defs>
                  <text x="16" y="26" fill="var(--text-primary)" fontSize="13" fontWeight="700">
                    Goodput Chat (req/detik): Pengukuran Host Lokal vs Target Minimum Validasi Pilot
                  </text>
                  <rect x="16" y="38" width="14" height="14" fill="var(--chart-measured)" rx="2" />
                  <text x="36" y="50" fill="var(--text-primary)" fontSize="12">
                    TERUKUR (Host RTX 3050 4 GB)
                  </text>
                  <rect
                    x="250"
                    y="38"
                    width="14"
                    height="14"
                    fill="url(#projectedHatch)"
                    stroke="var(--chart-projected-stroke)"
                    strokeDasharray="3 2"
                    rx="2"
                  />
                  <text x="270" y="50" fill="var(--text-primary)" fontSize="12">
                    PROYEKSI (Target Minimum Pilot L40 / H100)
                  </text>

                  <text x="16" y="88" fill="var(--text-primary)" fontSize="12" fontWeight="600">
                    RTX 3050 4 GB (TERUKUR)
                  </text>
                  <rect
                    x="210"
                    y="73"
                    width={Math.max(6, (bestMeasuredGoodput / chartMax) * 330)}
                    height="22"
                    fill="var(--chart-measured)"
                    rx="3"
                  />
                  <text
                    x={218 + Math.max(6, (bestMeasuredGoodput / chartMax) * 330)}
                    y="89"
                    fill="var(--text-primary)"
                    fontSize="12"
                    fontFamily="Consolas, monospace"
                  >
                    {bestMeasuredGoodput.toFixed(3)} RPS
                  </text>

                  <text x="16" y="128" fill="var(--text-primary)" fontSize="12" fontWeight="600">
                    Target Beban + Headroom
                  </text>
                  <rect
                    x="210"
                    y="113"
                    width={Math.max(6, (targetGoodputWithHeadroom / chartMax) * 330)}
                    height="22"
                    fill="url(#projectedHatch)"
                    stroke="var(--chart-projected-stroke)"
                    strokeWidth="1.5"
                    strokeDasharray="4 2"
                    rx="3"
                  />
                  <text
                    x={218 + Math.max(6, (targetGoodputWithHeadroom / chartMax) * 330)}
                    y="129"
                    fill="var(--text-primary)"
                    fontSize="12"
                    fontFamily="Consolas, monospace"
                  >
                    {targetGoodputWithHeadroom.toFixed(3)} RPS (PROYEKSI)
                  </text>
                </svg>
              </div>

              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Profil Perangkat GPU</th>
                      <th>Status Data</th>
                      <th>Screening Memori VRAM</th>
                      <th>Replika Chat / Worker OCR</th>
                      <th>Target Minimum Pilot &amp; Catatan Teknis</th>
                    </tr>
                  </thead>
                  <tbody>
                    {calcResult.profile_evaluations.map((ev, i) => {
                      const st = String(ev.status_label || "BELUM DIUJI");
                      const vram = (ev.vram_screening || {}) as Record<string, unknown>;
                      return (
                        <tr key={`${String(ev.hardware)}-${i}`}>
                          <td>
                            <strong>{String(ev.hardware)}</strong>
                            <div className="mono-num" style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                              {String(ev.model || "")}
                            </div>
                          </td>
                          <td>
                            <span className={labelBadgeClass(st)}>{st}</span>
                          </td>
                          <td className="mono-num">
                            {vram.estimated_total_vram_gib !== undefined ? (
                              <>
                                {String(vram.estimated_total_vram_gib)} / {String(vram.usable_vram_gib)} GiB
                                <div style={{ fontSize: "0.76rem", color: "var(--text-secondary)" }}>
                                  <span className="badge badge-projected" style={{ marginTop: "2px" }}>
                                    PROYEKSI ({vram.fits_memory_budget ? "Muat" : "Melebihi batas"})
                                  </span>
                                </div>
                              </>
                            ) : (
                              "-"
                            )}
                          </td>
                          <td className="mono-num">
                            {ev.chat_replicas_needed !== null && ev.chat_replicas_needed !== undefined ? (
                              <>
                                <div>{String(ev.chat_replicas_needed)} replika GPU</div>
                                <div>{String(ev.ocr_cpu_workers_needed ?? "-")} worker CPU OCR</div>
                              </>
                            ) : (
                              <span className="badge badge-untested">Menunggu uji pilot</span>
                            )}
                          </td>
                          <td>
                            {ev.pilot_minimum_goodput_rps !== null && ev.pilot_minimum_goodput_rps !== undefined && (
                              <div className="mono-num" style={{ fontWeight: 600, marginBottom: "4px" }}>
                                Buktikan &gt;= {String(ev.pilot_minimum_goodput_rps)} RPS &amp; &gt;={" "}
                                {String(ev.pilot_minimum_scan_pages_per_hour)} scan hal/jam
                              </div>
                            )}
                            <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)" }}>{String(ev.note || "")}</div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          <section className="panel" aria-labelledby="matrix-filter-heading">
            <h2 id="matrix-filter-heading" className="panel-title">
              Matriks Benchmark &amp; Profil Kapasitas ({rows.length} Baris)
            </h2>

            <form onSubmit={handleFilterSubmit} style={{ marginBottom: "14px" }}>
              <div className="filter-grid" style={{ marginBottom: "10px" }}>
                <div className="field-group">
                  <label htmlFor="flt-hw" className="field-label">
                    Perangkat Hardware
                  </label>
                  <select id="flt-hw" className="field-select" value={filterHw} onChange={(e) => setFilterHw(e.target.value)}>
                    <option value="all">Semua profil GPU</option>
                    {allHardwareNames.map((hw) => (
                      <option key={hw} value={hw}>
                        {hw}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="field-group">
                  <label htmlFor="flt-model" className="field-label">
                    Model LLM
                  </label>
                  <input
                    id="flt-model"
                    type="text"
                    className="field-input"
                    value={filterModel}
                    onChange={(e) => setFilterModel(e.target.value)}
                  />
                </div>

                <div className="field-group">
                  <label htmlFor="flt-pages" className="field-label">
                    Jumlah Halaman Korpus
                  </label>
                  <input
                    id="flt-pages"
                    type="number"
                    min={1}
                    className="field-input mono-num"
                    value={filterPages}
                    onChange={(e) => setFilterPages(e.target.value)}
                  />
                </div>

                <div className="field-group">
                  <label htmlFor="flt-scan" className="field-label">
                    Proporsi Scan (0.0 - 1.0)
                  </label>
                  <input
                    id="flt-scan"
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    className="field-input mono-num"
                    value={filterScanRatio}
                    onChange={(e) => setFilterScanRatio(e.target.value)}
                  />
                </div>

                <div className="field-group">
                  <label htmlFor="flt-conc" className="field-label">
                    Concurrency
                  </label>
                  <input
                    id="flt-conc"
                    type="number"
                    min={1}
                    className="field-input mono-num"
                    value={filterConc}
                    onChange={(e) => setFilterConc(e.target.value)}
                  />
                </div>

                <div className="field-group">
                  <label htmlFor="flt-ocr" className="field-label">
                    Status OCR Aktif
                  </label>
                  <select id="flt-ocr" className="field-select" value={filterOcr} onChange={(e) => setFilterOcr(e.target.value)}>
                    <option value="all">Semua kondisi</option>
                    <option value="false">Tanpa beban OCR paralel</option>
                    <option value="true">OCR aktif bersamaan</option>
                  </select>
                </div>

                <div className="field-group">
                  <label htmlFor="flt-status" className="field-label">
                    Label Status
                  </label>
                  <select
                    id="flt-status"
                    className="field-select"
                    value={filterStatus}
                    onChange={(e) => setFilterStatus(e.target.value)}
                  >
                    <option value="all">Semua label</option>
                    <option value="TERUKUR">TERUKUR</option>
                    <option value="PROYEKSI">PROYEKSI</option>
                    <option value="BELUM DIUJI">BELUM DIUJI</option>
                  </select>
                </div>
              </div>

              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <button type="submit" className="btn btn-primary">
                  Terapkan Filter
                </button>
                <button type="button" className="btn" onClick={handleResetFilters}>
                  Reset Filter
                </button>
              </div>
            </form>

            {loadingCatalog && (
              <div className="state-box" role="status">
                Memuat baris matriks benchmark...
              </div>
            )}

            {catalogError && (
              <div className="state-box state-error" role="alert">
                {catalogError}
              </div>
            )}

            {!loadingCatalog && !catalogError && rows.length === 0 && (
              <div className="state-box">
                Tidak ada baris benchmark yang cocok dengan kombinasi filter tersebut. Klik Reset Filter untuk menampilkan seluruh matriks.
              </div>
            )}

            {!loadingCatalog && rows.length > 0 && (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Label</th>
                      <th>Perangkat &amp; Runtime</th>
                      <th>Model &amp; VRAM</th>
                      <th>Halaman / Scan / Conc / OCR</th>
                      <th>Sampel</th>
                      <th>Latensi Chat p95</th>
                      <th>Goodput &amp; Scan/Jam</th>
                      <th>configuration_id &amp; run_id</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.configuration_id}>
                        <td>
                          <span className={labelBadgeClass(r.status_label)}>{r.status_label}</span>
                        </td>
                        <td>
                          <strong>{r.hardware}</strong>
                          <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                            {r.runtime} ({r.experiment_type || "Profil"})
                          </div>
                        </td>
                        <td className="mono-num">
                          {r.model}
                          <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                            Peak: {r.peak_vram_mib ?? "-"} / {r.vram_available_mib ?? "-"} MiB
                          </div>
                        </td>
                        <td className="mono-num">
                          Hal: {r.pages_corpus ?? "-"} | Scan: {(r.scan_ratio * 100).toFixed(0)}% | Conc: {r.concurrency} | OCR:{" "}
                          {r.ocr_active ? "Aktif" : "Nonaktif"}
                        </td>
                        <td className="mono-num">n={r.n_samples}</td>
                        <td className="mono-num">
                          {r.chat_p95_ms !== null ? `${r.chat_p95_ms} ms` : "BELUM DIUJI"}
                        </td>
                        <td className="mono-num">
                          Goodput: {r.goodput_rps !== null ? `${r.goodput_rps} RPS` : "BELUM DIUJI"}
                          <div style={{ fontSize: "0.78rem", color: "var(--text-secondary)" }}>
                            Scan: {r.scan_pages_per_hour !== null ? `${r.scan_pages_per_hour} hal/jam` : "BELUM DIUJI"}
                          </div>
                        </td>
                        <td className="mono-num" style={{ fontSize: "0.76rem" }}>
                          <div>{r.configuration_id}</div>
                          <div style={{ color: "var(--text-secondary)" }}>run: {r.run_id}</div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {(arrivalCurve.length > 0 || standaloneIngest !== null) && (
            <section className="panel" aria-labelledby="telemetry-detail-heading">
              <h2 id="telemetry-detail-heading" className="panel-title">
                Kurva Arrival-Rate Bertahap dan Pemisahan Waktu Tahap Ingest (TERUKUR RTX 3050)
              </h2>

              {arrivalCurve.length > 0 && (
                <div style={{ marginBottom: "16px" }}>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.94rem" }}>Uji Request Rate Bertahap (Qwen3-4B-Q4_K_M)</h3>
                  <div className="table-scroll">
                    <table className="data-table">
                      <thead>
                        <tr>
                          <th>Offered RPS</th>
                          <th>Completed RPS</th>
                          <th>Goodput RPS (p95 &lt;= 3000 ms)</th>
                          <th>p95 (ms)</th>
                          <th>TTFT p95 (ms)</th>
                          <th>Timeout / Dropped / Antrean Puncak</th>
                        </tr>
                      </thead>
                      <tbody>
                        {arrivalCurve.map((step, idx) => (
                          <tr key={idx}>
                            <td className="mono-num">{String(step.offered_rps ?? "-")}</td>
                            <td className="mono-num">{String(step.completed_rps ?? "-")}</td>
                            <td className="mono-num">{String(step.goodput_rps ?? "-")}</td>
                            <td className="mono-num">{String(step.p95_ms ?? "-")}</td>
                            <td className="mono-num">{String(step.ttft_p95_ms ?? "-")}</td>
                            <td className="mono-num">
                              {String(step.timeouts ?? 0)} / {String(step.dropped_requests ?? 0)} /{" "}
                              {String(step.queue_depth_peak ?? step.max_queue_depth ?? 0)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {standaloneIngest && (
                <div>
                  <h3 style={{ margin: "0 0 8px", fontSize: "0.94rem" }}>Pemisahan Waktu Tahap Ingest &amp; Kontensi Chat Paralel</h3>
                  <div className="panel-subtle mono-num" style={{ fontSize: "0.84rem", display: "grid", gap: "6px" }}>
                    <div>
                      <strong>Ingest Mandiri:</strong> {String(standaloneIngest.total_pages_per_hour ?? "-")} total hal/jam |{" "}
                      {String(standaloneIngest.scan_pages_per_hour ?? "-")} scan hal/jam |{" "}
                      {String(standaloneIngest.docs_per_hour ?? "-")} dok/jam
                    </div>
                    {standaloneStageMs && (
                      <div>
                        Render: {String(standaloneStageMs.render_ms ?? "-")} ms | OCR: {String(standaloneStageMs.ocr_ms ?? "-")} ms |
                        Ekstraksi: {String(standaloneStageMs.extract_ms ?? "-")} ms | Embedding:{" "}
                        {String(standaloneStageMs.embed_ms ?? "-")} ms | Indexing: {String(standaloneStageMs.index_ms ?? "-")} ms
                      </div>
                    )}
                    {concurrentIngest && (
                      <div>
                        <strong>Ingest + Chat Bersamaan:</strong> {String(concurrentIngest.total_pages_per_hour ?? "-")} total hal/jam |{" "}
                        {String(concurrentIngest.scan_pages_per_hour ?? "-")} scan hal/jam ({String(concurrentIngest.concurrent_chat_queries_completed ?? 0)}{" "}
                        kueri chat paralel selesai)
                      </div>
                    )}
                  </div>
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
