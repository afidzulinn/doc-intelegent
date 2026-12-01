import { Fragment } from "react";
import { FlowState, FlowStep } from "../api/flow";
import { plainDuration } from "../labels";

const STATE_LABELS: Record<FlowState, string> = {
  done: "Selesai",
  skipped: "Dilewati",
  attention: "Perlu perhatian",
  waiting: "Berjalan",
  idle: "Belum dijalankan",
};

function FlowNode({ step }: { step: FlowStep }) {
  return (
    <li className="flow-node" data-state={step.state}>
      <span className="flow-node-state">
        <i aria-hidden="true" />
        {STATE_LABELS[step.state]}
      </span>
      <h3 className="flow-node-title">{step.title}</h3>
      <p className="flow-node-detail">{step.detail}</p>
      {step.duration_ms !== null && step.state !== "skipped" && <span className="flow-node-time">{plainDuration(step.duration_ms)}</span>}
    </li>
  );
}

function FlowArrow() {
  return (
    <span className="flow-arrow" aria-hidden="true">
      <svg viewBox="0 0 28 12" width="28" height="12">
        <path d="M0 6h25M20 1.5 25.5 6 20 10.5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  );
}

interface LaneProps {
  title: string;
  note: string;
  /** Step ids per column. Two ids in one column are alternative or parallel branches. */
  columns: string[][];
  steps: FlowStep[];
}

/** One row of the canvas: columns of nodes joined by arrows, read left to right. */
export function FlowLane({ title, note, columns, steps }: LaneProps) {
  const byId = new Map(steps.map((s) => [s.id, s]));
  return (
    <section className="flow-lane" aria-label={title}>
      <header className="flow-lane-head">
        <h2>{title}</h2>
        <p>{note}</p>
      </header>
      <div className="flow-track">
        {columns.map((ids, index) => (
          <Fragment key={ids.join("+")}>
            {index > 0 && <FlowArrow />}
            <ol className="flow-col" data-branches={ids.length}>
              {ids.map((id) => {
                const step = byId.get(id);
                return step ? <FlowNode key={id} step={step} /> : null;
              })}
            </ol>
          </Fragment>
        ))}
      </div>
    </section>
  );
}
