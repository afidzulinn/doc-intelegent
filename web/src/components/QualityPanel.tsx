import { useEffect, useState } from "react";
import { fetchFieldQuality, FieldQualityReport, FieldQualityRow } from "../api/client";

interface Props {
  token: string;
  /** Changes whenever documents may have been reviewed, so the numbers are reloaded. */
  refreshKey: number;
  certificateTypes: Record<string, string>;
}

const BASE_TYPE_LABELS: Record<string, string> = {
  ktp: "KTP",
  kk: "Kartu Keluarga",
  npwp: "NPWP",
  dokumen_umum: "Dokumen umum",
  unrecognized: "Belum dikenali",
};

/** Below this many checked values a percentage says little, so the panel says so instead. */
const ENOUGH_CHECKS = 30;

function typeLabel(key: string, certificateTypes: Record<string, string>): string {
  if (key.startsWith("sertifikat:")) {
    const schemaKey = key.slice("sertifikat:".length);
    return certificateTypes[schemaKey] ?? (schemaKey === "umum" ? "Sertifikat lain" : schemaKey);
  }
  return BASE_TYPE_LABELS[key] ?? key;
}

function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "-" : `${Math.round(value * 100)}%`;
}

type Verdict = { tone: "good" | "warn" | "neutral"; label: string };

/** A plain reading of the numbers: can the automatic values be relied on yet? */
function verdict(row: FieldQualityRow): Verdict {
  if (row.auto_accepted_reviewed === 0) return { tone: "neutral", label: "Belum ada yang dicek" };
  if (row.auto_accepted_reviewed < ENOUGH_CHECKS) return { tone: "neutral", label: "Perlu lebih banyak pengecekan" };
  const cautious = row.auto_accepted_accuracy_lower_95 ?? row.auto_accepted_accuracy ?? 0;
  if (cautious >= 0.95) return { tone: "good", label: "Bisa diandalkan" };
  if (cautious >= 0.85) return { tone: "warn", label: "Cukup baik, tetap dicek" };
  return { tone: "warn", label: "Sering keliru, periksa semua" };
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
      <span className="quality-row-count">{checked ? `${right} dari ${checked} benar` : "belum dicek"}</span>
      <span className="quality-verdict" data-tone={v.tone}>
        {v.label}
      </span>
    </li>
  );
}

function TechnicalTable({ report, certificateTypes }: { report: FieldQualityReport; certificateTypes: Record<string, string> }) {
  const rows = [...report.by_document_type.map((r) => ({ label: typeLabel(r.document_type, certificateTypes), row: r as FieldQualityRow })), { label: "Semua", row: report.overall }];
  return (
    <details className="tech-details">
      <summary>Rincian untuk tim teknis</summary>
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>Jenis dokumen</th>
              <th className="num-right">Nilai otomatis dicek</th>
              <th className="num-right">Benar</th>
              <th className="num-right">Batas bawah 95%</th>
              <th className="num-right">Salah lolos</th>
              <th className="num-right">Sampel acak</th>
              <th className="num-right">Tanda cek yang memang salah</th>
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
        Dihitung dari pemeriksaan pertama tiap nilai. Batas bawah 95% adalah perkiraan hati-hati yang memperhitungkan
        sedikitnya contoh.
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
        if (active) setError(err instanceof Error ? err.message : "Gagal memuat hasil pengecekan.");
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
        Seberapa tepat hasil baca pada dokumen Anda
      </h2>

      {error && (
        <div className="state-box state-error" role="alert">
          {error}
        </div>
      )}

      {overall && checked === 0 && (
        <p className="quality-empty">
          Belum ada nilai yang dicek petugas. Buka satu dokumen, bandingkan nilainya dengan gambar aslinya, lalu simpan.
          Setiap nilai yang dicek menambah angka di sini.
        </p>
      )}

      {report && overall && checked > 0 && (
        <>
          <p className="quality-headline">
            Dari <strong>{checked}</strong> nilai yang sudah dicek petugas, <strong>{right}</strong> benar
            {overall.auto_accepted_corrected > 0 ? (
              <>
                {" "}
                dan <strong>{overall.auto_accepted_corrected}</strong> harus diperbaiki
              </>
            ) : null}
            .
          </p>
          {checked < ENOUGH_CHECKS && (
            <p className="section-caption">
              Baru {checked} nilai yang dicek. Angkanya mulai bisa dipercaya setelah sekitar {ENOUGH_CHECKS} nilai per
              jenis dokumen, termasuk dari dokumen yang sudah berstatus Siap.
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
