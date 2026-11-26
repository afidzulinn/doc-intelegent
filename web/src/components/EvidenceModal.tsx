import { useEffect, useRef, useState } from "react";
import { ApiError, fetchEvidenceItem, fetchPagePreviewObjectUrl } from "../api/client";

export interface EvidenceTarget {
  documentId: string;
  filename: string;
  pageNum: number;
  evidenceId?: string;
  version?: number;
}

interface Props {
  token: string;
  target: EvidenceTarget | null;
  onClose: () => void;
}

export function EvidenceModal({ token, target, onClose }: Props) {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const [loading, setLoading] = useState(false);
  const [evidenceData, setEvidenceData] = useState<Record<string, unknown> | null>(null);
  const [pagePreviewUrl, setPagePreviewUrl] = useState<string | null>(null);
  const [pagePreviewError, setPagePreviewError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!target) return;
    closeBtnRef.current?.focus();

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [target, onClose]);

  useEffect(() => {
    if (!target) return;
    let active = true;
    let createdUrl: string | null = null;

    setLoading(true);
    setError(null);
    setEvidenceData(null);
    setPagePreviewUrl(null);
    setPagePreviewError(null);

    (async () => {
      try {
        if (target.evidenceId) {
          const ev = await fetchEvidenceItem(token, target.documentId, target.evidenceId);
          if (active) setEvidenceData(ev);
        }
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Gagal memuat detail bukti sumber.");
        }
      }

      try {
        const url = await fetchPagePreviewObjectUrl(token, target.documentId, target.pageNum);
        createdUrl = url;
        if (active) setPagePreviewUrl(url);
      } catch (err) {
        if (active) {
          if (err instanceof ApiError && err.status === 403) {
            setPagePreviewError(
              `${err.message}. Masuk menggunakan akun reviewer-demo atau evaluator-admin yang memegang izin pii:read_unmasked untuk melihat gambar asli KTP/KK.`
            );
          } else {
            setPagePreviewError(err instanceof Error ? err.message : "Pratinjau halaman tidak tersedia.");
          }
        }
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [token, target]);

  if (!target) return null;

  const cropB64 = typeof evidenceData?.crop_png_base64 === "string" ? evidenceData.crop_png_base64 : null;
  const chunkText = typeof evidenceData?.content === "string" ? evidenceData.content : null;
  const fieldName = typeof evidenceData?.field_name === "string" ? evidenceData.field_name : null;
  const fieldValue = typeof evidenceData?.field_value === "string" ? evidenceData.field_value : null;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="evidence-modal-title">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: "12px", marginBottom: "14px" }}>
          <div>
            <h2 id="evidence-modal-title" style={{ margin: 0, fontSize: "1.125rem" }}>
              Bukti Sumber: {target.filename} {target.version ? `(v${target.version})` : ""}
            </h2>
            <p style={{ margin: "4px 0 0", fontSize: "0.875rem", color: "var(--text-secondary)" }}>
              Halaman {target.pageNum} {target.evidenceId ? `| ID Bukti: ${target.evidenceId.slice(0, 12)}...` : ""}
            </p>
          </div>
          <button ref={closeBtnRef} type="button" className="btn" onClick={onClose}>
            Tutup (Esc)
          </button>
        </div>

        {loading && (
          <div className="state-box" role="status">
            Memuat cuplikan bukti dan pratinjau halaman berizin...
          </div>
        )}

        {error && (
          <div className="state-box state-error" role="alert" style={{ marginBottom: "12px" }}>
            {error}
          </div>
        )}

        {fieldName && (
          <div className="panel-subtle" style={{ marginBottom: "14px" }}>
            <div style={{ fontSize: "0.85rem", color: "var(--text-secondary)" }}>Field Terstruktur</div>
            <div className="mono-num" style={{ fontWeight: 700, fontSize: "1rem", marginTop: "2px" }}>
              {fieldName}: {fieldValue || "(kosong)"}
            </div>
            {cropB64 ? (
              <div style={{ marginTop: "10px" }}>
                <div style={{ fontSize: "0.82rem", marginBottom: "6px", color: "var(--text-secondary)" }}>
                  Crop Area Field (Terenkripsi Lokal):
                </div>
                <img
                  src={`data:image/png;base64,${cropB64}`}
                  alt={`Crop bukti field ${fieldName} pada halaman ${target.pageNum}`}
                  width={420}
                  height={96}
                  className="evidence-preview-img"
                />
              </div>
            ) : (
              <p style={{ margin: "8px 0 0", fontSize: "0.84rem", color: "var(--text-secondary)" }}>
                Crop piksel field sensitif disembunyikan karena akun aktif tidak memegang izin pii:read_unmasked.
              </p>
            )}
          </div>
        )}

        {chunkText && (
          <div className="panel-subtle" style={{ marginBottom: "14px" }}>
            <div style={{ fontSize: "0.85rem", fontWeight: 700, marginBottom: "6px" }}>
              Teks Bagian ({String(evidenceData?.section_title || `Halaman ${target.pageNum}`)})
            </div>
            <p style={{ margin: 0, whiteSpace: "pre-wrap", fontSize: "0.9rem" }}>{chunkText}</p>
          </div>
        )}

        <div>
          <h3 style={{ margin: "0 0 8px", fontSize: "0.95rem" }}>Pratinjau Halaman {target.pageNum}</h3>
          {pagePreviewUrl ? (
            <img
              src={pagePreviewUrl}
              alt={`Pratinjau halaman ${target.pageNum} dari dokumen ${target.filename}`}
              width={780}
              height={1100}
              className="evidence-preview-img"
            />
          ) : (
            !loading &&
            pagePreviewError && (
              <div className="state-box state-error" role="alert">
                <strong>Akses halaman dibatasi:</strong> {pagePreviewError}
              </div>
            )
          )}
        </div>
      </div>
    </div>
  );
}
