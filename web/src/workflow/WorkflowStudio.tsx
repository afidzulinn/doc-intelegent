import { LanguageSwitch } from "../components/LanguageSwitch";
import { t, useLanguage } from "../i18n";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background, BackgroundVariant, MarkerType, MiniMap, ReactFlow, useNodesState,
  type ReactFlowInstance, type Edge, applyNodeChanges,
} from "@xyflow/react";
import {
  ArrowDownToLine, Check, CirclePlus, Focus, Hand, LayoutGrid, ListTree, Maximize,
  Minus, Moon, MousePointer2, Play, Plus, Redo2, Sun, Undo2, Upload, Workflow, X,
} from "lucide-react";
import "@xyflow/react/dist/style.css";
import "../styles/workflow.css";
import { StageCard, type StageNode } from "./StageCard";
import { Operations, type Workspace } from "./Operations";
import { Inspector, type Panel } from "./Inspector";
import {
  all, arrange, changeExtension, extensions, initialScenario, linkId, links,
  restore, simulate, stages, type Extension, type Layout, type Point, type Scenario, type Stage, type Trace,
} from "./model";

const nodeTypes = {stage:StageCard};
const fit = {padding:0.10, maxZoom:1.18};
interface Props { scope?: string; onDocuments?: () => void; workspace?:Workspace }

