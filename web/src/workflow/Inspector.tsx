import { t } from "../i18n";
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ArrowUpRight, CircleAlert, ChevronRight, X } from "lucide-react";
import { extensions, linkId, links, stages, type Extension, type Layout, type Scenario, type Stage, type Trace } from "./model";
import { icons } from "./StageCard";

export type Panel = "test" | "details" | "trace" | "add";
export const tabs: Record<Panel,string> = {test:"Scenario", details:"Step",trace:"Result",add:"Add step"};
export const resultLabel = {ready:"Ready to use",held:"Awaiting review",blocked:"Processing stopped",processing:"Processing"};

interface Props {
  showRun:boolean;
  panel: Panel; open: (panel: Panel | null) => void; layout: Layout; selected: Stage;
  focus: (id: Stage) => void; update: (layout: Layout) => void;
  scenario: Scenario; setScenario: (next: Scenario) => void; trace: Trace | null;
  toggle: (id: Extension) => void; run: () => void;
}
export function Inspector({panel,open,showRun,layout,selected,focus,update,scenario,setScenario,trace,toggle,run}: Props) {
  const change = (patch: Partial<Scenario>) => setScenario({...scenario, ...patch});
  const Icon = icons[selected];
  const connections = links(layout);
  const missing = connections.filter(c => layout.disconnected.includes(linkId(c)));
  const move = (dx: number,dy: number) => {
    const p = layout.positions[selected]!;
    update({...layout, positions:{...layout.positions,[selected]:{x:p.x+dx, y:p.y+dy}}});
  };
  return <aside className="wf-side" aria-label={t("Workflow panel")}>
    <div className="wf-sidehead"><strong>{panel === "add" ? t(tabs.add) : t("Test run")}</strong>
      <button aria-label={t("Close panel")} onClick={() => open(null)}><X size={18}/></button></div>
    {panel !== "add" && <div className="wf-tabs">
      {(["test","details","trace"] as const).map(k => <button key={k} aria-pressed={k===panel}
        onClick={() => open(k)}>{t(tabs[k])}</button>)}
    </div>}
    <div className="wf-scroll">
      {panel === "add" && <>
        <p>{t("Drag a step to the canvas or click to place it automatically.")}</p>
        {extensions.map(id => {
          const AddIcon = icons[id], installed = !!layout.positions[id];
          return <button key={id} className="wf-add" draggable={!installed} onDragStart={e => {
            e.dataTransfer.setData("application/x-docintel",id); e.dataTransfer.effectAllowed="copy";
          }} onClick={() => installed ? focus(id) : toggle(id)}>
            <AddIcon size={19}/><span><strong>{t(stages[id][0])}</strong>
              <small>{installed ? t("Already on canvas") : id === "adaptive" ? t("After initial validation") : t("After system action")}</small></span>
            <ChevronRight size={17}/>
          </button>;
        })}
        <p className="wf-hint">{t("Required steps stay on the canvas. Connections cannot bypass data checks.")}</p>
      </>}
      {panel === "test" && <>
        <div className="wf-eyebrow">{t("Document source")}</div>
        <div className="wf-switch">
          {(["digital","scan","mixed"] as const).map((key,i) => <button key={key}
            aria-pressed={scenario.input === key} onClick={() => change({input:key})}>{["Digital",t("Scan"),t("Mixed")][i]}</button>)}
        </div>
        <p className="wf-helper">{scenario.input === "mixed" ? t("Text and image pages follow different paths in the same file.") :
          scenario.input === "digital" ? t("The native text is clear enough to skip OCR.") : t("The image requires local text recognition.")}</p>
        {scenario.input !== "digital" && <label className="wf-check"><input type="checkbox" checked={scenario.model}
          onChange={e => change({model:e.target.checked})}/>{t("OCR model available")}</label>}
        <label className="wf-field">{t("Initial validation")}
          <select value={scenario.finding} onChange={e => change({finding:e.target.value as Scenario["finding"]})}>
            <option value="pass">{t("All requirements met")}</option>
            <option value="missing">{t("Required value missing")}</option>
            <option value="identity">{t("NIK needs verification")}</option>
          </select>
        </label>
        {layout.positions.adaptive && <label className="wf-field">{t("Adaptive OCR mode")}
          <select value={scenario.mode} onChange={e => change({mode:e.target.value as Scenario["mode"]})}>
            <option value="shadow">{t("Shadow")}</option><option value="assisted">{t("Assisted")}</option>
            <option value="active">{t("Active")}</option>
          </select>
        </label>}
        {showRun && <button type="button" className="wf-action" onClick={run}>{t("Test run")}</button>}
        <div className="wf-outlook">
          <span>{Object.keys(layout.positions).length} {t("steps")}</span><span>{connections.length - missing.length} {t("connections")}</span>
        </div>
        <p className="wf-hint">{t("Test decisions using the selected conditions. Simulations do not run OCR, train models or change production.")}</p>
      </>}
      {panel === "details" && <>
        <div className="wf-picked"><Icon size={20}/><strong>{t(stages[selected][0])}</strong></div>
        <p>{t(stages[selected][2])}</p>
        <div className="wf-eyebrow">{t("Move step")}</div>
        <div className="wf-move">
          <button aria-label={t("Move left")} onClick={() => move(-32,0)}><ArrowLeft size={17}/></button>
          <button aria-label={t("Move up")} onClick={() => move(0,-32)}><ArrowUp size={17}/></button>
          <button aria-label={t("Move down")} onClick={() => move(0,32)}><ArrowDown size={17}/></button>
          <button aria-label={t("Move right")} onClick={() => move(32,0)}><ArrowRight size={17}/></button>
        </div>
        <div className="wf-eyebrow">{t("Outgoing connections")}</div>
        {!connections.some(c => c.from === selected) && <p>{t("The path ends here.")}</p>}
        {connections.filter(c => c.from === selected).map(c => {
          const id = linkId(c), off = layout.disconnected.includes(id);
          return <label className="wf-check" key={id}><input type="checkbox" checked={!off}
            onChange={() => update({...layout,disconnected:off ? layout.disconnected.filter(x => x!==id) : [...layout.disconnected,id]})}/>
            {t(stages[c.to][0])}</label>;
        })}
        {(selected === "adaptive" || selected === "export") &&
          <button className="wf-remove" onClick={() => toggle(selected)}>{t("Remove this step")}</button>}
      </>}
      {panel === "trace" && (!trace ? <>
        <p>{t("Run a scenario to trace each decision.")}</p><button className="wf-action" onClick={run}>{t("Run now")}</button>
      </> : <>
        <div role="status" className="wf-verdict" data-status={trace.status}>
          <span>{t("Simulation result")}</span><strong>{t(resultLabel[trace.status])}</strong>
        </div>
        {trace.steps.map(({id,note},i) => <button key={id} className="wf-record" onClick={() => focus(id)}>
          <span>{i+1}</span><div><strong>{t(stages[id][0])}</strong><small>{t(note)}</small></div><ArrowUpRight size={15}/>
        </button>)}
        <button className="wf-action" onClick={() => open("test")}>{t("Edit scenario")}</button>
      </>)}
      {!!missing.length && <div className="wf-warning" role="alert">
        <CircleAlert size={16}/> <strong>{t("Disconnected path")}</strong>
        {missing.map(c => <p key={linkId(c)}>{t(stages[c.from][0])} → {t(stages[c.to][0])}</p>)}
        <button onClick={() => update({...layout,disconnected:[]})}>{t("Restore connections")}</button>
      </div>}
    </div>
  </aside>;
}
