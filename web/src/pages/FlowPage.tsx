import { useCallback, useEffect, useRef, useState } from "react";
import { DocumentSummary, UserProfile, fetchDocuments, uploadDocumentFile } from "../api/client";
import { DocumentFlow, fetchDocumentFlow } from "../api/flow";
import { FlowLane } from "../components/FlowCanvas";
import { FlowReadResult } from "../components/FlowReadResult";
import { plainDuration } from "../labels";

interface Props {
  token: string;
  user: UserProfile;
}

const INGEST_COLUMNS = [["terima"], ["baca_teks", "baca_gambar"], ["kenali"], ["ambil_nilai"], ["periksa"], ["simpan"]];
const UPLOAD_ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";
const POLL_MS = 1500;

function ingestSummary(flow: DocumentFlow): string {
  if (flow.status === "ready") {
    return flow.total_ms !== null ? `Siap diekspor ${plainDuration(flow.total_ms)} setelah diunggah, termasuk waktu menunggu giliran.` : "Siap diekspor.";
  }
  if (flow.status === "needs_review") return "Selesai dibaca, tetapi ditahan sampai petugas mengecek nilai yang meragukan.";
  if (flow.status === "failed") return "Pemrosesan gagal.";
  return "Sedang diproses. Halaman ini memperbarui sendiri.";
}

/** Follow one document through the pipeline: how each page was read, what was found, what waits for a person. */
export function FlowPage({ token, user }: Props) {
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [flow, setFlow] = useState<DocumentFlow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const canUpload = user.permissions.includes("doc:upload");

  const loadDocuments = useCallback(async () => {
    const list = await fetchDocuments(token);
    setDocuments(list);
    return list;
  }, [token]);

  useEffect(() => {
    loadDocuments()
      .then((list) => setSelectedId((current) => current ?? list[0]?.document_id ?? null))
      .catch((err) => setError(err instanceof Error ? err.message : "Daftar dokumen gagal dimuat."));
  }, [loadDocuments]);

  // Load the path of the selected document, and keep refreshing while it is still being processed.
  useEffect(() => {
    if (!selectedId) {
      setFlow(null);
      return;
    }
    let active = true;
    let timer: number | undefined;
    const load = async () => {
      try {
        const next = await fetchDocumentFlow(token, selectedId);
        if (!active) return;
        setFlow(next);
        setError(null);
        if (next.steps.some((s) => s.state === "waiting")) timer = window.setTimeout(load, POLL_MS);
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : "Alur dokumen gagal dimuat.");
      }
    };
    setFlow(null);
    void load();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [token, selectedId]);

  async function handleFile(file: File | undefined) {
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const uploaded = await uploadDocumentFile(token, file, false);
      await loadDocuments();
      setSelectedId(uploaded.document_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Berkas gagal diunggah.");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  return (
    <div className="flow-page">
      <div className="page-intro">
        <div>
          <h1 className="page-title">Alur Dokumen (Jejak 10 Langkah)</h1>
          <p className="page-lead">
            Pilih satu berkas untuk menelusuri langkah pemrosesan dari unggah, pemisahan halaman digital atau pindaian, OCR lokal, pengenalan jenis, ekstraksi nilai, cek keyakinan, hingga siap diekspor.
          </p>
        </div>
      </div>

      <div className="flow-picker">
        <div className="field-group">
          <label className="field-label" htmlFor="flow-document">
            Berkas
          </label>
          <select id="flow-document" className="field-select" value={selectedId ?? ""} onChange={(e) => setSelectedId(e.target.value || null)} disabled={documents.length === 0}>
            {documents.length === 0 && <option value="">Belum ada berkas</option>}
            {documents.map((d) => (
              <option key={d.document_id} value={d.document_id}>
                {d.filename}
              </option>
            ))}
          </select>
        </div>
        {canUpload && (
          <>
            <input ref={fileInput} id="flow-upload" type="file" accept={UPLOAD_ACCEPT} className="visually-hidden-input" onChange={(e) => void handleFile(e.target.files?.[0])} />
            <label htmlFor="flow-upload" className="btn btn-primary file-trigger-label" aria-disabled={uploading}>
              {uploading ? "Mengunggah..." : "Unggah PDF atau gambar"}
            </label>
          </>
        )}
      </div>

      {error && <div className="state-box state-error">{error}</div>}
      {!flow && !error && selectedId && (
        <div className="state-box" role="status">
          Memuat alur...
        </div>
      )}
      {!selectedId && !error && <div className="state-box">Belum ada berkas. Unggah satu PDF atau gambar untuk memulai.</div>}

      {flow && (
        <div className="flow-canvas">
          <FlowLane title="Perjalanan berkas dari masuk sampai siap pakai" note={ingestSummary(flow)} columns={INGEST_COLUMNS} steps={flow.steps} />

          <section className="flow-panel" aria-label="Hasil baca">
            <h2>Yang terbaca dari berkas ini</h2>
            <FlowReadResult token={token} documentId={flow.document_id} refreshKey={flow.status} />
          </section>
        </div>
      )}
    </div>
  );
}
