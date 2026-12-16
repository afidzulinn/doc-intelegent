import { PageKey } from "../api/client";
import { DocumentFlow, FlowLoopTrace, FlowState, FlowStep } from "../api/flow";
import { formatPercent, plainDuration } from "../labels";

const STATE_LABELS: Record<FlowState, string> = {
  done: "Selesai",
  skipped: "Dilewati",
  attention: "Perlu dicek",
  waiting: "Dalam proses",
  idle: "Belum mulai",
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
                    {step.id === "ocr_gpu" ? "OCR" : "CPU"}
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

/** The fixed step key ocr_gpu identifies the optional imaging lane in the legacy API. */
export function TenStepTimeline({ summary, steps }: TenStepProps) {
  const reading = steps.filter((s) => s.phase === "pembacaan");
  const checking = steps.filter((s) => s.phase === "pemahaman");
  const fallbackReading = reading.length > 0 ? reading : steps.slice(0, 5);
  const fallbackChecking = checking.length > 0 ? checking : steps.slice(5);

  return (
    <section className="flow-sheet" aria-label="10-step processing timeline">
      <header className="flow-sheet-head">
        <div>
          <h2>Jejak pemrosesan per versi</h2>
          <p className="flow-sheet-summary">{summary}</p>
        </div>
        <div className="flow-legend" aria-label="Stage legend">
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-gpu" aria-hidden="true" />
            Jalur OCR
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-done" aria-hidden="true" />
            Selesai
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-warn" aria-hidden="true" />
            Perlu dicek
          </span>
          <span className="flow-legend-item">
            <i className="flow-legend-dot flow-legend-dot-skip" aria-hidden="true" />
            Dilewati
          </span>
        </div>
      </header>

      <div className="flow-rows">
        <TimelineRow eyebrow="Pembacaan halaman" steps={fallbackReading} />
        <TimelineRow eyebrow="Ekstraksi, pemeriksaan, dan status" steps={fallbackChecking} />
      </div>

      <p className="flow-sheet-foot">
        Berkas halaman disimpan terenkripsi di penyimpanan lokal. PostgreSQL mencatat lokasi dan statusnya agar worker bisa melanjutkan pekerjaan.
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
          <h2>Dokumen, umpan balik, dan rilis</h2>
          <p className="flow-sheet-summary">
            Pemrosesan satu dokumen berakhir saat status ditetapkan. Audit dan perubahan ambang berjalan terpisah atas tindakan pengguna berizin.
          </p>
        </div>
      </header>

      <div className="flow-loop-grid">
        {/* 1 READ */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">1</span>
            <div>
              <h3>Pemrosesan</h3>
              <p>Per dokumen</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box flow-box-active">
              <div className="flow-box-title">Konfigurasi saat ini</div>
              <div className="flow-box-body">
                <strong>{trace.ocr_summary}</strong>. {trace.live_model_version
                  ? "Versi aktif " + trace.live_model_version + "." : "Belum ada versi aktif di registri."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">Pemeriksaan aturan</div>
              <div className="flow-box-body">
                {trace.auto_accepted_values} diterima otomatis, {trace.flagged_values_open} menunggu verifikasi.
                {trace.live_review_threshold != null && " Ambang saat ini " + Math.round(trace.live_review_threshold * 100) + "%."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${needsReview ? " flow-box-highlight" : ""}`}>
              <div className="flow-box-title">Verifikasi petugas</div>
              <div className="flow-box-body">
                {needsReview
                  ? `${trace.flagged_values_open} nilai perlu dicek. Periksa juga status dokumen.`
                  : trace.officer_reviews_count > 0
                    ? `${trace.officer_reviews_count} tindakan petugas tercatat.`
                    : "Tidak ada nilai yang menunggu verifikasi."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${flow.ready_for_export ? " flow-box-ok" : ""}`}>
              <div className="flow-box-title">Keluaran</div>
              <div className="flow-box-body">
                {flow.ready_for_export
                  ? "Versi siap digunakan."
                  : "Ekspor dari layar ini tersedia setelah dokumen siap."}
              </div>
            </div>
          </div>

          <div className="flow-loop-actions">
            {needsReview && onNavigate && (
              <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate("tinjauan")}>
                Buka tinjauan
              </button>
            )}
            {flow.ready_for_export && onExport && (
              <>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("json")}>
                  Unduh JSON
                </button>
                <button type="button" className="btn btn-sm" disabled={exportBusy} onClick={() => onExport("csv")}>
                  Unduh CSV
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
              <h3>Umpan balik</h3>
              <p>Berdasarkan hasil tinjauan</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">Audit acak</div>
              <div className="flow-box-body">
                {trace.spot_checks_count > 0
                  ? `${trace.spot_checks_count} nilai diperiksa dalam audit acak.`
                  : "Belum ada audit acak pada versi ini."}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.labels_recorded > 0 ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">Label terverifikasi</div>
              <div className="flow-box-body">
                {trace.labels_recorded} label tercatat. Kelompok data{" "}
                <strong>{isGolden ? "uji terpisah" : "pelatihan"}</strong>.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">Pemantauan mutu</div>
              <div className="flow-box-body">
                Proporsi tinjauan dan koreksi audit membantu menilai perubahan mutu.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box">
              <div className="flow-box-title">Penyetelan ambang</div>
              <div className="flow-box-body">
                Petugas berizin memulai pencarian ambang. Bobot mesin OCR tidak berubah.
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("tinjauan")}>
                Buka audit acak
              </button>
            </div>
          )}
        </article>

        {/* 3 RELEASE */}
        <article className="flow-loop-col">
          <div className="flow-loop-col-head">
            <span className="flow-loop-num">3</span>
            <div>
              <h3>Rilis ambang</h3>
              <p>Dua pemeriksaan sebelum persetujuan rilis</p>
            </div>
          </div>

          <div className="flow-diagram-stack">
            <div className="flow-box">
              <div className="flow-box-title">1. Uji label terpisah</div>
              <div className="flow-box-body">
                Bandingkan hasil ambang pada label uji terpisah. Tahan bila label kosong atau ada nilai salah yang lolos.
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className={`flow-box${trace.shadow_comparison ? " flow-box-active" : ""}`}>
              <div className="flow-box-title">2. Simulasi pembanding</div>
              <div className="flow-box-body">
                {trace.shadow_comparison ? (
                  <>
                    Kesepakatan dengan <strong>{trace.shadow_comparison.shadow_version_tag}</strong>{" "}
                    sebesar <strong>{formatPercent(trace.shadow_comparison.agreement_rate)}</strong>.
                    Jumlah tanda tinjauan {trace.shadow_comparison.live_flagged_count} pada versi aktif dan {trace.shadow_comparison.shadow_flagged_count} pada pembanding.
                  </>
                ) : (
                  "Belum ada perbandingan ambang pada versi ini. Simulasi tidak mengubah hasil."
                )}
              </div>
            </div>
            <div className="flow-connector" aria-hidden="true" />
            <div className="flow-box flow-box-ok">
              <div className="flow-box-title">Registri dan pemulihan</div>
              <div className="flow-box-body">
                {trace.live_model_version && <>Versi aktif <strong>{trace.live_model_version}</strong>. </>}
                Promosi dan pemulihan versi memerlukan tindakan pengguna berizin.
              </div>
            </div>
          </div>

          {onNavigate && (
            <div className="flow-loop-actions">
              <button type="button" className="btn btn-sm" onClick={() => onNavigate("siklus")}>
                Buka AutoML dan model
              </button>
            </div>
          )}
        </article>
      </div>
    </section>
  );
}
