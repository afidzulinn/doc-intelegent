import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import { type DocumentDetail, type ExtractedFieldItem, type UserProfile } from "../api/client";
import { AgentProcessing } from "../components/AgentProcessing";
import { t } from "../i18n";

interface Props {
  field: ExtractedFieldItem;
  name: string;
  token: string;
  user: UserProfile;
  doc: DocumentDetail;
  remaining: number;
  busy: boolean;
  sourceLoaded: boolean;
  onSave: (field: ExtractedFieldItem, value: string, missing: boolean) => void;
  onDirty: (dirty: boolean) => void;
  onCancel?: () => void;
}

export function FieldCheck({field, name, token, user, doc, remaining, busy, sourceLoaded, onSave, onDirty, onCancel}: Props) {
  const original = field.field_value ?? "";
  const [draft, setDraft] = useState(original);
  const [missing, setMissing] = useState(false);
  const dirty = draft !== original || missing;
  useEffect(() => {
    onDirty(dirty);
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      onDirty(false);
    };
  }, [dirty, onDirty]);
  const optional = doc.doc_type === "dokumen_umum" && ["label", "narrative", "qwen-vl"].includes(field.ocr_engine ?? "");
  const masked = !user.permissions.includes("pii:read_unmasked") &&
    (["nik", "npwp", "nomor_npwp"].includes(field.field_name) || /\*{2,}/.test(original));
  const conflict = field.ocr_engine === "conflict";
  return <div className="cw-field">
    <h2>{t("Check this field")}</h2>
    {remaining > 0 && <p role="status">{t("{0} of {1} fields still need checking.", remaining, doc.fields.length)}</p>}
    <p>{conflict ? t("Readings disagree. Compare the candidates with the document.")
      : t("Compare the value with page {0}. Correct it here if needed.", field.page_num)}</p>
    <label htmlFor="cw-value">{name}</label>
    <textarea id="cw-value" rows={2} autoComplete="off" spellCheck={false} disabled={busy || missing || masked}
      value={draft} onChange={e => setDraft(e.target.value)}/>
    {masked && <p role="alert">{t("A reviewer with access to unmasked values is needed.")}</p>}
    {optional && !masked && <label className="cw-missing">
      <input type="checkbox" checked={missing} disabled={busy} onChange={e => setMissing(e.target.checked)}/>
      {t("This value is absent from the document.")}
    </label>}
    {conflict && <AgentProcessing token={token} user={user} documentId={doc.document_id}
      versionId={doc.active_version_id} field={field.field_name} onUse={value => setDraft(value)}/>}
    <button className="btn btn-primary" disabled={busy || !sourceLoaded || masked || (!missing && !draft.trim())}
      onClick={() => onSave(field, draft, missing)}>
      <Check size={18} aria-hidden="true"/>
      {busy ? t("Saving...") : missing ? t("Save as missing") : draft !== original ? t("Save correction") : t("Matches the source")}
    </button>
    {dirty ? <button className="cw-link" disabled={busy} onClick={() => { setDraft(original); setMissing(false); }}>
      {t("Discard edit")}</button>
      : onCancel && <button className="cw-link" disabled={busy} onClick={onCancel}>{t("Cancel")}</button>}
  </div>;
}
