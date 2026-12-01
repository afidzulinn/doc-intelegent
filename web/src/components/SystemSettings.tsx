import { FormEvent, useEffect, useState } from "react";
import { SystemOptions, applySystemConfig, fetchSystemOptions, waitForRestart } from "../api/system";

type Phase = "idle" | "restarting" | "done" | "error";
type Device = "cpu" | "gpu";

const DATABASE_SUMMARY: Record<string, string> = { builtin: "penyimpanan bawaan", docker: "PostgreSQL di Docker" };
const DEVICE_SUMMARY: Record<Device, string> = { cpu: "di prosesor", gpu: "di kartu grafis" };

function summary(options: SystemOptions): string {
  const db = DATABASE_SUMMARY[options.current.database] ?? options.current.database;
  const ocr = options.ocr_engines.find((e) => e.id === options.current.ocr_engine)?.label ?? options.current.ocr_engine;
  return `${db}, pembaca ${ocr} ${DEVICE_SUMMARY[options.current.ocr_device] ?? ""}`.trim();
}

/** Where the data lives, which OCR engine reads the pages, and on which device, chosen before signing in. */
export function SystemSettings() {
  const [options, setOptions] = useState<SystemOptions | null>(null);
  const [database, setDatabase] = useState("builtin");
  const [ocrEngine, setOcrEngine] = useState("");
  const [device, setDevice] = useState<Device>("cpu");
  const [phase, setPhase] = useState<Phase>("idle");
  const [message, setMessage] = useState<string | null>(null);

  function adopt(next: SystemOptions) {
    setOptions(next);
    if (!next.managed) return;
    setDatabase(next.current.database);
    setOcrEngine(next.current.ocr_engine);
    setDevice(next.current.ocr_device);
  }

  useEffect(() => {
    let active = true;
    fetchSystemOptions()
      .then((next) => {
        if (active) adopt(next);
      })
      .catch(() => {
        /* the panel stays hidden when the server does not offer these settings */
      });
    return () => {
      active = false;
    };
  }, []);

  if (!options || !options.managed) return null;

  const unchanged = database === options.current.database && ocrEngine === options.current.ocr_engine && device === options.current.ocr_device;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setPhase("restarting");
    setMessage("Memulai ulang dengan pilihan baru. Biasanya 10 sampai 30 detik...");
    try {
      await applySystemConfig({ database, ocr_engine: ocrEngine, ocr_device: device });
      adopt(await waitForRestart());
      setPhase("done");
      setMessage("Pilihan baru sudah aktif. Silakan masuk.");
    } catch (err) {
      setPhase("error");
      setMessage(err instanceof Error ? err.message : "Pengaturan gagal diterapkan.");
    }
  }

  return (
    <details className="system-settings">
      <summary>
        Pengaturan sistem <span className="system-settings-current">{summary(options)}</span>
      </summary>

      <form onSubmit={(e) => void handleSubmit(e)} className="system-settings-form">
        <fieldset disabled={phase === "restarting"}>
          <legend>Tempat menyimpan data</legend>
          {options.databases.map((db) => (
            <label key={db.id} className="choice" data-disabled={!db.available}>
              <input
                type="radio"
                name="system-database"
                value={db.id}
                checked={database === db.id}
                disabled={!db.available}
                onChange={() => setDatabase(db.id)}
              />
              <span>
                <strong>{db.label}</strong>
                <span className="choice-note">{db.note}</span>
              </span>
            </label>
          ))}
        </fieldset>

        <fieldset disabled={phase === "restarting"}>
          <legend>Pembaca tulisan pada gambar (OCR)</legend>
          {options.ocr_engines.map((engine) => (
            <label key={engine.id} className="choice" data-disabled={!engine.available}>
              <input
                type="radio"
                name="system-ocr"
                value={engine.id}
                checked={ocrEngine === engine.id}
                disabled={!engine.available}
                onChange={() => setOcrEngine(engine.id)}
              />
              <span>
                <strong>{engine.label}</strong>
                <span className="choice-note">{engine.available ? engine.note : "Berkas modelnya belum ada di komputer ini."}</span>
              </span>
            </label>
          ))}
        </fieldset>

        <fieldset disabled={phase === "restarting"}>
          <legend>Tempat membaca</legend>
          <label className="choice" data-disabled={!options.gpu_available}>
            <input
              type="radio"
              name="system-device"
              value="gpu"
              checked={device === "gpu"}
              disabled={!options.gpu_available}
              onChange={() => setDevice("gpu")}
            />
            <span>
              <strong>Kartu grafis (GPU)</strong>
              <span className="choice-note">
                {options.gpu_available
                  ? "Sekitar 3 sampai 10 kali lebih cepat daripada prosesor pada laptop uji, hasil baca sama."
                  : "Paket onnxruntime-gpu belum terpasang di komputer ini."}
              </span>
            </span>
          </label>
          <label className="choice">
            <input type="radio" name="system-device" value="cpu" checked={device === "cpu"} onChange={() => setDevice("cpu")} />
            <span>
              <strong>Prosesor (CPU)</strong>
              <span className="choice-note">Tidak butuh kartu grafis. Lebih lambat untuk halaman hasil pindai.</span>
            </span>
          </label>
        </fieldset>

        <button type="submit" className="btn btn-primary" disabled={unchanged || phase === "restarting"}>
          {phase === "restarting" ? "Memulai ulang..." : "Terapkan dan mulai ulang"}
        </button>
        {message && (
          <p className={phase === "error" ? "state-box state-error" : "state-box"} role="status">
            {message}
          </p>
        )}
        <p className="section-caption">
          Dokumen yang diunggah tersimpan di tempat yang dipilih saat itu. Berganti tempat penyimpanan tidak memindahkan
          dokumen.
        </p>
      </form>
    </details>
  );
}
