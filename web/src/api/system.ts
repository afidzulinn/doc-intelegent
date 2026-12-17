import { t } from "../i18n";
/** Client for the system settings offered by the native launcher. */

export interface SystemChoice {
  database: string;
  ocr_engine: string;
  ocr_device: "cpu" | "gpu";
}

export interface SystemOptions {
  managed: boolean;
  current: SystemChoice;
  databases: { id: string; label: string; note: string; available: boolean }[];
  /** True when the OCR can read on the graphics card on this machine. */
  gpu_available: boolean;
  ocr_engines: { id: string; label: string; note: string; available: boolean; fast: boolean }[];
}

const RESTART_TIMEOUT_MS = 180_000;
const POLL_INTERVAL_MS = 1_500;

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export async function fetchSystemOptions(): Promise<SystemOptions> {
  const resp = await fetch("/api/v1/system/config");
  if (!resp.ok) throw new Error(t("System settings are unavailable."));
  return await resp.json();
}

export async function applySystemConfig(choice: SystemChoice): Promise<void> {
  const resp = await fetch("/api/v1/system/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(choice),
  });
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : t("Settings were rejected by the server."));
  }
}

/** The server goes away and comes back. Wait for it to stop, then for it to answer again. */
export async function waitForRestart(): Promise<SystemOptions> {
  const deadline = Date.now() + RESTART_TIMEOUT_MS;
  let wentDown = false;
  while (Date.now() < deadline) {
    await sleep(POLL_INTERVAL_MS);
    try {
      const options = await fetchSystemOptions();
      // An answer right after the request can still come from the old server; it stops within a second
      if (wentDown || Date.now() > deadline - RESTART_TIMEOUT_MS + 6_000) return options;
    } catch {
      wentDown = true;
    }
  }
  throw new Error(t("Server did not respond after 3 minutes. Check the terminal where the server is running."));
}
