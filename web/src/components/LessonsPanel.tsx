import { t, translatedLabel } from "../i18n";
import { useCallback, useEffect, useState } from "react";
import { Lesson, fetchLessons, forgetLesson } from "../api/regions";

interface Props {
  token: string;
  canForget: boolean;
  /** Changes whenever something new may have been taught, so the list is fetched again. */
  refreshKey: number;
  certificateTypes: Record<string, string>;
}

const BASE_KINDS: Record<string, string> = {
  ktp: "KTP (National ID)",
  kk: "Family Card (KK)",
  npwp: "Tax ID (NPWP)",
  dokumen_umum: "General document",
  "sertifikat:umum": "Other certificate",
};

function kindLabel(docKind: string, certificateTypes: Record<string, string>): string {
  if (BASE_KINDS[docKind]) return t(BASE_KINDS[docKind]);
  const key = docKind.startsWith("sertifikat:") ? docKind.slice("sertifikat:".length) : docKind;
  return translatedLabel(certificateTypes[key]) ?? key;
}

/** What officers have taught the reader so far, with a way to make it forget. */
export function LessonsPanel({ token, canForget, refreshKey, certificateTypes }: Props) {
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    fetchLessons(token)
      .then((list) => {
        setLessons(list);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : t("Failed to load taught locations.")));
  }, [token]);

  useEffect(() => {
    load();
    // A typed correction is located on the page after the response, so look once more shortly after
    const again = window.setTimeout(load, 2500);
    return () => window.clearTimeout(again);
  }, [load, refreshKey]);

  async function handleForget(lesson: Lesson) {
    try {
      await forgetLesson(token, lesson.id);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Failed to remove lesson."));
    }
  }

  if (lessons.length === 0 && !error) return null;

  return (
    <details className="lessons-panel">
      <summary>
        {t("Taught locations")} <span className="mono-num">({lessons.length})</span>
      </summary>
      <p className="section-caption">
        {t("Field locations previously marked or corrected by officers. New files of the same type reuse these hints, and values are still held for review whenever the page layout differs.")}
      </p>
      {error && (
        <div className="state-box state-error" role="alert">
          {error}
        </div>
      )}
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("Document type")}</th>
              <th>{t("Field")}</th>
              <th>{t("Source")}</th>
              <th className="num-right">{t("Times used")}</th>
              {canForget && <th className="num-right">{t("Action")}</th>}
            </tr>
          </thead>
          <tbody>
            {lessons.map((lesson) => (
              <tr key={lesson.id}>
                <td>{kindLabel(lesson.doc_kind, certificateTypes)}</td>
                <td>
                  <div style={{ fontWeight: 600 }}>{lesson.label}</div>
                  <div className="section-caption">{t("Page")} {lesson.page_num}</div>
                </td>
                <td>{lesson.source === "digambar" ? t("Drawn box") : t("Typed correction")}</td>
                <td className="num-right mono-num">{lesson.used} {t("values")}</td>
                {canForget && (
                  <td className="num-right">
                    <button type="button" className="btn btn-sm" onClick={() => void handleForget(lesson)}>
                      {t("Forget")}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
