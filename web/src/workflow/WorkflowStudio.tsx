import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background, BackgroundVariant, MarkerType, MiniMap, ReactFlow, useNodesState,
  type ReactFlowInstance, type Edge, applyNodeChanges,
} from "@xyflow/react";
import {
  ArrowDownToLine, Check, CirclePlus, Focus, Hand, LayoutGrid, ListTree, Maximize,
  Minus, Moon, MousePointer2, Play, Plus, Redo2, Sun, Undo2, Workflow, X,
} from "lucide-react";
import "@xyflow/react/dist/style.css";
import "../styles/workflow.css";
import { StageCard, type StageNode } from "./StageCard";
import { Inspector, type Panel } from "./Inspector";
import {
  all, arrange, changeExtension, extensions, initialScenario, linkId, links,
  restore, simulate, stages, type Extension, type Layout, type Point, type Scenario, type Stage, type Trace,
} from "./model";

const nodeTypes = {stage:StageCard};
const fit = {padding:0.10, maxZoom:1.18};
function orient(p:Point, vertical:boolean, reverse=false) {
  if (!vertical) return p;
  return reverse ? {x:p.y/0.75,y:p.x/0.93} : {x:p.y*0.93,y:p.x*0.75};
}
interface Props { scope?: string; onDocuments?: () => void }

