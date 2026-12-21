import { useEffect, useState } from "react";
import { EvaluationMetric, EvaluationRun, EvaluationTarget, fetchLatestEvaluation } from "../api/client";
import { locale, t, useLanguage } from "../i18n";
import { formatPercent, formatSeconds } from "../labels";

const CONFIG_TITLES: Record<string, string> = {
  A: "OCR or text layer, no preprocessing", B: "OCR with preprocessing", C: "OCR + layout detection",
  D: "OCR + table and member readers", E: "Full deterministic pipeline", F: "With adaptive recovery",
  G: "With the local vision model", H: "Human-verified output",
};

// Rows of the accuracy card: metric name in metrics.json, label, and the target name it is judged by
const ACCURACY: Array<[string, string, string]> = [
  ["field_exact_match_nik", "NIK exact", "nik_exact_match"],
  ["field_exact_match_nomor_kk", "Family card number exact", "nomor_kk_exact_match"],
  ["field_exact_match", "All fields exact", "field_exact_match"],
  ["member_count_accuracy", "Member count exact", "member_count_accuracy"],
  ["row_detection_f1", "Row detection F1", "row_detection_f1"],
  ["linking_f1", "Row pairing F1", "linking_f1"],
  ["member_exact_match", "Every member value exact", "member_exact_match"],
  ["document_exact_match", "Whole document exact", "document_exact_match"],
];

const TARGET_LABELS: Record<string, string> = {
  ...Object.fromEntries(ACCURACY.map(([, label, target]) => [target, label])),
  critical_false_acceptance_rate: "Critical errors accepted", human_review_rate: "Sent to human review",
};

const STATUS: Record<EvaluationTarget["status"], [string, string]> = {
  PASS: ["Met", "pill"], FAIL: ["Not met", "pill pill-bad"],
  INSUFFICIENT_DATA: ["Not enough data", "pill pill-warn"], NOT_EVALUATED: ["Not measured", "pill pill-quiet"],
};

function find(run: EvaluationRun, config: string, name: string): EvaluationMetric | undefined {
  for (const [group, metrics] of Object.entries(run.groups ?? {})) {
    if (!group.startsWith(`${config}: `)) continue;
    const hit = metrics.find(m => m.name === name || m.name === `${name}[${config}]`);
    if (hit) return hit;
  }
  return undefined;
}

const measured = (m?: EvaluationMetric): m is EvaluationMetric & { score: number } =>
  m !== undefined && m.score !== null && m.sample_size > 0;

function interval(lo: number | null, hi: number | null): string {
  return lo === null || hi === null ? "" : t("95% interval {0} to {1}", formatPercent(lo), formatPercent(hi));
}

