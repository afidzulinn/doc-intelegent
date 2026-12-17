import { t, translatedLabel } from "../i18n";
import { useEffect, useState } from "react";
import { DocumentDetail, FieldLabels, fetchDocumentDetail, fetchFieldLabels } from "../api/client";
import { humanizeFieldName } from "../labels";
import { DetectedTablesSection, ExtractedTextViewer, GenericPairsSection } from "./ReadingResultPanels";
import { ConfidenceMark } from "./ConfidenceMark";

interface Props {
  token: string;
  documentId: string;
  /** Changes whenever the document finishes another step, so the values are fetched again. */
  refreshKey: string;
}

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
  const pairs = detail.generic_pairs ?? [];
  const tables = detail.detected_tables ?? [];
  return (
    <div className="flow-result">
      {values.length > 0 && (
        <dl className="flow-values">
          {values.map((f) => (
            <div key={f.id} data-review={f.status === "perlu_verifikasi" ? "true" : "false"}>
              <dt>{translatedLabel(labels?.fields[f.field_name]) ?? humanizeFieldName(f.field_name)}</dt>
              <dd>
                <span className="field-value">
                  {f.field_name === "jenis_sertifikat" || f.field_name === "tipe_sertifikat"
                    ? translatedLabel(labels?.certificateTypes[f.field_value ?? ""]) ?? f.field_value
                    : f.field_value}
                </span>
                <ConfidenceMark value={f.confidence} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {members > 0 && <p className="flow-result-more">{members} {t("family member rows available in Documents.")}</p>}
      <GenericPairsSection pairs={pairs}/>
      <DetectedTablesSection tables={tables}/>
      {detail.pages.length>0 && <details className="flow-source">
        <summary>{t("Review source text by page")}</summary>
        <ExtractedTextViewer pages={detail.pages} compact/>
      </details>}
    </div>
  );
}
