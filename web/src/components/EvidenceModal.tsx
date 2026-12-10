import { useEffect, useRef, useState } from "react";
import { ApiError, fetchEvidenceItem, fetchPagePreviewObjectUrl } from "../api/client";

export interface EvidenceTarget {
  documentId: string;
  filename: string;
  pageNum: number;
  evidenceId?: string;
  version?: number;
  label?: string;
  fieldValue?: string | null;
  bbox?: number[] | null;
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
          setError(err instanceof Error ? err.message : "Failed to load source evidence.");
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
              `${err.message}. This account does not have permission to view unmasked identity document pages.`
            );
          } else {
            setPagePreviewError(err instanceof Error ? err.message : "Page preview is unavailable.");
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
  const fieldName = typeof evidenceData?.field_name === "string" ? evidenceData.field_name : (target.label ?? null);
  const fieldValue = typeof evidenceData?.field_value === "string" ? evidenceData.field_value : (target.fieldValue ?? null);

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog" role="dialog" aria-modal="true" aria-labelledby="evidence-modal-title">
        <div className="section-header-inline" style={{ paddingBottom: "10px", borderBottom: "1px solid var(--border-subtle)", marginBottom: "14px" }}>
          <div>
            <h2 id="evidence-modal-title" style={{ margin: 0, fontFamily: "var(--font-serif)", fontSize: "1.12rem" }}>
              {target.filename} {target.version ? <span className="mono-num">v{target.version}</span> : null}
            </h2>
            <p className="section-caption" style={{ margin: "2px 0 0" }}>
              Page {target.pageNum}
              {target.evidenceId ? ` · Evidence ${target.evidenceId.slice(0, 8)}` : ""}
            </p>
          </div>
          <button ref={closeBtnRef} type="button" className="btn btn-sm" onClick={onClose}>
            Close (Esc)
          </button>
        </div>

        {loading && (
          <div className="state-box" role="status">
            Loading source evidence...
          </div>
        )}

        {error && (
          <div className="state-box state-error" role="alert" style={{ marginBottom: "12px" }}>
            {error}
          </div>
        )}

        {fieldName && (
          <div className="panel-subtle" style={{ marginBottom: "14px" }}>
            <div className="section-caption">Extracted Value</div>
            <div className="mono-num" style={{ fontWeight: 700, fontSize: "0.96rem", marginTop: "2px" }}>
              {fieldName}: {fieldValue || "(empty)"}
            </div>
            {cropB64 ? (
              <div style={{ marginTop: "10px" }}>
                <div className="section-caption" style={{ marginBottom: "4px" }}>
                  Source region crop:
                </div>
                <img
                  src={`data:image/png;base64,${cropB64}`}
                  alt={`Evidence crop for field ${fieldName} on page ${target.pageNum}`}
                  width={420}
                  height={96}
                  className="evidence-preview-img"
                />
              </div>
            ) : (
              <p className="section-caption" style={{ margin: "8px 0 0" }}>
                Region crop is hidden because the active account does not hold <code>pii:read_unmasked</code> permission (or this field came from a digital PDF text layer).
              </p>
            )}
          </div>
        )}

        <div>
          <div className="section-caption" style={{ fontWeight: 600, marginBottom: "6px" }}>
            Source Page {target.pageNum}
          </div>
          {pagePreviewUrl ? (
            <img
              src={pagePreviewUrl}
              alt={`Page ${target.pageNum} of ${target.filename}`}
              width={780}
              height={1100}
              className="evidence-preview-img"
            />
          ) : (
            !loading &&
            pagePreviewError && (
              <div className="state-box state-error" role="alert">
                {pagePreviewError}
              </div>
            )
          )}
        </div>
      </div>
    </div>
  );
}
