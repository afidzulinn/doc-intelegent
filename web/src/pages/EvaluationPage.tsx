import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  CitationItem,
  fetchEvalPresets,
  fetchEvalRuns,
  runEvalCompareApi,
  saveManualGradeApi,
} from "../api/client";
import { EvidenceModal, EvidenceTarget } from "../components/EvidenceModal";

interface Props {
  token: string;
}

interface PresetSuite {
  suite_id?: string;
  title?: string;
  label?: string;
  tenant_id: string;
  questions: Array<{
    key: string;
    category: string;
    question: string;
    ground_truth: string | null;
    document_id: string | null;
    expected_page: number | null;
  }>;
}

interface EvalRunRecord {
  run_id: string;
  configuration_id: string;
  eval_mode: string;
  preset_suite: string;
  created_at?: string | null;
  configurations?: Array<Record<string, unknown>>;
  summary?: { configurations?: Array<Record<string, unknown>>; sample_count?: number };
  swap_events?: Array<Record<string, unknown>>;
  items: Array<{
    sample_index: number;
    key: string;
    category: string;
    question: string;
    ground_truth: string | null;
    expected_document_id: string | null;
    expected_page: number | null;
    outputs: Record<string, Record<string, unknown>>;
  }>;
}

function triBoolToSelect(val: unknown): string {
  if (val === true) return "true";
  if (val === false) return "false";
  return "unset";
}

function selectToTriBool(val: string): boolean | null {
  if (val === "true") return true;
  if (val === "false") return false;
  return null;
}