export function WorkflowStudio({scope="preview",onDocuments,workspace}: Props) {
  const language = useLanguage();
  const preview = !workspace;
  useEffect(() => {
    if (preview) document.title = `DocIntel | ${t("Workflow studio")}`;
  }, [language, preview]);

  const key = "docintel.workflow.v2." + scope;
  const [layout,setLayout] = useState<Layout>(() => {
    try {
      const saved = localStorage.getItem(key);
      return workspace && !saved ? arrange(true,true) : restore(saved);
    } catch { return arrange(!!workspace,!!workspace); }
  });
  const [saved,setSaved] = useState(true);
  const [past,setPast] = useState<Layout[]>([]);
  const [future,setFuture] = useState<Layout[]>([]);
  const [panel,setPanel] = useState<Panel | "live" | "hidden" | null>(() =>
    window.innerWidth < 780 && !workspace?.documentId ? (workspace ? "hidden" : null) : workspace ? "live" : "test");
  const [selected,setSelected] = useState<Stage>("input");
  const [scenario,setScenario] = useState<Scenario>(initialScenario);
  const [simulated,setTrace] = useState<Trace | null>(null);
  const [actual,setActual] = useState<Trace | null>(null);
  const live = panel==="live" || panel==="hidden";
  const trace = live ? actual : simulated;
  const [mode,setMode] = useState<"move"|"pan">("move");
  const [full,setFull] = useState(false);
  const [feedback,setFeedback] = useState("");
  const [dark,setDark] = useState(false);
  const [zoom,setZoom] = useState(1);
  const vertical = true;
  const [nodes,setNodes] = useNodesState<StageNode>([]);
  const flow = useRef<ReactFlowInstance<StageNode,Edge> | null>(null);
  const board = useRef<HTMLDivElement>(null);
  const messageTimer = useRef<number>(undefined);
  const geometry = useMemo(() => links(layout),[layout]);
  const resetView = useCallback(() => { void flow.current?.fitView(fit); },[]);
  const notify = (text:string) => {
    setFeedback(text);
    window.clearTimeout(messageTimer.current);
    messageTimer.current = window.setTimeout(() => setFeedback(""),3500);
  };
  const commit = (next: Layout) => {
    if (JSON.stringify(layout) === JSON.stringify(next)) return;
    setPast(p => [...p.slice(-39),layout]);
    setFuture([]);
    setLayout(next);
    setTrace(null);
  };
  const undo = () => {
    if (!past.length) return;
    setPast(past.slice(0,-1)); setFuture([layout,...future]); setLayout(past[past.length-1]); setTrace(null);
  };
  const redo = () => {
    if (!future.length) return;
    setFuture(future.slice(1)); setPast([...past,layout]); setLayout(future[0]); setTrace(null);
  };
  const focus = (id:Stage) => {setSelected(id);setPanel("details");};
  const toggle = (id:Extension,point?:Point) => {
    const adding = !layout.positions[id];
    commit(changeExtension(layout,id,point));
    if (adding) focus(id);
    else {setPanel("add");setSelected("input");}
    notify(adding ? "Step added and connected" : "Path reconnected");
  };
  const run = () => {
    const output = simulate(layout,scenario);
    setTrace(output);
    setPanel("trace");
    if (output.steps.length) setSelected(output.steps[output.steps.length-1].id);
    resetView();
  };
  const exportDraft = () => {
    const blob = new Blob([JSON.stringify({format:"docintel-draft-1", ...layout, links:geometry.filter(c =>
      !layout.disconnected.includes(linkId(c)))},null,2)],{type:"application/json"});
    const url = URL.createObjectURL(blob), a=document.createElement("a");
    a.href=url; a.download="docintel-alur.json"; a.click(); window.setTimeout(() => URL.revokeObjectURL(url),1000);
  };
  useEffect(() => {
    try {localStorage.setItem(key,JSON.stringify(layout));setSaved(true);} catch {setSaved(false);}
    if (!layout.positions[selected]) setSelected("input");
  },[layout,key,selected]);
  useEffect(() => {
    const observer = new ResizeObserver(() => {
      resetView();
    });
    if (board.current) observer.observe(board.current);
    return () => {observer.disconnect();window.clearTimeout(messageTimer.current);};
  },[resetView]);
  const nodeCount = Object.keys(layout.positions).length;
  useEffect(() => {
    const timer = window.setTimeout(resetView,60);
    return () => window.clearTimeout(timer);
  },[nodeCount,resetView,vertical]);
  useEffect(() => {
    const handle = (e:KeyboardEvent) => {
      if (e.key === "Escape") { if (full) setFull(false); else setPanel(live ? "hidden" : null); }
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault(); if (e.shiftKey) redo(); else undo();
      }
    };
    window.addEventListener("keydown",handle);
    return () => window.removeEventListener("keydown",handle);
  });
  useEffect(() => {
    const next:StageNode[] = [];
    for (const stage of all) {
      const position = layout.positions[stage];
      if (!position) continue;
      const step = (trace?.steps.findIndex(s => s.id === stage) ?? -1) + 1;
      next.push({id:stage,type:"stage",position,selected:panel === "details" && stage === selected,
        ariaLabel:t(stages[stage][0]),deletable:false,
        data:{stage,vertical,ports:geometry.filter(c=>c.from===stage).map(c=>c.port),step,
          muted:!!trace?.steps.length && !step,stopped:!!step && step===trace?.steps.length &&
            (trace.status==="blocked" || trace.status==="held")}});
    }
    setNodes(next);
  },[layout,selected,geometry,trace,panel,setNodes,vertical,language]);
  const seen = (id:Stage) => trace?.steps.some(s=>s.id===id);
  const edges:Edge[] = geometry.filter(c => live || !layout.disconnected.includes(linkId(c))).map(c => {
    const visited = seen(c.from) && seen(c.to) && !(c.port==="pass" && seen("review"));
    const color = visited ? "var(--brand)" : "var(--line-strong)";
    return {id:linkId(c),ariaLabel:t("From {0} to {1}", t(stages[c.from][0]), t(stages[c.to][0])),
      source:c.from,target:c.to,sourceHandle:c.port, targetHandle:c.port==="approved"?"approved":"in", type:"default",
      style:{stroke:color,strokeWidth:visited ? 2.8 : 1.6, opacity:trace?.steps.length && !visited ? .32 : .87},
      markerEnd:{type: MarkerType.ArrowClosed, color, width:14, height:14}};
  });
  const tool = (label:string, icon:React.ReactNode, fn:()=>void, disabled=false,active?:boolean) =>
    <button type="button" title={label} aria-label={label} disabled={disabled} aria-pressed={active} onClick={fn}>{icon}</button>;
  const recenter = () => {commit(arrange(!!layout.positions.adaptive,!!layout.positions.export));resetView();
    notify("Layout and connections restored");};
  return <section className="wf" data-full={full || !onDocuments} data-theme={!onDocuments ? dark ? "dark" : "light" : undefined}
    aria-label={t("Document workflow studio")}>
    <div className="wf-bar">
      <div className="wf-name"><span><Workflow size={21}/></span>
        <div><h1>{onDocuments ? "Agentic OCR" : "DocIntel · Agentic OCR"}</h1>
        <small>{saved && <Check size={13}/>} {saved ? t("Draft saved locally") : t("Temporary draft")}</small></div>
      </div>
      <div className="wf-actions">
        {(!workspace || full) && <LanguageSwitch compact />}
        {onDocuments ? <button className="wf-docs" onClick={onDocuments} aria-label={t("Document trace")}>
          <ListTree size={17}/><span>{t("Document trace")}</span></button> :
          tool(dark ? t("Light mode") : t("Dark mode"),dark ? <Sun/> : <Moon/>,() => setDark(!dark))}
        {tool(t("Download workflow JSON"),<ArrowDownToLine/>,exportDraft)}
        {onDocuments && tool(full ? t("Exit full screen") : t("Full screen"),full ? <X/> : <Maximize/>,()=>setFull(!full))}
        {workspace ? <>
          <button className="wf-simulate" onClick={()=>setPanel("test")} aria-label={t("Simulation")}><Play/><span>{t("Simulation")}</span></button>
          <button className="wf-run" onClick={()=>setPanel("live")}><Upload/>{t("Process files")}</button>
        </> : <button className="wf-run" onClick={run}><Play size={16} fill="currentColor"/>{t("Test run")}</button>}
      </div>
    </div>
    <div className="wf-workspace">
      <div className="wf-board" ref={board} onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect="copy";}}
        onDrop={e=>{
          e.preventDefault();
          const id=e.dataTransfer.getData("application/x-docintel") as Extension;
          if (!extensions.includes(id) || layout.positions[id] || !flow.current) return;
          const point=flow.current.screenToFlowPosition({x:e.clientX,y:e.clientY});
          const p={x:point.x-96,y:point.y-39};
          const collision=Object.values(layout.positions).some(o=>Math.abs(o!.x-p.x)<208 && Math.abs(o!.y-p.y)<150);
          toggle(id,collision ? undefined : p);
        }}>
        <ReactFlow<StageNode,Edge> key={String(vertical)} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={fit}
          ariaLabelConfig={{
            "node.a11yDescription.default": t("Press Enter for details. Use the arrow keys to move a selected step."),
            "node.a11yDescription.keyboardDisabled": t("Press Enter for details."),
            "node.a11yDescription.ariaLiveMessage": ({x, y}) => t("Position {0}, {1}", x, y),
            "edge.a11yDescription.default": t("Press Enter to select a connection."),
            "minimap.ariaLabel": t("Workflow map"),
            "handle.ariaLabel": t("Connection point"),
          }}
          onInit={instance=>{flow.current=instance;}} minZoom={0.20} maxZoom={2} deleteKeyCode={null}
          onMoveEnd={(_,v)=>setZoom(v.zoom)} nodesDraggable={mode==="move"} nodesConnectable={!live && mode==="move"}
          onNodeClick={(_,node)=>focus(node.data.stage)}
          onNodeDragStop={(_,node)=>commit({...layout,positions:{...layout.positions,[node.id]:node.position}})}
          onNodesChange={changes=>{
            setNodes(prev=>applyNodeChanges(changes,prev));
            const moved=changes.find(c=>c.type==="position" && c.dragging===undefined);
            if (moved?.type==="position" && moved.position)
              commit({...layout,positions:{...layout.positions,[moved.id]:moved.position}});
          }}
          onConnect={c=>{
            const match=geometry.find(e=>e.from===c.source && e.to===c.target && e.port===c.sourceHandle && c.targetHandle===(e.port==="approved"?"approved":"in"));
            if (!match) {notify("This connection would bypass workflow rules.");return;}
            commit({...layout,disconnected:layout.disconnected.filter(k=>k!==linkId(match))});
            notify("Connection restored");
          }}
          onEdgeDoubleClick={(_,edge)=>{if(live){notify("Open the simulation to edit connections.");return;}commit({...layout,disconnected:[...layout.disconnected,edge.id]});setPanel("test");}}
          onPaneClick={()=>{if (panel==="details" || panel==="add") setPanel(null);}}
          onKeyDown={e=>{
            const id=(e.target as HTMLElement).closest(".react-flow__node")?.getAttribute("data-id") as Stage | null;
            if (id && e.key==="Enter") focus(id);
          }}
          panOnDrag snapToGrid snapGrid={[8,8]} multiSelectionKeyCode={null}
          proOptions={{hideAttribution:false}}>
          <Background gap={18} size={1.1} color="var(--line-strong)" variant={BackgroundVariant.Dots}/>
          <MiniMap pannable zoomable nodeStrokeWidth={2} nodeBorderRadius={4} maskColor="var(--wf-mask)"
            nodeColor={n=> n.id===selected ? "var(--brand)" : "var(--line-strong)"}
            ariaLabel="Peta kecil" style={{width:112,height:67}}/>
        </ReactFlow>
        <div className="wf-tools">
          {tool(t("Add step"),<CirclePlus/>,()=>setPanel("add"),false,panel==="add")}
          {tool(t("Select and move"),<MousePointer2/>,()=>setMode("move"),false,mode==="move")}
          {tool(t("Pan canvas"),<Hand/>,()=>setMode("pan"),false,mode==="pan")}
          {tool(t("Arrange and reconnect"),<LayoutGrid/>,recenter)}
        </div>
        <div className="wf-history">
          {tool(t("Undo"),<Undo2/>,undo,!past.length)}
          {tool(t("Redo"),<Redo2/>,redo,!future.length)}
          <i/>
          {tool(t("Zoom out"),<Minus/>,()=>void flow.current?.zoomOut())}
          <span>{Math.round(zoom*100)}%</span>
          {tool(t("Zoom in"),<Plus/>,()=>void flow.current?.zoomIn())}
          {tool(t("Fit workflow"),<Focus/>,resetView)}
        </div>
        {live ? <div className="wf-context wf-state"><span>{t("Local server")}</span>{trace?t("Document trace"):t("Active workflow")}</div> :
        <button className="wf-context" onClick={()=>setPanel("test")} aria-label={t("Open scenario")}>
          <span>{t("Simulation")}</span> {scenario.input==="mixed" ? t("Mixed PDF") : scenario.input==="scan" ? t("Scan") : t("Digital PDF")}
        </button>}
        {feedback && <div className="wf-toast" role="status">{t(feedback)}</div>}
      </div>
      {live && workspace && <Operations hidden={panel==="hidden"} workspace={workspace} onTrace={setActual} close={()=>setPanel("hidden")}/>}
      {panel && !live && <Inspector panel={panel} open={setPanel} scenario={scenario} setScenario={s=>{setScenario(s); setTrace(null);}}
        selected={selected} focus={focus} layout={layout} update={commit} showRun={!!workspace} trace={trace} toggle={toggle} run={run}/>}
    </div>
  </section>;
}
