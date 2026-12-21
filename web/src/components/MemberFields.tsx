import { type FormEvent, useState } from "react";
import { type KKMemberItem } from "../api/client";
import { t } from "../i18n";
import { request } from "../workflow/workflowApi";

/** Member columns with an optional correction form. listed: the caller already shows the values. */
export function MemberFields({member,token,documentId,version,canEdit,onSaved,listed=false}:{
  member:KKMemberItem; token:string; documentId:string; version:string;
  canEdit:boolean; onSaved:()=>Promise<void>; listed?:boolean;
}) {
  const [column,setColumn] = useState("nama_lengkap");
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState(false);
  const fields = member.member_fields;
  if (!fields) return null;
  const name = (key:string)=>key.replaceAll("_"," ");
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = String(new FormData(event.currentTarget).get("value")??"").trim();
    if (value === (fields?.[column] ?? "")) return;
    setBusy(true);
    setError(false);
    try {
      await request(token,"documents/"+encodeURIComponent(documentId)+"/workflow/"+encodeURIComponent(version)+
        "/members/"+encodeURIComponent(member.id),{method:"PATCH",body:JSON.stringify({column,value:value||null})});
      await onSaved();
    } catch {
      setError(true);
    } finally {
      setBusy(false);
    }
  }
  return <details className="member-fields">
    <summary>{t(listed ? "Correct member field" : "Member fields")}</summary>
    {!listed && <dl>{Object.entries(fields).map(([key,value])=><div key={key}>
      <dt>{name(key)}</dt><dd><strong>{value??t("Not found")}</strong></dd>
    </div>)}</dl>}
    {canEdit && <form onSubmit={submit}>
      <label>{t("Correct member field")}
        <select disabled={busy} value={column} onChange={e=>setColumn(e.target.value)}>
          {Object.keys(fields).map(key=><option key={key} value={key}>{name(key)}</option>)}
        </select>
      </label>
      <input aria-label={name(column)} autoComplete="off" name="value" key={column}
        disabled={busy} defaultValue={fields[column]??""} maxLength={240}/>
      <small>{t("Verify the row again after a correction.")}</small>
      <button type="submit" disabled={busy} className="btn btn-sm">{t("Save correction")}</button>
      {error && <span role="alert">{t("Could not save the member field.")}</span>}
    </form>}
  </details>;
}