function Bar({ label, metric, target }: { label: string; metric?: EvaluationMetric; target?: EvaluationTarget }) {
  if (!measured(metric)) {
    return <div className="bench-row" data-empty="true">
      <span>{t(label)}</span><span className="bench-value">{t("Not measured")}</span>
    </div>;
  }
  const at = (v: number) => `${Math.max(0, Math.min(1, v)) * 100}%`;
  const count = metric.denominator ? `${metric.numerator}/${metric.denominator}` : "";
  return (
    <div className="bench-row">
      <span>{t(label)}</span>
      <span className="bench-value">{formatPercent(metric.score)}</span>
      <div className="track" aria-hidden="true">
        {metric.ci_low !== null && metric.ci_high !== null &&
          <span className="track-ci" style={{ left: at(metric.ci_low), width: `calc(${at(metric.ci_high)} - ${at(metric.ci_low)})` }} />}
        <i style={{ width: at(metric.score) }} />
        {target && <span className="track-target" style={{ left: at(target.target) }} />}
      </div>
      <small className="bench-note">
        {[count, interval(metric.ci_low, metric.ci_high), target ? t("target {0}", `${target.operator} ${formatPercent(target.target)}`) : ""]
          .filter(Boolean).join(" · ")}
      </small>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return <p className="bench-stat"><span>{t(label)}</span><b>{value}</b></p>;
}

/** Benchmark page: the newest run of scripts/evaluate_document_intelligence.py, never simulated numbers. */
export function BenchmarkPage({ token }: { token: string }) {
  useLanguage();
  const [run, setRun] = useState<EvaluationRun | null>(null);
  const [failed, setFailed] = useState(false);
  const [config, setConfig] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchLatestEvaluation(token)
      .then(data => {
        if (controller.signal.aborted) return;
        setRun(data);
        setConfig(data.config?.primary_configuration ?? data.config?.configurations?.[0] ?? "");
      })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [token]);

  if (failed) return <p className="state-box state-error" role="alert">{t("Evaluation results could not be loaded.")}</p>;
  if (!run) return <p className="state-box" role="status">{t("Loading evaluation results...")}</p>;
  if (!run.run) {
    return <>
      <h1 className="page-title">{t("OCR benchmark")}</h1>
      <div className="state-box bench-empty" role="status">
        <p>{t("No evaluation results yet.")}</p>
        <p>{t("Run the evaluation on labelled documents, then open this page again:")}</p>
        <code>python scripts/evaluate_document_intelligence.py run</code>
      </div>
    </>;
  }

  const cfg = run.config ?? {};
  const notEvaluated = cfg.not_evaluated ?? {};
  const configs = (cfg.configurations ?? []).filter(c => !(c in notEvaluated));
  const primary = cfg.primary_configuration ?? "";
  const targets = new Map((run.targets ?? []).map(x => [x.metric, x]));
  const synthetic = (run.dataset?.data_kind ?? "").startsWith("synthetic");
  const docs = find(run, config, "char_error_rate_raw")?.sample_size ?? 0;
  const latency = find(run, config, "latency_p95_s");
  const perMinute = find(run, config, "documents_per_minute");
  const review = find(run, config, "human_review_rate");
  const cer = find(run, config, "char_error_rate_raw");
  const wer = find(run, config, "word_error_rate_raw");
  const ram = find(run, config, "peak_ram_mb");
  const cpu = cfg.hardware?.cpu_model ?? "-";
  const hardware = cfg.hardware?.gpus?.length ? cpu : `${cpu}, ${t("CPU only")}`;
  const none = t("Not measured");

  return (
    <div className="bench">
      <div className="page-intro">
        <div>
          <h1 className="page-title">{t("OCR benchmark")}</h1>
          <p className="page-lead">
            {t("{0} documents · split {1} · dataset {2}", docs, cfg.split ?? "-", run.dataset?.dataset_version ?? "-")}
          </p>
        </div>
        <label className="bench-select">
          <span className="field-label">{t("Configuration")}</span>
          <select className="field-select" value={config} onChange={e => setConfig(e.target.value)}>
            {configs.map(c => <option key={c} value={c}>{c}. {t(CONFIG_TITLES[c] ?? c)}</option>)}
          </select>
        </label>
      </div>

      {synthetic && <p className="state-box state-attention" role="note">
        {t("Measured on synthetic documents with fictional values. These numbers are not real-world accuracy.")}
      </p>}

      <div className="bench-grid">
        <section className="panel" aria-labelledby="bench-accuracy">
          <h2 id="bench-accuracy" className="panel-title">{t("Extraction accuracy")}</h2>
          {ACCURACY.map(([name, label, target]) => (
            <Bar key={name} label={label} metric={find(run, config, name)}
              target={config === primary ? targets.get(target) : undefined} />
          ))}
        </section>

        <section className="panel" aria-labelledby="bench-process">
          <h2 id="bench-process" className="panel-title">{t("Process performance")}</h2>
          <Stat label="Latency P95" value={measured(latency) ? formatSeconds(latency.score * 1000) : none} />
          <Stat label="Documents per minute" value={measured(perMinute) ? perMinute.score.toLocaleString(locale(), {maximumFractionDigits: 1}) : none} />
          <Stat label="Sent to human review"
            value={measured(review) ? `${formatPercent(review.score)} (${review.numerator}/${review.denominator})` : none} />
          <Stat label="CER" value={measured(cer) ? formatPercent(cer.score, 2) : none} />
          <Stat label="WER" value={measured(wer) ? formatPercent(wer.score, 2) : none} />
          <Stat label="Peak memory" value={measured(ram) ? `${Math.round(ram.score)} MB` : none} />
          <hr />
          <p className="bench-foot">{t("A document counts as exact only when every value and every row pairing is correct.")}</p>
          <p className="bench-foot">{t("Hardware: {0}", hardware)}</p>
        </section>
      </div>

      {targets.size > 0 && <section className="panel bench-targets" aria-labelledby="bench-targets">
        <h2 id="bench-targets" className="panel-title">{t("Engineering targets, configuration {0}", primary)}</h2>
        <p className="section-caption">{t("A target counts as met only when the whole 95% interval is on the right side of it.")}</p>
        <div className="table-scroll">
          <table className="data-table">
            <thead><tr>
              <th>{t("Measure")}</th><th>{t("Target")}</th><th className="num-right">{t("Result")}</th>
              <th>{t("95% interval")}</th><th className="num-right">{t("Documents")}</th><th>{t("Status")}</th>
            </tr></thead>
            <tbody>
              {[...targets.values()].map(x => {
                const [label, cls] = STATUS[x.status];
                return <tr key={x.metric}>
                  <td>{t(TARGET_LABELS[x.metric] ?? x.metric)}</td>
                  <td>{x.operator} {formatPercent(x.target)}</td>
                  <td className="num-right">{formatPercent(x.score)}</td>
                  <td>{x.ci_low === null || x.ci_high === null ? "-" : `${formatPercent(x.ci_low)} - ${formatPercent(x.ci_high)}`}</td>
                  <td className="num-right">{x.sample_size}</td>
                  <td><span className={cls}>{t(label)}</span></td>
                </tr>;
              })}
            </tbody>
          </table>
        </div>
      </section>}

      {Object.keys(notEvaluated).length > 0 && <details className="panel bench-skipped">
        <summary>{t("Configurations not measured")} <span className="section-caption">{Object.keys(notEvaluated).join(", ")}</span></summary>
        <ul>{Object.entries(notEvaluated).map(([c, why]) => <li key={c}><b>{c}. {t(CONFIG_TITLES[c] ?? c)}</b>: {why}</li>)}</ul>
      </details>}

      <p className="bench-foot">{t("Run {0} · code {1}", run.run, cfg.code_version ?? "-")}</p>
    </div>
  );
}
