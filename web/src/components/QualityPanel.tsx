import { t, translatedLabel } from "../i18n";
import { useEffect, useState } from "react";
import { fetchFieldQuality, FieldQualityReport, FieldQualityRow } from "../api/client";

interface Props {
  token: string;
  /** Changes whenever documents may have been reviewed, so the numbers are reloaded. */
  refreshKey: number;
  certificateTypes: Record<string, string>;
}

const BASE_TYPE_LABELS: Record<string, string> = {
  ktp: "KTP (National ID)",
  kk: "Family Card (KK)",
  npwp: "Tax ID (NPWP)",
  dokumen_umum: "General document",
  unrecognized: "Unrecognized",
};

/** Below this many checked values a percentage says little, so the panel says so instead. */
const ENOUGH_CHECKS = 30;

function typeLabel(key: string, certificateTypes: Record<string, string>): string {
  if (key.startsWith("sertifikat:")) {
    const schemaKey = key.slice("sertifikat:".length);
    return translatedLabel(certificateTypes[schemaKey]) ?? (schemaKey === "umum" ? t("Other certificate") : schemaKey);
  }
  return translatedLabel(BASE_TYPE_LABELS[key]) ?? key;
}

function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "-" : `${Math.round(value * 100)}%`;
}

type Verdict = { tone: "good" | "warn" | "neutral"; label: string };

/** A plain reading of the numbers: can the automatic values be relied on yet? */
function verdict(row: FieldQualityRow): Verdict {
  if (row.auto_accepted_reviewed === 0) return { tone: "neutral", label: t("Not reviewed yet") };
  if (row.auto_accepted_reviewed < ENOUGH_CHECKS) return { tone: "neutral", label: t("Needs more reviews") };
  const cautious = row.auto_accepted_accuracy_lower_95 ?? row.auto_accepted_accuracy ?? 0;
  if (cautious >= 0.95) return { tone: "good", label: t("Reliable") };
  if (cautious >= 0.85) return { tone: "warn", label: t("Good, keep checking") };
  return { tone: "warn", label: t("Frequent errors, check all") };
}

function TypeRow({ label, row }: { label: string; row: FieldQualityRow }) {
  const checked = row.auto_accepted_reviewed;
  const right = checked - row.auto_accepted_corrected;
  const v = verdict(row);
  return (
    <li className="quality-row">
      <span className="quality-row-label">{label}</span>
      <span className="quality-bar" aria-hidden="true">
        <span style={{ width: checked ? `${(right / checked) * 100}%` : "0%" }} />
      </span>
      <span className="quality-row-count">{checked ? t("{0} of {1} correct", right, checked) : t("not reviewed")}</span>
      <span className="quality-verdict" data-tone={v.tone}>
        {v.label}
      </span>
    </li>
  );
}

function TechnicalTable({ report, certificateTypes }: { report: FieldQualityReport; certificateTypes: Record<string, string> }) {
  const rows = [
    ...report.by_document_type.map((r) => ({ label: typeLabel(r.document_type, certificateTypes), row: r as FieldQualityRow })),
    { label: t("All documents"), row: report.overall },
  ];
  return (
    <details className="tech-details">
      <summary>{t("Technical details")}</summary>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("Document type")}</th>
              <th className="num-right">{t("Auto-accepted reviewed")}</th>
              <th className="num-right">{t("Correct")}</th>
              <th className="num-right">{t("95% lower bound")}</th>
              <th className="num-right">{t("Wrong passed")}</th>
              <th className="num-right">{t("Random sample")}</th>
              <th className="num-right">{t("Flagged truly wrong")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ label, row }) => (
              <tr key={label}>
                <td>{label}</td>
                <td className="num-right">
                  {row.auto_accepted_reviewed} / {row.auto_accepted_total}
                </td>
                <td className="num-right">{percent(row.auto_accepted_accuracy)}</td>
                <td className="num-right">{percent(row.auto_accepted_accuracy_lower_95)}</td>
                <td className="num-right">{row.auto_accepted_corrected}</td>
                <td className="num-right">{row.audit_sample_reviewed ?? 0}</td>
                <td className="num-right">
                  {row.flagged_corrected} / {row.flagged_reviewed}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="section-caption">
        {t("Computed from the first review of each field. The 95% lower bound is a conservative estimate that accounts for small sample sizes.")}
      </p>
    </details>
  );
}

/** How often the automatic reading is right on this workspace's own documents, in plain words. */
export function QualityPanel({ token, refreshKey, certificateTypes }: Props) {
  const [report, setReport] = useState<FieldQualityReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setError(null);
    fetchFieldQuality(token)
      .then((data) => {
        if (active) setReport(data);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : t("Failed to load accuracy metrics."));
      });
    return () => {
      active = false;
    };
  }, [token, refreshKey]);

  const overall = report?.overall;
  const checked = overall?.auto_accepted_reviewed ?? 0;
  const right = checked - (overall?.auto_accepted_corrected ?? 0);

  return (
    <section className="panel quality-panel" aria-labelledby="quality-heading">
      <h2 id="quality-heading" className="panel-title">
        {t("Extraction accuracy on your documents")}
      </h2>

      {error && (
        <div className="state-box state-error" role="alert">
          {error}
        </div>
      )}

      {overall && checked === 0 && (
        <p className="quality-empty">
          {t("No values have been reviewed by an officer yet. Open a document, compare the extracted values against the source image, and save. Every review updates these counts.")}
        </p>
      )}

      {report && overall && checked > 0 && (
        <>
          <p className="quality-headline">
            {t("Out of")} <strong>{checked}</strong> {t("reviewed values,")} <strong>{right}</strong> {t("were correct")}
            {overall.auto_accepted_corrected > 0 ? (
              <>
                {" "}
                {t("and")} <strong>{overall.auto_accepted_corrected}</strong> {t("required correction")}
              </>
            ) : null}
            .
          </p>
          {checked < ENOUGH_CHECKS && (
            <p className="section-caption">
              {t("Only")} {checked} {t("values reviewed so far. Estimates become reliable after about")} {ENOUGH_CHECKS} {t("reviews per document type, including random audits on Ready documents.")}
            </p>
          )}
          <ul className="quality-list">
            {report.by_document_type.map((row) => (
              <TypeRow key={row.document_type} label={typeLabel(row.document_type, certificateTypes)} row={row} />
            ))}
          </ul>
          <TechnicalTable report={report} certificateTypes={certificateTypes} />
        </>
      )}
    </section>
  );
}
