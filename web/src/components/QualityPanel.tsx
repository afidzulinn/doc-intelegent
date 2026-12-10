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
    return certificateTypes[schemaKey] ?? (schemaKey === "umum" ? "Other certificate" : schemaKey);
  }
  return BASE_TYPE_LABELS[key] ?? key;
}

function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "-" : `${Math.round(value * 100)}%`;
}

type Verdict = { tone: "good" | "warn" | "neutral"; label: string };

/** A plain reading of the numbers: can the automatic values be relied on yet? */
function verdict(row: FieldQualityRow): Verdict {
  if (row.auto_accepted_reviewed === 0) return { tone: "neutral", label: "Not reviewed yet" };
  if (row.auto_accepted_reviewed < ENOUGH_CHECKS) return { tone: "neutral", label: "Needs more reviews" };
  const cautious = row.auto_accepted_accuracy_lower_95 ?? row.auto_accepted_accuracy ?? 0;
  if (cautious >= 0.95) return { tone: "good", label: "Reliable" };
  if (cautious >= 0.85) return { tone: "warn", label: "Good, keep checking" };
  return { tone: "warn", label: "Frequent errors, check all" };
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
      <span className="quality-row-count">{checked ? `${right} of ${checked} correct` : "not reviewed"}</span>
      <span className="quality-verdict" data-tone={v.tone}>
        {v.label}
      </span>
    </li>
  );
}

function TechnicalTable({ report, certificateTypes }: { report: FieldQualityReport; certificateTypes: Record<string, string> }) {
  const rows = [
    ...report.by_document_type.map((r) => ({ label: typeLabel(r.document_type, certificateTypes), row: r as FieldQualityRow })),
    { label: "All documents", row: report.overall },
  ];
  return (
    <details className="tech-details">
      <summary>Technical details</summary>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Document type</th>
              <th className="num-right">Auto-accepted reviewed</th>
              <th className="num-right">Correct</th>
              <th className="num-right">95% lower bound</th>
              <th className="num-right">Wrong passed</th>
              <th className="num-right">Random sample</th>
              <th className="num-right">Flagged truly wrong</th>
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
        Computed from the first review of each field. The 95% lower bound is a conservative estimate that accounts for small sample sizes.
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
        if (active) setError(err instanceof Error ? err.message : "Failed to load accuracy metrics.");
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
        Extraction accuracy on your documents
      </h2>

      {error && (
        <div className="state-box state-error" role="alert">
          {error}
        </div>
      )}

      {overall && checked === 0 && (
        <p className="quality-empty">
          No values have been reviewed by an officer yet. Open a document, compare the extracted values against the source image, and save. Every review updates these counts.
        </p>
      )}

      {report && overall && checked > 0 && (
        <>
          <p className="quality-headline">
            Out of <strong>{checked}</strong> reviewed values, <strong>{right}</strong> were correct
            {overall.auto_accepted_corrected > 0 ? (
              <>
                {" "}
                and <strong>{overall.auto_accepted_corrected}</strong> required correction
              </>
            ) : null}
            .
          </p>
          {checked < ENOUGH_CHECKS && (
            <p className="section-caption">
              Only {checked} values reviewed so far. Estimates become reliable after about {ENOUGH_CHECKS} reviews per document type, including random audits on Ready documents.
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
