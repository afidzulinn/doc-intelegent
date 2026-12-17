import { t, useLanguage } from "../i18n";
import { Handle, Position, type NodeProps, type Node } from "@xyflow/react";
import { Bot, Combine, FolderOutput, Table2, Network, Check, FileText, Focus, ListChecks, ScanLine, FileOutput, UserRoundCheck } from "lucide-react";
import { stages, type Stage } from "./model";

export const icons = {input: Bot, extract:Network, layout:Table2, enrich:Combine, text: FileText, ocr: ScanLine, validate: ListChecks,
  adaptive: Focus, ready: FolderOutput, review: UserRoundCheck, export: FileOutput};
export const portLabels: Record<string, string> = {layout:"Layout",approved:"Approved",digital:"Text",scan:"Scan",pass:"Pass",hold:"Review"};
export type StageNode = Node<{
  stage: Stage; ports: string[]; step?: number; muted: boolean; stopped: boolean; vertical: boolean;
}, "stage">;

export function StageCard({data,selected}: NodeProps<StageNode>) {
  useLanguage();
  const {stage,ports,step,muted,stopped,vertical} = data;
  const Icon = icons[stage];
  return <div className="wf-card" data-stage={stage} data-selected={selected} data-muted={muted}
    data-visited={!!step} data-stopped={stopped}>
    {stage !== "input" && <Handle id="in" type="target" position={vertical ? Position.Top : Position.Left} aria-label={t("Input")} />}
    {stage === "ready" && <Handle id="approved" type="target" position={Position.Right} aria-label={t("Reviewer approval")}/>}
    <header><span className="wf-glyph"><Icon size={17} strokeWidth={2.1}/></span>
      <strong>{t(stages[stage][0])}</strong>
      {["input","extract","validate","enrich","ready"].includes(stage) && <span className="wf-number">
        {["input","extract","validate","enrich","ready"].indexOf(stage)+1}</span>}</header>
    <div className="wf-sub">{t(stages[stage][1])}</div>
    {ports.map((p,i) => <Handle key={p} id={p} type="source"
      position={p==="approved"?Position.Left:Position.Bottom} aria-label={t(portLabels[p] || "Output")}
      style={p==="approved"?{}:{left:(ports.length===1 ? 50 : stage==="enrich" ? (i===0?50:85):20+i*30)+"%"}}/>)}
    {!!step && <span className="wf-step">{stopped ? t("Held") : <Check size={13} strokeWidth={3}/>} </span>}
  </div>;
}
