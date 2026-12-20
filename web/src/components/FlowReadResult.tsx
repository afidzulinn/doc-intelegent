import { t, translatedLabel } from "../i18n";
import { useEffect, useState } from "react";
import { DocumentDetail, FieldLabels, fetchDocumentDetail, fetchFieldLabels } from "../api/client";
import { humanizeFieldName } from "../labels";
import { DetectedTablesSection, ExtractedTextViewer, GenericPairsSection } from "./ReadingResultPanels";
import { ConfidenceMark } from "./ConfidenceMark";

interface Props {
  token: string;
  documentId: string;
  versionId?: string;
  /** Changes whenever the document finishes another step, so the values are fetched again. */
  refreshKey: string;
}

/** What the reader got out of the document: the values it extracted and how sure it was. */
export function FlowReadResult({ token, documentId, versionId, refreshKey }: Props) {
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [labels, setLabels] = useState<FieldLabels | null>(null);

  useEffect(() => {
    let active = true;
    void fetchFieldLabels(token).then((l) => active && setLabels(l)).catch(() => active && setLabels(null));
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    let active = true;
    setDetail(null);
    setFailed(false);
    fetchDocumentDetail(token, documentId)
      .then((d) => active && setDetail(d))
      .catch(() => active && setFailed(true));
    return () => {
      active = false;
    };
  }, [token, documentId, versionId, refreshKey]);

  if (failed || (detail && versionId && detail.active_version_id && detail.active_version_id !== versionId))
    return <p role="alert">{t("Request failed. Check permissions and document version.")}</p>;
  if (!detail || detail.document_id !== documentId) return <p role="status">{t("Loading document trace...")}</p>;
  const values = detail.fields.filter((f) => f.field_value || f.ocr_engine === "conflict");
  const members = detail.kk_members.length;
  const pairs = detail.generic_pairs ?? [];
  const tables = detail.detected_tables ?? [];
  return (
    <div className="flow-result">
      {values.length > 0 && (
        <dl className="flow-values">
          {values.map((f) => (
            <div key={f.id} data-review={f.status === "perlu_verifikasi" ? "true" : "false"}>
              <dt>{translatedLabel(labels?.fields[f.field_name]) ?? humanizeFieldName(f.field_name)}
                {f.bbox && " · "+t("P.")+" "+f.page_num}
                {f.status==="perlu_verifikasi" && " · "+t("Needs verification")}
              </dt>
              <dd>
                <span className="field-value">
                  {f.field_name === "jenis_sertifikat" || f.field_name === "tipe_sertifikat"
                    ? translatedLabel(labels?.certificateTypes[f.field_value ?? ""]) ?? f.field_value
                    : f.field_value ?? t("Conflicting readings")}
                </span>
                <ConfidenceMark value={f.field_value ? f.confidence : null} />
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
