import { Handle, Position, type NodeProps, type Node } from "@xyflow/react";
import { Check, FileCheck2, FileInput, FileText, Focus, ListChecks, ScanLine, FileOutput, UserRoundCheck } from "lucide-react";
import { stages, type Stage } from "./model";

export const icons = {input: FileInput, text: FileText, ocr: ScanLine, validate: ListChecks,
  adaptive: Focus, ready: FileCheck2, review: UserRoundCheck, export: FileOutput};
export const portLabels: Record<string, string> = {digital:"Teks",scan:"Pindai",pass:"Lolos",hold:"Tinjau"};
export type StageNode = Node<{
  stage: Stage; ports: string[]; step?: number; muted: boolean; stopped: boolean; vertical: boolean;
}, "stage">;

export function StageCard({data,selected}: NodeProps<StageNode>) {
  const {stage,ports,step,muted,stopped,vertical} = data;
  const Icon = icons[stage];
  return <div className="wf-card" data-stage={stage} data-selected={selected} data-muted={muted}
    data-visited={!!step} data-stopped={stopped}>
    {stage !== "input" && <Handle type="target" position={vertical ? Position.Top : Position.Left} aria-label="Masukan" />}
    <header><span className="wf-glyph"><Icon size={17} strokeWidth={2.1}/></span>
      <strong>{stages[stage][0]}</strong></header>
    <div className="wf-sub">{stages[stage][1]}</div>
    {ports.length > 1 && <div className="wf-fork">{ports.map(p => <span key={p}>{portLabels[p]}</span>)}</div>}
    {ports.map((p,i) => <Handle key={p} id={p} type="source" position={vertical ? Position.Bottom : Position.Right}
      aria-label={portLabels[p] || "Keluaran"} style={vertical
        ? {left:ports.length === 1 ? "50%" : (25 + 50*i)+"%"}
        : {top:ports.length === 1 ? "50%" : 91 + 22*i}}/>)}
    {!!step && <span className="wf-step">{!stopped && <Check size={12} strokeWidth={3}/>} {step}</span>}
  </div>;
}
