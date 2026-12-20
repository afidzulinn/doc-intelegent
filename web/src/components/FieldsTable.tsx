import { t, translatedLabel } from "../i18n";
import { ExtractedFieldItem, FieldLabels } from "../api/client";
import { humanizeFieldName, statusBadgeClass, statusLabel } from "../labels";
import { ConfidenceMark } from "./ConfidenceMark";

interface Props {
  fields: ExtractedFieldItem[];
  labels: FieldLabels | null;
  canReview: boolean;
  onEvidence: (field: ExtractedFieldItem) => void;
  onEdit: (field: ExtractedFieldItem) => void;
  onTeach: (field: ExtractedFieldItem, label: string) => void;
}

/** The values read from one document, each with its status and the ways to check or correct it. */
export function FieldsTable({ fields, labels, canReview, onEvidence, onEdit, onTeach }: Props) {
  if (fields.length === 0) {
    return (
      <div className="state-box">
        {t("No structured fields were recognized for this document yet. Mark any field directly on the page image, and future files of the same type will be read from that location.")}
      </div>
    );
  }

  return (
    <div className="table-scroll">
      <table className="data-table">
        <thead>
          <tr>
            <th>{t("Field")}</th>
            <th>{t("Value")}</th>
            <th>Status</th>
            <th>{t("Reader score")}</th>
            <th className="num-right">{t("Actions")}</th>
          </tr>
        </thead>
        <tbody>
          {fields.map((f) => {
            const label = translatedLabel(labels?.fields[f.field_name]) ?? humanizeFieldName(f.field_name);
            const shown =
              f.field_name === "tipe_sertifikat" && f.field_value
                ? translatedLabel(labels?.certificateTypes[f.field_value]) ?? f.field_value
                : f.field_value;
            return (
              <tr key={f.id}>
                <td>
                  <div style={{ fontWeight: 600 }}>{label}</div>
                  {(f.ocr_engine!=="conflict" || f.reviewed_by) &&
                    <div className="section-caption">{t("Page")} {f.page_num}</div>}
                  {f.ocr_engine==="narrative" && <div className="section-caption">{t("From a sentence")}</div>}
                  {f.ocr_engine==="label" && <div className="section-caption">{t("From a label")}</div>}
                </td>
                <td>{shown ? <span className="field-value">{shown}</span> :
                  <span className="field-empty">{t(f.ocr_engine==="conflict" ? "Conflicting readings" : "Not found")}</span>}</td>
                <td>
                  <span className={statusBadgeClass(f.status)}>{statusLabel(f.status)}</span>
                </td>
                <td>
                  <ConfidenceMark value={f.field_value ? f.confidence : null} />
                </td>
                <td className="num-right">
                  <div className="table-actions" style={{ justifyContent: "flex-end" }}>
                    <button type="button" className="btn btn-sm" onClick={() => onEvidence(f)}>
                      {t("View evidence")}
                    </button>
                    {canReview && (
                      <>
                        <button type="button" className="btn btn-sm" onClick={() => onEdit(f)}>
                          {t("Verify")}
                        </button>
                        <button type="button" className="btn btn-sm" onClick={() => onTeach(f, label)}>
                          {t("Mark on page")}
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
