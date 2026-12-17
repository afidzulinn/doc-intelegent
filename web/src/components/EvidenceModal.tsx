import { t } from "../i18n";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, fetchEvidenceItem, fetchPagePreviewObjectUrl } from "../api/client";

export interface EvidenceTarget {
  documentId: string;
  filename: string;
  pageNum: number;
  pageCount?: number;
  versionId?: string | null;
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
  if (!target) return null;
  return <EvidenceDialog token={token} target={target} onClose={onClose} />;
}

function EvidenceDialog({ token, target, onClose }: Props & { target: EvidenceTarget }) {
  const [pageNum, setPageNum] = useState(target.pageNum);
  // An evidence crop always stays attached to the page from which it was read.
  const pageCount = target.evidenceId ? 1 : (target.pageCount ?? 1);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const [loading, setLoading] = useState(false);
  const [evidenceData, setEvidenceData] = useState<Record<string, unknown> | null>(null);
  const [pagePreviewUrl, setPagePreviewUrl] = useState<string | null>(null);
  const [pagePreviewError, setPagePreviewError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    closeBtnRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  useEffect(() => {
    const controller = new AbortController();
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
          setError(err instanceof Error ? err.message : t("Failed to load source evidence."));
        }
      }

      try {
        if (!active) return;
        const url = await fetchPagePreviewObjectUrl(token, target.documentId, pageNum, target.versionId, controller.signal);
        if (!active) {
          URL.revokeObjectURL(url);
          return;
        }
        createdUrl = url;
        setPagePreviewUrl(url);
      } catch (err) {
        if (active) {
          if (err instanceof ApiError && err.status === 403) {
            setPagePreviewError(
              t("{0}. This account does not have permission to view unmasked identity document pages.", err.message)
            );
          } else {
            setPagePreviewError(err instanceof Error ? err.message : t("Page preview is unavailable."));
          }
        }
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
      controller.abort();
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [token, target, pageNum]);

  function showPage(next: number) {
    if (next < 1 || next > pageCount || next === pageNum) return;
    setPagePreviewUrl(null);
    setPagePreviewError(null);
    setPageNum(next);
  }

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
            <h2 id="evidence-modal-title" style={{ margin: 0, overflowWrap: "anywhere", fontFamily: "var(--font-serif)", fontSize: "1.12rem" }}>
              {target.filename} {target.version ? <span className="mono-num">v{target.version}</span> : null}
            </h2>
            <p className="section-caption" style={{ margin: "2px 0 0" }}>
              {pageCount > 1 ? t("Page {0} of {1}", pageNum, pageCount) : <>{t("Page")} {pageNum}</>}
              {target.evidenceId ? (" " + t("· Evidence {0}", target.evidenceId.slice(0, 8))) : ""}
            </p>
          </div>
          <button ref={closeBtnRef} type="button" className="btn btn-sm" onClick={onClose}>
            {t("Close (Esc)")}
          </button>
        </div>

        {pageCount > 1 && (
          <div className="preview-navigation" role="group" aria-label={t("Preview pages")}>
            <button type="button" className="btn btn-sm" aria-label={t("Previous page")}
              disabled={pageNum === 1} onClick={() => showPage(pageNum - 1)}>
              <ChevronLeft size={17} aria-hidden="true" />
            </button>
            <select className="field-select" value={pageNum} aria-label={t("Source Page")}
              onChange={event => showPage(Number(event.target.value))}>
              {Array.from({length: pageCount}, (_, i) => (
                <option key={i} value={i + 1}>{t("Page {0} of {1}", i + 1, pageCount)}</option>
              ))}
            </select>
            <button type="button" className="btn btn-sm" aria-label={t("Next page")}
              disabled={pageNum === pageCount} onClick={() => showPage(pageNum + 1)}>
              <ChevronRight size={17} aria-hidden="true" />
            </button>
          </div>
        )}

        {loading && (
          <div className="state-box" role="status">
            {t("Loading source evidence...")}
          </div>
        )}

        {error && (
          <div className="state-box state-error" role="alert" style={{ marginBottom: "12px" }}>
            {error}
          </div>
        )}

        {fieldName && (
          <div className="panel-subtle" style={{ marginBottom: "14px" }}>
            <div className="section-caption">{t("Extracted Value")}</div>
            <div className="mono-num" style={{ fontWeight: 700, fontSize: "0.96rem", marginTop: "2px" }}>
              {fieldName}: {fieldValue || t("(empty)")}
            </div>
            {cropB64 ? (
              <div style={{ marginTop: "10px" }}>
                <div className="section-caption" style={{ marginBottom: "4px" }}>
                  {t("Source region crop:")}
                </div>
                <img
                  src={`data:image/png;base64,${cropB64}`}
                  alt={t("Evidence crop for field {0} on page {1}", fieldName, target.pageNum)}
                  width={420}
                  height={96}
                  className="evidence-preview-img"
                />
              </div>
            ) : (
              <p className="section-caption" style={{ margin: "8px 0 0" }}>
                {t("Region crop is hidden because the active account does not hold")} <code>pii:read_unmasked</code> {t("permission (or this field came from a digital PDF text layer).")}
              </p>
            )}
          </div>
        )}

        <div>
          {pageCount === 1 && <div className="section-caption" style={{ fontWeight: 600, marginBottom: "6px" }}>
            {t("Source Page")} {pageNum}
          </div>}
          {pagePreviewUrl ? (
            <img
              src={pagePreviewUrl}
              alt={t("Page {0} of {1}", pageNum, target.filename)}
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
