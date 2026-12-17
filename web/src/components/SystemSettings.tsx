import { t, translatedLabel } from "../i18n";
import { FormEvent, useEffect, useState } from "react";
import { SystemOptions, applySystemConfig, fetchSystemOptions, waitForRestart } from "../api/system";

type Phase = "idle" | "restarting" | "done" | "error";
type Device = "cpu" | "gpu";

const DATABASE_LABELS: Record<string, { label: string; noteUp: string; noteDown: string }> = {
  builtin: {
    label: "Built-in storage",
    noteUp: "Stored inside the project folder. No extra setup required.",
    noteDown: "Stored inside the project folder.",
  },
  docker: {
    label: "PostgreSQL in Docker",
    noteUp: "PostgreSQL container on port 5432.",
    noteDown: "Container is not running. Start with: docker compose up -d postgres",
  },
};

const ENGINE_NOTES: Record<string, string> = {
  ppocrv5_mobile: "Fast Latin OCR reader. Default production engine.",
  ppocrv6_small: "Newer generation, single model for 50 languages. Medium footprint.",
  ppocrv6_medium: "Newer generation, highest detail and heavier compute footprint.",
  ocria_nano: "LlamaIndex 8.1M parameters, ONNX on CPU. Check licensing before commercial use.",
};

const DEVICE_SUMMARY: Record<Device, string> = { cpu: "on CPU", gpu: "on GPU" };

function summary(options: SystemOptions): string {
  const db = translatedLabel(DATABASE_LABELS[options.current.database]?.label) ?? options.current.database;
  const ocr = options.ocr_engines.find((e) => e.id === options.current.ocr_engine)?.label ?? options.current.ocr_engine;
  return `${db}, ${ocr} ${translatedLabel(DEVICE_SUMMARY[options.current.ocr_device]) ?? ""}`.trim();
}

/** Where the data lives, which OCR engine reads the pages, and on which device in the native launcher. */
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
    setMessage(t("Restarting server with the new settings. Usually takes 10 to 30 seconds..."));
    try {
      await applySystemConfig({ database, ocr_engine: ocrEngine, ocr_device: device });
      adopt(await waitForRestart());
      setPhase("done");
      window.location.reload();
      setMessage(t("Settings applied. Reloading workspace."));
    } catch (err) {
      setPhase("error");
      setMessage(err instanceof Error ? err.message : t("Failed to apply settings."));
    }
  }

  return (
    <details className="system-settings">
      <summary>
        {t("System settings")} <span className="system-settings-current">{summary(options)}</span>
      </summary>

      <form onSubmit={(e) => void handleSubmit(e)} className="system-settings-form">
        <fieldset disabled={phase === "restarting"}>
          <legend>{t("Database storage")}</legend>
          {options.databases.map((db) => {
            const mapped = DATABASE_LABELS[db.id];
            const label = mapped ? t(mapped.label) : db.label;
            const note = mapped ? t(db.available ? mapped.noteUp : mapped.noteDown) : db.note;
            return (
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
                  <strong>{label}</strong>
                  <span className="choice-note">{note}</span>
                </span>
              </label>
            );
          })}
        </fieldset>

        <fieldset disabled={phase === "restarting"}>
          <legend>{t("OCR engine")}</legend>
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
                <span className="choice-note">
                  {engine.available ? (translatedLabel(ENGINE_NOTES[engine.id]) ?? engine.note) : t("Model weights are not installed on this machine.")}
                </span>
              </span>
            </label>
          ))}
        </fieldset>

        <fieldset disabled={phase === "restarting"}>
          <legend>{t("OCR compute device")}</legend>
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
              <strong>{t("Graphics card (GPU)")}</strong>
              <span className="choice-note">
                {options.gpu_available
                  ? t("Speed depends on the selected model and hardware.")
                  : t("Package onnxruntime-gpu is not installed on this machine.")}
              </span>
            </span>
          </label>
          <label className="choice">
            <input type="radio" name="system-device" value="cpu" checked={device === "cpu"} onChange={() => setDevice("cpu")} />
            <span>
              <strong>{t("Processor (CPU)")}</strong>
              <span className="choice-note">{t("Works without a GPU. Slower on scanned pages.")}</span>
            </span>
          </label>
        </fieldset>

        <button type="submit" className="btn btn-primary" disabled={unchanged || phase === "restarting"}>
          {phase === "restarting" ? t("Restarting...") : t("Apply and restart")}
        </button>
        {message && (
          <p className={phase === "error" ? "state-box state-error" : "state-box"} role="status">
            {message}
          </p>
        )}
        <p className="section-caption">
          {t("Uploaded documents stay in whichever database was active when uploaded. Switching storage does not move existing documents.")}
        </p>
      </form>
    </details>
  );
}
