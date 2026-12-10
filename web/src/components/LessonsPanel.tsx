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
  ktp: "KTP",
  kk: "Kartu Keluarga",
  npwp: "NPWP",
  dokumen_umum: "Dokumen umum",
  "sertifikat:umum": "Sertifikat lain",
};

function kindLabel(docKind: string, certificateTypes: Record<string, string>): string {
  if (BASE_KINDS[docKind]) return BASE_KINDS[docKind];
  const key = docKind.startsWith("sertifikat:") ? docKind.slice("sertifikat:".length) : docKind;
  return certificateTypes[key] ?? key;
}

/** What people have taught the reader so far, with a way to make it forget. */
export function LessonsPanel({ token, canForget, refreshKey, certificateTypes }: Props) {
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    fetchLessons(token)
      .then((list) => {
        setLessons(list);
        setError(null);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Daftar gagal dimuat."));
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
      setError(err instanceof Error ? err.message : "Gagal menghapus.");
    }
  }

  if (lessons.length === 0 && !error) return null;

  return (
    <details className="lessons-panel">
      <summary>
        Yang sudah diajarkan <span className="mono-num">({lessons.length})</span>
      </summary>
      <p className="section-caption">
        Letak nilai yang pernah Anda tandai atau betulkan. Berkas baru dari jenis yang sama dibaca dengan petunjuk ini. Nilainya tetap ditahan untuk dicek bila tata letak
        halamannya berbeda.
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
              <th>Jenis dokumen</th>
              <th>Data</th>
              <th>Asal</th>
              <th className="num-right">Sudah dipakai</th>
              {canForget && <th className="num-right">Aksi</th>}
            </tr>
          </thead>
          <tbody>
            {lessons.map((lesson) => (
              <tr key={lesson.id}>
                <td>{kindLabel(lesson.doc_kind, certificateTypes)}</td>
                <td>
                  <div style={{ fontWeight: 600 }}>{lesson.label}</div>
                  <div className="section-caption">Halaman {lesson.page_num}</div>
                </td>
                <td>{lesson.source === "digambar" ? "Kotak yang digambar" : "Dari koreksi ketikan"}</td>
                <td className="num-right mono-num">{lesson.used} nilai</td>
                {canForget && (
                  <td className="num-right">
                    <button type="button" className="btn btn-sm" onClick={() => void handleForget(lesson)}>
                      Lupakan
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
