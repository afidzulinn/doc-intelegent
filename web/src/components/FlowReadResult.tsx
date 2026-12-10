import { useEffect, useState } from "react";
import { DocumentDetail, FieldLabels, fetchDocumentDetail, fetchFieldLabels } from "../api/client";
import { humanizeFieldName } from "../labels";
import { ConfidenceMark } from "./ConfidenceMark";

interface Props {
  token: string;
  documentId: string;
  /** Changes whenever the document finishes another step, so the values are fetched again. */
  refreshKey: string;
}

const SHOWN_VALUES = 8;

/** What the reader got out of the document: the values it extracted and how sure it was. */
export function FlowReadResult({ token, documentId, refreshKey }: Props) {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [labels, setLabels] = useState<FieldLabels | null>(null);

  useEffect(() => {
    let active = true;
    void fetchFieldLabels(token).then((l) => active && setLabels(l));
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    let active = true;
    setDetail(null);
    fetchDocumentDetail(token, documentId)
      .then((d) => active && setDetail(d))
      .catch(() => active && setDetail(null));
    return () => {
      active = false;
    };
  }, [token, documentId, refreshKey]);

  if (!detail) return null;
  const values = detail.fields.filter((f) => f.field_value);
  const members = detail.kk_members.length;
  if (values.length === 0 && members === 0) {
    return (
      <p className="flow-result-empty">
        No structured values were recognized for this document yet. You can mark fields directly on the page image on the Documents page.
      </p>
    );
  }

  return (
    <div className="flow-result">
      {values.length > 0 && (
        <dl className="flow-values">
          {values.slice(0, SHOWN_VALUES).map((f) => (
            <div key={f.id} data-review={f.status === "perlu_verifikasi" ? "true" : "false"}>
              <dt>{labels?.fields[f.field_name] ?? humanizeFieldName(f.field_name)}</dt>
              <dd>
                <span className="field-value">
                  {f.field_name === "jenis_sertifikat" || f.field_name === "tipe_sertifikat"
                    ? labels?.certificateTypes[f.field_value ?? ""] ?? f.field_value
                    : f.field_value}
                </span>
                <ConfidenceMark value={f.confidence} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      <p className="flow-result-more">
        {values.length > SHOWN_VALUES && `${values.length - SHOWN_VALUES} more values are not shown here. `}
        {members > 0 && `${members} family member rows extracted. `}
        <a href="#/dokumen">View all values and page images on the Documents page</a>
      </p>
    </div>
  );
}