export function EvaluationPage({ token }: Props) {
  const [suites, setSuites] = useState<Record<string, PresetSuite>>({});
  const [savedRuns, setSavedRuns] = useState<EvalRunRecord[]>([]);
  const [loadingInit, setLoadingInit] = useState(true);
  const [initError, setInitError] = useState<string | null>(null);

  const [presetSuite, setPresetSuite] = useState<string>("exim-demo");
  const [mode, setMode] = useState<"isolated_model" | "end_to_end">("isolated_model");
  const [useModel17B, setUseModel17B] = useState<boolean>(true);
  const [useModel4B, setUseModel4B] = useState<boolean>(true);
  const [retrievalMode, setRetrievalMode] = useState<string>("hybrid");
  const [contextReduction, setContextReduction] = useState<string>("full");
  const [autoSpawnGpu, setAutoSpawnGpu] = useState<boolean>(true);

  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [activeRun, setActiveRun] = useState<EvalRunRecord | null>(null);
  const [gradeStatus, setGradeStatus] = useState<Record<string, string>>({});
  const [evidenceTarget, setEvidenceTarget] = useState<EvidenceTarget | null>(null);

  const loadInitial = useCallback(async () => {
    setLoadingInit(true);
    setInitError(null);
    try {
      const [presetData, runsData] = await Promise.all([fetchEvalPresets(token), fetchEvalRuns(token)]);
      const loadedSuites = (presetData.suites || {}) as Record<string, PresetSuite>;
      setSuites(loadedSuites);
      const runsList = (runsData.runs || []) as EvalRunRecord[];
      setSavedRuns(runsList);
      if (runsList.length > 0) {
        setActiveRun((prev) => prev || runsList[0]);
      }
    } catch (err) {
      setInitError(err instanceof Error ? err.message : "Gagal memuat suite evaluasi dan riwayat run.");
    } finally {
      setLoadingInit(false);
    }
  }, [token]);

  useEffect(() => {
    void loadInitial();
  }, [loadInitial]);

  async function handleRunCompare(e: FormEvent) {
    e.preventDefault();
    const models: string[] = [];
    if (useModel17B) models.push("Qwen3-1.7B-Q4_K_M.gguf");
    if (useModel4B) models.push("Qwen3-4B-Q4_K_M.gguf");
    if (models.length === 0) {
      setRunError("Pilih minimal satu model lokal (Qwen3-1.7B atau Qwen3-4B) untuk dievaluasi.");
      return;
    }

    setRunning(true);
    setRunError(null);
    try {
      const payload: Record<string, unknown> = {
        mode,
        preset_suite: presetSuite,
        models,
        retrieval_mode: retrievalMode,
        context_reduction: contextReduction,
        top_k: 4,
        auto_spawn_gpu: autoSpawnGpu,
      };
      if (mode === "end_to_end") {
        payload.compare_retrieval_modes = [retrievalMode];
        payload.compare_context_modes = [contextReduction];
      }
      const res = (await runEvalCompareApi(token, payload)) as unknown as EvalRunRecord;
      setActiveRun(res);
      const updatedRuns = await fetchEvalRuns(token);
      setSavedRuns((updatedRuns.runs || []) as EvalRunRecord[]);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Eksekusi perbandingan evaluasi gagal.");
    } finally {
      setRunning(false);
    }
  }

  async function handleSaveGrade(
    runId: string,
    sampleIndex: number,
    cfgId: string,
    gradeDraft: { answer_correct: string; citation_supported: string; abstention_correct: string; notes: string }
  ) {
    const key = `${sampleIndex}::${cfgId}`;
    setGradeStatus((prev) => ({ ...prev, [key]: "Menyimpan..." }));
    try {
      await saveManualGradeApi(token, runId, {
        sample_index: sampleIndex,
        configuration_id: cfgId,
        answer_correct: selectToTriBool(gradeDraft.answer_correct),
        citation_supported: selectToTriBool(gradeDraft.citation_supported),
        abstention_correct: selectToTriBool(gradeDraft.abstention_correct),
        notes: gradeDraft.notes || undefined,
      });
      setGradeStatus((prev) => ({ ...prev, [key]: "Tersimpan" }));
    } catch (err) {
      setGradeStatus((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : "Gagal menyimpan",
      }));
    }
  }

  const activeConfigs: Array<Record<string, unknown>> =
    activeRun?.configurations || activeRun?.summary?.configurations || [];
  const activeSuiteQuestions = suites[presetSuite]?.questions || [];

  return (
    <div>
      <div className="page-intro">
        <div>
          <h1 className="page-title">Evaluasi Terukur Model 1.7B vs 4B dan Pipeline End-to-End</h1>
          <p className="page-lead">
            Halaman khusus evaluator dan admin. Ground truth hanya ditampilkan untuk fixture berlabel DATA DEMO, dan
            pengujian model kelas ~2B (Qwen3-1.7B) serta 4B (Qwen3-4B) dijalankan berurutan pada GPU 4 GB dengan
            pencatatan waktu pergantian model.
          </p>
        </div>
      </div>

      {loadingInit && (
        <div className="state-box" role="status" style={{ marginBottom: "18px" }}>
          Memuat daftar pertanyaan ground truth dan riwayat evaluasi...
        </div>
      )}

      {initError && (
        <div className="state-box state-error" role="alert" style={{ marginBottom: "18px" }}>
          <strong>Gagal memuat modul evaluasi:</strong> {initError}
        </div>
      )}

      <section className="panel" aria-labelledby="eval-setup-heading" style={{ marginBottom: "20px" }}>
        <h2 id="eval-setup-heading" className="panel-title">
          Konfigurasi Eksperimen Evaluasi
        </h2>
        <form onSubmit={(e) => void handleRunCompare(e)}>
          <div className="filter-grid" style={{ marginBottom: "14px" }}>
            <div className="field-group">
              <label htmlFor="eval-preset-suite" className="field-label">
                Suite Pertanyaan Ground Truth
              </label>
              <select
                id="eval-preset-suite"
                className="field-select"
                value={presetSuite}
                onChange={(e) => setPresetSuite(e.target.value)}
              >
                {Object.entries(suites).map(([key, s]) => (
                  <option key={key} value={key}>
                    {s.title || s.label || key} ({s.questions.length} butir)
                  </option>
                ))}
                {Object.keys(suites).length === 0 && <option value="exim-demo">Suite Demo Eximbank</option>}
              </select>
            </div>

            <div className="field-group">
              <label htmlFor="eval-compare-mode" className="field-label">
                Mode Perbandingan
              </label>
              <select
                id="eval-compare-mode"
                className="field-select"
                value={mode}
                onChange={(e) => setMode(e.target.value as "isolated_model" | "end_to_end")}
              >
                <option value="isolated_model">Mode Model ( Bukti identik untuk 1.7B & 4B )</option>
                <option value="end_to_end">Mode End-to-End ( Retrieval + Model penuh )</option>
              </select>
            </div>

            <div className="field-group">
              <label htmlFor="eval-retrieval-mode" className="field-label">
                Strategi Retrieval
              </label>
              <select
                id="eval-retrieval-mode"
                className="field-select"
                value={retrievalMode}
                onChange={(e) => setRetrievalMode(e.target.value)}
              >
                <option value="hybrid">Hybrid (Dense + FTS + RRF)</option>
                <option value="dense">Dense Vektor</option>
                <option value="keyword">Kata Kunci FTS</option>
              </select>
            </div>

            <div className="field-group">
              <label htmlFor="eval-context-mode" className="field-label">
                Reduksi Konteks
              </label>
              <select
                id="eval-context-mode"
                className="field-select"
                value={contextReduction}
                onChange={(e) => setContextReduction(e.target.value)}
              >
                <option value="full">full (potongan utuh)</option>
                <option value="scr_medium">scr_medium (kalimat relevan, 3 potongan)</option>
                <option value="scr_minimal">scr_minimal (kalimat relevan, 2 potongan)</option>
              </select>
            </div>
          </div>

          <div style={{ display: "flex", gap: "20px", flexWrap: "wrap", alignItems: "center", marginBottom: "14px" }}>
            <label htmlFor="chk-model-17b" style={{ display: "inline-flex", alignItems: "center", gap: "8px", minHeight: "44px", fontWeight: 600 }}>
              <input
                id="chk-model-17b"
                type="checkbox"
                checked={useModel17B}
                onChange={(e) => setUseModel17B(e.target.checked)}
                style={{ width: "18px", height: "18px" }}
              />
              Qwen3-1.7B-Q4_K_M.gguf (Kelas ~2B)
            </label>

            <label htmlFor="chk-model-4b" style={{ display: "inline-flex", alignItems: "center", gap: "8px", minHeight: "44px", fontWeight: 600 }}>
              <input
                id="chk-model-4b"
                type="checkbox"
                checked={useModel4B}
                onChange={(e) => setUseModel4B(e.target.checked)}
                style={{ width: "18px", height: "18px" }}
              />
              Qwen3-4B-Q4_K_M.gguf (Kelas 4B)
            </label>

            <label htmlFor="chk-autospawn-gpu" style={{ display: "inline-flex", alignItems: "center", gap: "8px", minHeight: "44px" }}>
              <input
                id="chk-autospawn-gpu"
                type="checkbox"
                checked={autoSpawnGpu}
                onChange={(e) => setAutoSpawnGpu(e.target.checked)}
                style={{ width: "18px", height: "18px" }}
              />
              Muat & tukar model otomatis secara berurutan pada GPU 4 GB (catat cold start)
            </label>
          </div>

          <div style={{ display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "center" }}>
            <button type="submit" className="btn btn-primary" disabled={running}>
              {running ? "Menjalankan Evaluasi Berurutan pada GPU..." : "Jalankan Evaluasi Perbandingan"}
            </button>

            {savedRuns.length > 0 && (
              <div style={{ display: "inline-flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                <label htmlFor="eval-history-select" className="field-label">
                  Buka Run Tersimpan:
                </label>
                <select
                  id="eval-history-select"
                  className="field-select"
                  style={{ width: "auto" }}
                  value={activeRun?.run_id || ""}
                  onChange={(e) => {
                    const found = savedRuns.find((r) => r.run_id === e.target.value);
                    if (found) setActiveRun(found);
                  }}
                >
                  {savedRuns.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.preset_suite} | {r.eval_mode} | ID {r.run_id.slice(0, 8)}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </form>

        {running && (
          <div className="state-box" role="status" style={{ marginTop: "14px" }}>
            Menjalankan evaluasi berurutan dengan kunci eksklusif VRAM 4 GB. Jika kedua model dipilih, server inferensi
            memuat model pertama, mengeksekusi seluruh butir soal, lalu menghentikan proses lama dan memuat model kedua.
          </div>
        )}

        {runError && (
          <div className="state-box state-error" role="alert" style={{ marginTop: "14px" }}>
            <strong>Evaluasi gagal dijalankan:</strong> {runError}
          </div>
        )}
      </section>

      {!activeRun && !running && (
        <section className="panel" aria-labelledby="eval-preview-heading">
          <h2 id="eval-preview-heading" className="panel-title">
            Pratinjau Pertanyaan Ground Truth ({activeSuiteQuestions.length} Butir DATA DEMO)
          </h2>
          {activeSuiteQuestions.length === 0 ? (
            <div className="state-box">Belum ada run evaluasi yang dipilih. Klik tombol Jalankan Evaluasi Perbandingan di atas.</div>
          ) : (
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Kategori</th>
                    <th>Pertanyaan</th>
                    <th>Ground Truth / Perilaku Diharapkan</th>
                    <th>Halaman Bukti Diharapkan</th>
                  </tr>
                </thead>
                <tbody>
                  {activeSuiteQuestions.map((q) => (
                    <tr key={q.key}>
                      <td>{q.category}</td>
                      <td>{q.question}</td>
                      <td>{q.ground_truth || "Wajib berhenti dengan status bukti_tidak_cukup"}</td>
                      <td className="mono-num">{q.expected_page ?? "Tidak ada (Abstain)"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {activeRun && (
        <div style={{ display: "flex", flexDirection: "column", gap: "20px" }}>
          <section className="panel" aria-labelledby="run-meta-heading">
            <h2 id="run-meta-heading" className="panel-title">
              Ringkasan Konfigurasi, Pergantian Model (Cold Start), dan Metadata Run
            </h2>
            <p className="mono-num" style={{ margin: "0 0 12px", fontSize: "0.85rem", color: "var(--text-secondary)" }}>
              run_id: {activeRun.run_id} | configuration_id: {activeRun.configuration_id} | mode: {activeRun.eval_mode} | suite:{" "}
              {activeRun.preset_suite}
            </p>

            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>configuration_id</th>
                    <th>Model</th>
                    <th>Retrieval & Konteks</th>
                    <th>Status Konfigurasi</th>
                    <th>Cold Start / Pergantian Model</th>
                    <th>Skor Otomatis Jawaban</th>
                    <th>Skor Otomatis Abstain</th>
                  </tr>
                </thead>
                <tbody>
                  {activeConfigs.map((cfg, i) => {
                    const st = String(cfg.status_label || "BELUM DIUJI");
                    return (
                      <tr key={`${String(cfg.configuration_id)}-${i}`}>
                        <td className="mono-num">{String(cfg.configuration_id)}</td>
                        <td className="mono-num">{String(cfg.model)}</td>
                        <td>
                          {String(cfg.retrieval_mode)} / {String(cfg.context_reduction)}
                        </td>
                        <td>
                          <span className={st === "TERUKUR" ? "badge badge-measured" : "badge badge-untested"}>{st}</span>
                        </td>
                        <td className="mono-num">
                          {cfg.startup_ms !== null && cfg.startup_ms !== undefined
                            ? `${String(cfg.startup_ms)} ms`
                            : String(cfg.reason || "Menggunakan sesi hangat")}
                        </td>
                        <td className="mono-num">{String(cfg.auto_answer_correct || "-")}</td>
                        <td className="mono-num">{String(cfg.auto_abstention_correct || "-")}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="run-items-heading">
            <h2 id="run-items-heading" className="panel-title">
              Hasil Perbandingan per Pertanyaan dan Penilaian Manual Evaluator ({activeRun.items.length} Butir)
            </h2>

            <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
              {activeRun.items.map((item) => (
                <article key={item.sample_index} className="panel-subtle">
                  <div style={{ marginBottom: "10px" }}>
                    <span className="badge badge-demo" style={{ marginRight: "8px" }}>
                      {item.category}
                    </span>
                    <strong style={{ fontSize: "1rem" }}>
                      #{item.sample_index + 1}: {item.question}
                    </strong>
                    <div style={{ marginTop: "4px", fontSize: "0.86rem", color: "var(--text-secondary)" }}>
                      Ground truth diharapkan:{" "}
                      <strong>{item.ground_truth || "Wajib menolak menjawab (bukti_tidak_cukup)"}</strong> | Halaman bukti
                      diharapkan: <strong className="mono-num">{item.expected_page ?? "Tidak ada"}</strong>
                    </div>
                  </div>

                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(310px, 1fr))", gap: "12px" }}>
                    {Object.entries(item.outputs).map(([cfgId, out]) => {
                      const stLabel = String(out.status_label || "BELUM DIUJI");
                      const citations = Array.isArray(out.citations) ? (out.citations as CitationItem[]) : [];
                      const retPages = Array.isArray(out.retrieved_pages) ? out.retrieved_pages.join(", ") : "-";
                      const mg = (out.manual_grade || {}) as Record<string, unknown>;
                      const gradeKey = `${item.sample_index}::${cfgId}`;

                      return (
                        <ManualGradeCard
                          key={cfgId}
                          runId={activeRun.run_id}
                          sampleIndex={item.sample_index}
                          cfgId={cfgId}
                          statusLabel={stLabel}
                          out={out}
                          citations={citations}
                          retrievedPages={retPages}
                          initialGrade={mg}
                          statusNote={gradeStatus[gradeKey]}
                          onSave={handleSaveGrade}
                          onOpenCitation={(c) =>
                            setEvidenceTarget({
                              documentId: c.document_id,
                              filename: c.filename,
                              pageNum: c.page_num,
                              evidenceId: c.evidence_id,
                              version: c.version,
                            })
                          }
                        />
                      );
                    })}
                  </div>
                </article>
              ))}
            </div>
          </section>
        </div>
      )}

      <EvidenceModal token={token} target={evidenceTarget} onClose={() => setEvidenceTarget(null)} />
    </div>
  );
}

interface GradeCardProps {
  runId: string;
  sampleIndex: number;
  cfgId: string;
  statusLabel: string;
  out: Record<string, unknown>;
  citations: CitationItem[];
  retrievedPages: string;
  initialGrade: Record<string, unknown>;
  statusNote?: string;
  onSave: (
    runId: string,
    sampleIndex: number,
    cfgId: string,
    draft: { answer_correct: string; citation_supported: string; abstention_correct: string; notes: string }
  ) => Promise<void>;
  onOpenCitation: (c: CitationItem) => void;
}

function ManualGradeCard({
  runId,
  sampleIndex,
  cfgId,
  statusLabel,
  out,
  citations,
  retrievedPages,
  initialGrade,
  statusNote,
  onSave,
  onOpenCitation,
}: GradeCardProps) {
  const [ansOk, setAnsOk] = useState<string>(() => triBoolToSelect(initialGrade.answer_correct));
  const [citOk, setCitOk] = useState<string>(() => triBoolToSelect(initialGrade.citation_supported));
  const [absOk, setAbsOk] = useState<string>(() => triBoolToSelect(initialGrade.abstention_correct));
  const [notes, setNotes] = useState<string>(() => String(initialGrade.notes || ""));

  useEffect(() => {
    setAnsOk(triBoolToSelect(initialGrade.answer_correct));
    setCitOk(triBoolToSelect(initialGrade.citation_supported));
    setAbsOk(triBoolToSelect(initialGrade.abstention_correct));
    setNotes(String(initialGrade.notes || ""));
  }, [initialGrade]);

  const idPrefix = `mg-${sampleIndex}-${cfgId.replace(/[^a-zA-Z0-9_-]/g, "_")}`;

  return (
    <div className="panel" style={{ padding: "14px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
        <strong className="mono-num" style={{ fontSize: "0.83rem", wordBreak: "break-all" }}>
          {cfgId}
        </strong>
        <span className={statusLabel === "TERUKUR" ? "badge badge-measured" : "badge badge-untested"}>{statusLabel}</span>
      </div>

      {statusLabel !== "TERUKUR" ? (
        <div className="state-box" style={{ marginBottom: "10px" }}>
          Konfigurasi belum diuji pada eksekusi ini: {String(out.reason || "Aktifkan opsi muat otomatis GPU untuk menguji model.")}
        </div>
      ) : (
        <>
          <div className="mono-num" style={{ fontSize: "0.78rem", color: "var(--text-secondary)", marginBottom: "8px" }}>
            Status: {String(out.status)} | Hal. ditemukan: [{retrievedPages || "-"}] | Retrieval: {String(out.retrieval_ms ?? "-")} ms |
            TTFT: {String(out.ttft_ms ?? "-")} ms | Total: {String(out.total_ms ?? "-")} ms | Token: {String(out.prompt_tokens ?? 0)} in /{" "}
            {String(out.output_tokens ?? 0)} out
          </div>

          <p style={{ margin: "0 0 10px", whiteSpace: "pre-wrap", fontSize: "0.88rem" }}>
            {String(out.answer || "(Tidak ada teks jawaban)")}
          </p>

          {citations.length > 0 && (
            <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginBottom: "10px" }}>
              {citations.map((c, idx) => (
                <button key={`${c.evidence_id}-${idx}`} type="button" className="btn" onClick={() => onOpenCitation(c)}>
                  Kutipan {c.filename} Hal. {c.page_num}
                </button>
              ))}
            </div>
          )}
        </>
      )}

      <div style={{ borderTop: "1px solid var(--border-color)", paddingTop: "10px", marginTop: "8px" }}>
        <div style={{ fontSize: "0.82rem", fontWeight: 700, marginBottom: "6px" }}>Penilaian Manual Evaluator</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: "8px", marginBottom: "8px" }}>
          <div className="field-group">
            <label htmlFor={`${idPrefix}-ans`} className="field-label" style={{ fontSize: "0.78rem" }}>
              Kebenaran Jawaban
            </label>
            <select id={`${idPrefix}-ans`} className="field-select" value={ansOk} onChange={(e) => setAnsOk(e.target.value)}>
              <option value="unset">Belum dinilai</option>
              <option value="true">Benar</option>
              <option value="false">Salah</option>
            </select>
          </div>

          <div className="field-group">
            <label htmlFor={`${idPrefix}-cit`} className="field-label" style={{ fontSize: "0.78rem" }}>
              Dukungan Kutipan
            </label>
            <select id={`${idPrefix}-cit`} className="field-select" value={citOk} onChange={(e) => setCitOk(e.target.value)}>
              <option value="unset">Belum dinilai</option>
              <option value="true">Didukung</option>
              <option value="false">Tidak didukung</option>
            </select>
          </div>

          <div className="field-group">
            <label htmlFor={`${idPrefix}-abs`} className="field-label" style={{ fontSize: "0.78rem" }}>
              Keputusan Berhenti
            </label>
            <select id={`${idPrefix}-abs`} className="field-select" value={absOk} onChange={(e) => setAbsOk(e.target.value)}>
              <option value="unset">Belum dinilai</option>
              <option value="true">Tepat</option>
              <option value="false">Tidak tepat</option>
            </select>
          </div>
        </div>

        <div className="field-group" style={{ marginBottom: "8px" }}>
          <label htmlFor={`${idPrefix}-notes`} className="field-label" style={{ fontSize: "0.78rem" }}>
            Catatan Penilai
          </label>
          <input
            id={`${idPrefix}-notes`}
            type="text"
            className="field-input"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn"
            onClick={() =>
              void onSave(runId, sampleIndex, cfgId, {
                answer_correct: ansOk,
                citation_supported: citOk,
                abstention_correct: absOk,
                notes,
              })
            }
          >
            Simpan Penilaian Manual
          </button>
          {statusNote && (
            <span style={{ fontSize: "0.8rem", color: "var(--text-secondary)" }} role="status">
              {statusNote}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
