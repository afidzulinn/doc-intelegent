import { t } from "../i18n";
import { FormEvent, useEffect, useRef, useState } from "react";
import { RegionRead, RelativeBox, fetchReadingImageUrl, readRegion, teachRegion } from "../api/regions";
import { RegionPicker } from "./RegionPicker";

export interface TeachTarget {
  documentId: string;
  filename: string;
  pageCount: number;
  pageNum: number;
  /** The field being corrected. Leave out to add a new piece of data. */
  field?: { id: string; name: string; label: string };
}

interface Props {
  token: string;
  target: TeachTarget | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}

/** Point at a value on the page: draw a box, check what was read, save it and remember the place. */
export function TeachRegionModal({ token, target, onClose, onSaved }: Props) {
  const [pageNum, setPageNum] = useState(1);
  const [imageUrl, setImageUrl] = useState<string | null>(null);
  const [box, setBox] = useState<RelativeBox | null>(null);
  const [read, setRead] = useState<RegionRead | null>(null);
  const [value, setValue] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState<"reading" | "saving" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closeBtn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!target) return;
    setPageNum(target.pageNum);
    setLabel("");
    closeBtn.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [target, onClose]);

  useEffect(() => {
    if (!target) return;
    let active = true;
    let created: string | null = null;
    setImageUrl(null);
    setBox(null);
    setRead(null);
    setValue("");
    setError(null);
    fetchReadingImageUrl(token, target.documentId, pageNum)
      .then((url) => {
        created = url;
        if (active) setImageUrl(url);
      })
      .catch((err) => active && setError(err instanceof Error ? err.message : t("Failed to load page image.")));
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [token, target, pageNum]);

  if (!target) return null;

  async function handleBox(next: RelativeBox) {
    if (!target) return;
    setBox(next);
    setBusy("reading");
    setError(null);
    try {
      const result = await readRegion(token, target.documentId, pageNum, next, target.field?.name ?? null);
      setRead(result);
      setValue(result.value);
    } catch (err) {
      setRead(null);
      setError(err instanceof Error ? err.message : t("Failed to read the selected region."));
    } finally {
      setBusy(null);
    }
  }

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    if (!target || !box) return;
    setBusy("saving");
    setError(null);
    try {
      await teachRegion(token, target.documentId, {
        page_num: pageNum,
        bbox: box,
        value: value.trim(),
        ...(target.field ? { field_id: target.field.id } : { label: label.trim() }),
      });
      onSaved(t("{0} saved. Future files of the same type will be read from this location.", target.field?.label ?? label.trim()));
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Failed to save region."));
    } finally {
      setBusy(null);
    }
  }

  const canSave = Boolean(box) && value.trim().length > 0 && (Boolean(target.field) || label.trim().length >= 2) && busy === null;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-dialog teach-dialog" role="dialog" aria-modal="true" aria-labelledby="teach-title">
        <div className="teach-head">
          <div>
            <h2 id="teach-title">{target.field ? t("Mark location: {0}", target.field.label) : t("Add field from page")}</h2>
            <p className="section-caption">{target.filename}</p>
          </div>
          <button ref={closeBtn} type="button" className="btn btn-sm" onClick={onClose}>
            {t("Close (Esc)")}
          </button>
        </div>

        <div className="teach-body">
          <div className="teach-page">
            <p className="teach-hint">{t("Drag a box around the correct text on the page.")}</p>
            {imageUrl ? (
              <RegionPicker imageUrl={imageUrl} alt={t("Page {0} of {1}", pageNum, target.filename)} box={box} onChange={(next) => void handleBox(next)} />
            ) : (
              !error && (
                <div className="state-box" role="status">
                  {t("Loading page image...")}
                </div>
              )
            )}
          </div>

          <form className="teach-side" onSubmit={handleSave}>
            {target.pageCount > 1 && (
              <div className="field-group">
                <label className="field-label" htmlFor="teach-page">
                  {t("Page")}
                </label>
                <select id="teach-page" className="field-select" value={pageNum} onChange={(e) => setPageNum(Number(e.target.value))}>
                  {Array.from({ length: target.pageCount }, (_, i) => i + 1).map((n) => (
                    <option key={n} value={n}>
                      {t("Page")} {n}
                    </option>
                  ))}
                </select>
              </div>
            )}

            {!target.field && (
              <div className="field-group">
                <label className="field-label" htmlFor="teach-label">
                  {t("Field name")}
                </label>
                <input id="teach-label" className="field-input" value={label} onChange={(e) => setLabel(e.target.value)} placeholder={t("Example: Port of loading")} maxLength={60} autoComplete="off" />
              </div>
            )}

            <div className="field-group">
              <label className="field-label" htmlFor="teach-value">
                {t("Verified value")}
              </label>
              <textarea
                id="teach-value"
                className="field-textarea"
                rows={3}
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder={box ? "" : t("Draw a box first and the extracted text will appear here")}
                maxLength={400}
              />
            </div>

            <p className="teach-status" role="status">
              {busy === "reading" && t("Reading selected box...")}
              {busy !== "reading" && read && !read.text && t("No text was detected in that box. Type the value manually or draw the box again.")}
              {busy !== "reading" && read?.text && !read.valid && t("Extracted, but the format looks unusual for this field. Please verify before saving.")}
              {busy !== "reading" && read?.text && read.valid && t("Extracted. Edit if needed, then save.")}
            </p>

            {error && (
              <div className="state-box state-error" role="alert">
                {error}
              </div>
            )}

            <button type="submit" className="btn btn-primary" disabled={!canSave}>
              {busy === "saving" ? t("Saving...") : t("Save and remember location")}
            </button>
            <p className="teach-note">{t("The value is saved to this document. The box location is remembered so future documents of the same type read from the same area.")}</p>
          </form>
        </div>
      </div>
    </div>
  );
}