export function WorkflowStudio({scope="preview",onDocuments}: Props) {
  const key = "docintel.workflow.v1." + scope;
  const [layout,setLayout] = useState<Layout>(() => {
    try { return restore(localStorage.getItem(key)); } catch { return arrange(); }
  });
  const [saved,setSaved] = useState(true);
  const [past,setPast] = useState<Layout[]>([]);
  const [future,setFuture] = useState<Layout[]>([]);
  const [panel,setPanel] = useState<Panel | null>(() => window.innerWidth < 780 ? null : "test");
  const [selected,setSelected] = useState<Stage>("input");
  const [scenario,setScenario] = useState<Scenario>(initialScenario);
  const [trace,setTrace] = useState<Trace | null>(null);
  const [mode,setMode] = useState<"move"|"pan">("move");
  const [full,setFull] = useState(false);
  const [feedback,setFeedback] = useState("");
  const [dark,setDark] = useState(false);
  const [zoom,setZoom] = useState(1);
  const [vertical,setVertical] = useState(window.innerWidth <= 780);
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
    notify(adding ? "Tahap ditambahkan dan dihubungkan" : "Jalur disambungkan kembali");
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
      setVertical(window.innerWidth <= 780);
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
      if (e.key === "Escape") { if (full) setFull(false); else setPanel(null); }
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
      next.push({id:stage,type:"stage",position:orient(position,vertical),selected:panel === "details" && stage === selected,
        ariaLabel:stages[stage][0],deletable:false,
        data:{stage,vertical,ports:geometry.filter(c=>c.from===stage).map(c=>c.port),step,
          muted:!!trace?.steps.length && !step,stopped:!!step && step===trace?.steps.length && trace.status!=="ready"}});
    }
    setNodes(next);
  },[layout,selected,geometry,trace,panel,setNodes,vertical]);
  const edges:Edge[] = geometry.filter(c => !layout.disconnected.includes(linkId(c))).map(c => {
    const visited = trace?.steps.some(s=>s.id===c.from) && trace.steps.some(s=>s.id===c.to);
    const color = visited ? "var(--brand)" : "var(--line-strong)";
    return {id:linkId(c),source:c.from,target:c.to,sourceHandle:c.port, type:"default",
      style:{stroke:color,strokeWidth:visited ? 2.8 : 1.6, opacity:trace?.steps.length && !visited ? .32 : .87},
      markerEnd:{type: MarkerType.ArrowClosed, color, width:14, height:14}};
  });
  const tool = (label:string, icon:React.ReactNode, fn:()=>void, disabled=false,active?:boolean) =>
    <button type="button" title={label} aria-label={label} disabled={disabled} aria-pressed={active} onClick={fn}>{icon}</button>;
  const recenter = () => {commit(arrange(!!layout.positions.adaptive,!!layout.positions.export));resetView();
    notify("Tata letak dan sambungan dipulihkan");};
  return <section className="wf" data-full={full || !onDocuments} data-theme={!onDocuments ? dark ? "dark" : "light" : undefined}
    aria-label="Studio alur dokumen">
    <div className="wf-bar">
      <div className="wf-name"><span><Workflow size={21}/></span>
        <div><h1>{onDocuments ? "Studio alur" : "DocIntel · Studio alur"}</h1>
        <small>{saved && <Check size={13}/>} {saved ? "Draf lokal tersimpan" : "Draf sementara"}</small></div>
      </div>
      <div className="wf-actions">
        {onDocuments ? <button className="wf-docs" onClick={onDocuments} aria-label="Jejak dokumen">
          <ListTree size={17}/><span>Jejak dokumen</span></button> :
          tool(dark ? "Mode terang" : "Mode gelap",dark ? <Sun/> : <Moon/>,() => setDark(!dark))}
        {tool("Unduh rancangan JSON",<ArrowDownToLine/>,exportDraft)}
        {onDocuments && tool(full ? "Keluar layar penuh" : "Layar penuh",full ? <X/> : <Maximize/>,()=>setFull(!full))}
        <button className="wf-run" onClick={run}><Play size={16} fill="currentColor"/>Uji alur</button>
      </div>
    </div>
    <div className="wf-workspace">
      <div className="wf-board" ref={board} onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect="copy";}}
        onDrop={e=>{
          e.preventDefault();
          const id=e.dataTransfer.getData("application/x-docintel") as Extension;
          if (!extensions.includes(id) || layout.positions[id] || !flow.current) return;
          const point=flow.current.screenToFlowPosition({x:e.clientX,y:e.clientY});
          const p=orient({x:point.x-96,y:point.y-50},vertical,true);
          const collision=Object.values(layout.positions).some(o=>Math.abs(o!.x-p.x)<208 && Math.abs(o!.y-p.y)<150);
          toggle(id,collision ? undefined : p);
        }}>
        <ReactFlow<StageNode,Edge> key={String(vertical)} nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={fit}
          onInit={instance=>{flow.current=instance;}} minZoom={0.20} maxZoom={2} deleteKeyCode={null}
          onMoveEnd={(_,v)=>setZoom(v.zoom)} nodesDraggable={mode==="move"} nodesConnectable={mode==="move"}
          onNodeClick={(_,node)=>focus(node.data.stage)}
          onNodeDragStop={(_,node)=>commit({...layout,positions:{...layout.positions,[node.id]:orient(node.position,vertical,true)}})}
          onNodesChange={changes=>{
            setNodes(prev=>applyNodeChanges(changes,prev));
            const moved=changes.find(c=>c.type==="position" && c.dragging===undefined);
            if (moved?.type==="position" && moved.position)
              commit({...layout,positions:{...layout.positions,[moved.id]:orient(moved.position,vertical,true)}});
          }}
          onConnect={c=>{
            const match=geometry.find(e=>e.from===c.source && e.to===c.target && e.port===c.sourceHandle);
            if (!match) {notify("Sambungan ini melewati aturan alur.");return;}
            commit({...layout,disconnected:layout.disconnected.filter(k=>k!==linkId(match))});
            notify("Sambungan tersedia");
          }}
          onEdgeDoubleClick={(_,edge)=>{commit({...layout,disconnected:[...layout.disconnected,edge.id]});setPanel("test");}}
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
          {tool("Tambah tahap",<CirclePlus/>,()=>setPanel("add"),false,panel==="add")}
          {tool("Pilih dan pindahkan",<MousePointer2/>,()=>setMode("move"),false,mode==="move")}
          {tool("Geser kanvas",<Hand/>,()=>setMode("pan"),false,mode==="pan")}
          {tool("Rapikan dan hubungkan",<LayoutGrid/>,recenter)}
        </div>
        <div className="wf-history">
          {tool("Urungkan",<Undo2/>,undo,!past.length)}
          {tool("Ulangi",<Redo2/>,redo,!future.length)}
          <i/>
          {tool("Perkecil",<Minus/>,()=>void flow.current?.zoomOut())}
          <span>{Math.round(zoom*100)}%</span>
          {tool("Perbesar",<Plus/>,()=>void flow.current?.zoomIn())}
          {tool("Muat seluruh alur",<Focus/>,resetView)}
        </div>
        <button className="wf-context" onClick={()=>setPanel("test")} aria-label="Buka skenario">
          <span>Simulasi</span> {scenario.input==="mixed" ? "PDF campuran" : scenario.input==="scan" ? "Pindai" : "PDF digital"}
        </button>
        {feedback && <div className="wf-toast" role="status">{feedback}</div>}
      </div>
      {panel && <Inspector panel={panel} open={setPanel} scenario={scenario} setScenario={s=>{setScenario(s); setTrace(null);}}
        selected={selected} focus={focus} layout={layout} update={commit} vertical={vertical} trace={trace} toggle={toggle} run={run}/>}
    </div>
  </section>;
}
