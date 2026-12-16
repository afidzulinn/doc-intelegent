import { useEffect, useRef, useState } from "react";
import { AgentRun, Calibration, Candidate, Performance, agentRequest } from "../api/agentic";
import { UserProfile } from "../api/client";

const words: Record<string, string> = {
  id: "Indonesia", en: "Inggris", mixed: "Campuran", unknown: "Belum diketahui",
  shadow: "Pembanding", assisted: "Pendamping", active: "Aktif",
  accept: "Lolos validasi", human_review: "Perlu tinjauan", incomplete: "Belum lengkap",
  failed: "Gagal", ready: "Selesai", needs_review: "Menunggu tinjauan",
  validated: "Syarat terpenuhi", unverified_candidate: "Konfirmasi kandidat diperlukan",
  no_feasible_action: "Tidak ada langkah aman berikutnya", invalid_nik: "Format NIK tidak valid",
  date_mismatch: "Tanggal lahir tidak cocok", missing_evidence: "Bukti belum lengkap",
  invalid_value: "Nilai perlu dikonfirmasi", required_missing: "Nilai wajib belum ditemukan", invalid_row: "Periksa hubungan anggota KK",
  unsupported_schema: "Jenis dokumen memerlukan konfirmasi", baseline_review: "Pemeriksaan awal meminta tinjauan",
  ambiguous_value: "Nilai ambigu", model_missing: "Model lokal belum tersedia", blank: "Halaman kosong atau tidak terbaca",
  budget: "Batas percobaan tercapai", stagnation: "Pembacaan ulang belum membantu",
  timeout: "Waktu habis", graph_error: "Pemrosesan terhenti", conflict: "Hasil pembacaan berbeda",
  recovered: "Kandidat ditemukan", no_gain: "Belum membaik", tool_error: "Pembaca gagal",
  transient_error: "Gangguan sementara", multiple_identities: "Beberapa kartu identitas",
  region_pad: "Baca ulang potongan", region_contrast: "Sesuaikan kontras potongan",
  page_alternative: "Baca halaman hitam putih", local_visual: "Periksa dengan model visual",
  request_copy: "Minta salinan baru", unreadable: "Tidak terbaca", reject: "Tolak hasil",
  conflicting: "Berbeda", ambiguous: "Ambigu", extracted: "Terbaca", requires_review: "Perlu verifikasi",
  pdf_text_layer: "Teks PDF", unavailable: "Tidak tersedia",
};
const label = (code: string) => words[code] ?? code.replaceAll("_", " ");
const ms = (n: number | null) => n == null ? "Belum diukur" : n.toLocaleString("id-ID", { maximumFractionDigits: 1 }) + " ms";

interface Props {
  token: string;
  user: UserProfile;
  documentId: string;
  versionId?: string | null;
  field?: string;
  onUse?: (value: string) => void;
}

export function AgentProcessing(props: Props) {
  const [show, setShow] = useState(!props.field);
  if (!show) return <button type="button" className="btn btn-sm" onClick={() => setShow(true)}>Lihat proses OCR</button>;
  return <RunPanel key={[props.documentId, props.versionId, props.user.user_id, props.user.tenant_id].join("/")} {...props} />;
}

function RunPanel({ token, user, documentId, versionId, field, onUse }: Props) {
  const [run, setRun] = useState<AgentRun | null>(null);
  const [fields, setFields] = useState<Candidate[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const controller = useRef(new AbortController());
  const canReview = user.permissions.includes("doc:review");
  const authorized = canReview && ["doc:read", "pii:read_sensitive", "pii:read_unmasked", "confidential:read"]
    .every(p => user.permissions.includes(p));

  useEffect(() => {
    const current = new AbortController();
    controller.current = current;
    setRun(null);
    setBusy(false);
    setFields(null);
    setError(false);
    agentRequest<{runs: AgentRun[]}>(token, "documents/" + encodeURIComponent(documentId) + "/agent-runs", current.signal)
      .then(({ runs }) => {
        if (!current.signal.aborted) setRun(runs.find(r => !versionId || r.version_id === versionId) ?? null);
      })
      .catch(() => { if (!current.signal.aborted) setError(true); });
    return () => current.abort();
  }, [documentId, versionId, token]);

  async function request(action?: string) {
    if (!run || busy) return;
    setBusy(true);
    setError(false);
    const path = "agent-runs/" + encodeURIComponent(run.run_id);
    const signal = controller.current.signal;
    try {
      if (action) {
        const response = await agentRequest<{disposition: string; document_status: string}>(token, path + "/review", signal, action);
        if (!signal.aborted) setRun({ ...run, ...response });
      } else {
        const response = await agentRequest<{candidates: Candidate[]}>(token, path + "/candidates", signal);
        if (!signal.aborted) setFields(response.candidates);
      }
    } catch {
      if (!signal.aborted) setError(true);
    } finally {
      if (!signal.aborted) setBusy(false);
    }
  }

  if (!run) return error || field ? <p className="section-caption">{error ? "Riwayat OCR gagal dimuat." : "Belum ada riwayat OCR adaptif."}</p> : null;
  const d = run.decision;
  return (
    <section className="agent-panel" aria-label="Pemrosesan OCR adaptif">
      <div className="section-header-inline">
        <strong>OCR adaptif · {label(run.mode)}</strong>
        <span className="section-caption">{label(run.document_status)}</span>
      </div>
      <p>{label(d.status)} · {label(run.language)} · {label(run.document_type)} · {ms(d.duration_ms)}</p>
      <p>{run.history.length} percobaan tambahan · {d.recovered} kandidat pemulihan · {d.unresolved} nilai belum tuntas</p>
      <details>
        <summary>Langkah dan alasan pemeriksaan</summary>
        <p>{label(d.reason)} · {run.policy_version}</p>
        {d.failures.length > 0 && <p>{d.failures.map(label).join(" · ")}</p>}
        <ol>
          {run.pages.map(p => <li key={p.page}>Halaman {p.page} · {label(p.engine)} · {label(p.language)}
            {p.baseline_region_reads > 0 && " · " + p.baseline_region_reads + " pembacaan ulang awal"}</li>)}
          {run.history.map(h => <li key={h.iteration}>{label(h.plan.action)} · halaman {h.plan.page} · {label(h.outcome)} · {ms(h.duration_ms)}</li>)}
        </ol>
      </details>
      {run.mode === "shadow" && <p className="section-caption">Hasil pembanding tidak mengubah data dokumen.</p>}
      {authorized && run.has_candidates && (
        <button type="button" className="btn btn-sm" disabled={busy} onClick={() => fields ? setFields(null) : void request()}>
          {fields ? "Sembunyikan kandidat" : "Periksa kandidat dan nilai asli"}
        </button>
      )}
      {authorized && fields?.map((c, i) => (
        <div className="agent-candidate" key={i}>
          <strong>{c.label} · halaman {c.page}</strong>
          <span>Asli · {c.raw}</span>
          <span>Normalisasi · {c.normalized ?? "Belum pasti"} {c.currency} · {label(c.status)}</span>
          {c.bbox && <span>Area pada halaman · {c.bbox.map(n => Math.round(n)).join(", ")}</span>}
          {field === "nik" && c.field_name === field && onUse && c.normalized &&
            ["region", "alternative"].includes(c.source) && c.status !== "conflicting" && (
            <button className="btn btn-sm" type="button" onClick={() => onUse(c.normalized!)}>
              Salin ke draf untuk diverifikasi
            </button>
          )}
        </div>
      ))}
      {run.disposition && <p role="status">Keputusan petugas · {label(run.disposition)}</p>}
      {canReview && run.mode !== "shadow" && !field && (
        <details>
          <summary>Tandai untuk tindak lanjut</summary>
          <p className="section-caption">Pilihan dicatat dalam riwayat dan menahan dokumen untuk ditinjau. Tidak ada pesan yang dikirim.</p>
          <div className="agent-actions">{["reject", "unreadable", "request_copy"].map(action => (
            <button type="button" className="btn btn-sm" key={action} disabled={busy || action === run.disposition}
              onClick={() => void request(action)}>{label(action)}</button>
          ))}</div>
        </details>
      )}
      {error && <p role="alert">Permintaan gagal. Periksa izin dan versi dokumen.</p>}
    </section>
  );
}

export function AgentMonitor({token}: {token: string}) {
  const [stats, setStats] = useState<Performance | null>(null);
  const [audit, setAudit] = useState<Calibration | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const current = new AbortController();
    setStats(null);
    setAudit(null);
    setFailed(false);
    Promise.all([
      agentRequest<Performance>(token, "learning/strategy-performance", current.signal),
      agentRequest<Calibration>(token, "learning/calibration", current.signal),
    ]).then(([p, a]) => { if (!current.signal.aborted) { setStats(p); setAudit(a); } })
      .catch(() => { if (!current.signal.aborted) setFailed(true); });
    return () => current.abort();
  }, [token]);
  if (failed) return <p role="alert">Statistik OCR adaptif gagal dimuat.</p>;
  if (!stats?.groups.length || !audit) return null;
  return (
    <section className="agent-panel">
      <strong>Kinerja OCR adaptif pada versi aktif</strong>
      <p>{stats.engines.map(e => label(e.engine) + " · " + e.pages + " halaman").join(" / ")}</p>
      <div className="table-scroll">
        <table className="data-table">
          <thead><tr>{["Mode", "Kebijakan", "Bahasa", "Dokumen", "Perlu tinjauan", "Kandidat / dicoba", "P95 tambahan"]
            .map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{stats.groups.map((g, i) => (
            <tr key={i}><td>{label(g.mode)}</td><td>{g.policy}</td><td>{label(g.language)}</td>
              <td>{g.documents}</td><td>{g.review}</td><td>{g.recovered} / {g.attempted}</td><td>{ms(g.p95_ms)}</td></tr>
          ))}</tbody>
        </table>
      </div>
      {stats.actions.map((a, i) => <p key={i}>{label(a.mode)} · {label(a.action)} · {a.recovered} kandidat dari {a.attempts} percobaan</p>)}
      <p className="section-caption">Kalibrasi belum disetujui. {audit.reviewed} nilai ditinjau. {audit.audited
        ? audit.changed + " dari " + audit.audited + " nilai yang diterima otomatis dikoreksi saat audit."
        : "Belum ada sampel audit penerimaan otomatis."}</p>
    </section>
  );
}
