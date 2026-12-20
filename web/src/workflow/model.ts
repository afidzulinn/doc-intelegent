// A draft contains only topology and layout. No files, OCR text, credentials or API actions.
export const stages = {
  input: ["Orchestrator", "Classification and routing", "Check the source and coordinate processing for every page of one document version."],
  extract: ["Extraction agent", "Choose a path per page", "Prefer usable native text. Use OCR when needed and analyze the layout of both sources."],
  text: ["Native text", "Digital PDF", "Read words and positions directly from the PDF when its text layer is usable."],
  layout: ["Layout", "Tables and labels", "Analyze word positions, rows, table columns and key-value pairs on digital and scanned pages."],
  ocr: ["Local OCR", "Scans and photos", "Clean up the image, then detect, align and read text on the configured CPU or GPU. Completed pages are encrypted."],
  validate: ["Validation agent", "Rules and evidence", "Check completeness, formatting, identity conflicts, score thresholds and document rules."],
  adaptive: ["Adaptive OCR", "Targeted verification", "Check source regions and retry limits for identifiers, dates, amounts and terms."],
  enrich: ["Enrichment agent", "Team and destination", "Look up tenant rules by document type. The recipient team and destination come from internal settings, separate from source values."],
  review: ["Human review", "Verify exceptions", "Check evidence and correct errors. Only the active version with all required values can be approved."],
  ready: ["System action", "Output queue", "Pass a reference to the approved version to the local queue. Held versions cannot be exported."],
  export: ["Download results", "JSON, CSV or XLSX", "Local downloads require permission and a ready version. Simulations do not create files."],
} as const;

export type Stage = keyof typeof stages;
export type Extension = "adaptive" | "export";
export type Point = {x: number; y: number};
export type Connection = {from: Stage; to: Stage; port: string};
export type Layout = {positions: Partial<Record<Stage, Point>>; disconnected: string[]};
export type Scenario = {
  input: "digital" | "scan" | "mixed";
  finding: "pass" | "missing" | "identity";
  model: boolean;
  mode: "shadow" | "assisted" | "active";
};
export const initialScenario: Scenario = {input: "mixed", finding: "missing", model: true, mode: "assisted"};
export const required: Stage[] = ["input", "extract", "text", "layout", "ocr", "validate", "enrich", "review", "ready"];
export const extensions: Extension[] = ["adaptive", "export"];
export const all = [...required, ...extensions];

export function arrange(adaptive = false, output = false): Layout {
  const offset = adaptive ? 110 : 0;
  const positions: Layout["positions"] = {
    input: {x:0,y:0}, extract:{x:0,y:108},
    text:{x:-244,y:226}, layout:{x:0,y:226}, ocr:{x:244,y:226},
    validate:{x:0,y:346}, enrich:{x:0,y:456+offset},
    review:{x:244,y:574+offset}, ready:{x:0,y:574+offset},
  };
  if (adaptive) positions.adaptive = {x:0,y:456};
  if (output) positions.export = {x:0,y:684+offset};
  return {positions, disconnected: []};
}

export function links(layout: Layout): Connection[] {
  const result: Connection[] = [
    {from:"input", to:"extract", port:"out"},
    {from:"extract", to:"text", port:"digital"},
    {from:"extract", to:"layout", port:"layout"},
    {from:"extract", to:"ocr", port:"scan"},
    {from:"text", to:"validate", port:"out"},
    {from:"layout", to:"validate", port:"out"},
    {from:"ocr", to:"validate", port:"out"},
    {from:"enrich", to:"ready", port:"pass"},
    {from:"enrich", to:"review", port:"hold"},
    {from:"review", to:"ready", port:"approved"},
  ];
  if (layout.positions.adaptive) {
    result.push({from:"validate",to:"adaptive",port:"out"},{from:"adaptive",to:"enrich",port:"out"});
  } else result.push({from:"validate",to:"enrich",port:"out"});
  if (layout.positions.export) result.push({from:"ready",to:"export",port:"out"});
  return result;
}
export const linkId = (c: Connection) => c.from + "-" + c.to;

export function changeExtension(layout: Layout, id: Extension, point?: Point): Layout {
  const adding = !layout.positions[id];
  const next = {...layout.positions};
  if (id === "adaptive") {
    for (const stage of ["enrich","ready","review","export"] as const) {
      const pos=next[stage];
      if(pos) next[stage]={x:pos.x, y:pos.y+(adding ? 110 : -110)};
    }
  }
  if (adding) {
    const anchor=next[id==="adaptive"?"validate":"ready"]!;
    next[id]=point ?? {x:anchor.x,y:anchor.y+110};
  } else delete next[id];
  const valid=links({positions:next,disconnected:[]}).map(linkId);
  return {positions:next,disconnected:layout.disconnected.filter(k=>valid.includes(k))};
}

export function restore(raw: string | null): Layout {
  try {
    const parsed = JSON.parse(raw || "null");
    const layout = arrange();
    for (const id of all) {
      const p = parsed.positions[id];
      if (p == null && !required.includes(id)) continue;
      if (!Number.isFinite(p.x) || !Number.isFinite(p.y) || Math.max(Math.abs(p.x), Math.abs(p.y)) > 20000) return arrange();
      layout.positions[id] = {x:p.x, y:p.y};
    }
    layout.disconnected = links(layout).map(linkId).filter(id => parsed.disconnected.includes(id));
    return layout;
  } catch { return arrange(); }
}

export type Trace = {status: "ready" | "held" | "blocked" | "processing"; steps: {id: Stage; note: string}[]};

export function simulate(layout: Layout, s: Scenario): Trace {
  const steps: Trace["steps"] = [];
  const edges = links(layout);
  if (edges.some(c => layout.disconnected.includes(linkId(c)))) return {status:"blocked",steps};
  const push = (id: Stage, note: string) => steps.push({id,note});
  const next = (from: Stage, port = "out") => edges.find(c => c.from === from && c.port === port)!.to;
  push("input", "Each page in this job gets its own reading path.");
  push("extract","Select the paths needed for each page.");
  if (s.input !== "scan") push(next("extract","digital"), "Native text is clear. Skip OCR on this page.");
  if (s.input !== "digital") {
    push(next("extract","scan"), s.model ? "Recognize text in the image locally." : "The OCR model is unavailable. Hold processing.");
    if (!s.model) return {status:"blocked", steps};
  }
  push(next("extract","layout"), "Check word layout, labels and tables on readable pages.");
  const check = next(s.input === "scan" ? "ocr" : "text");
  push(check, {pass:"Initial checks passed.",missing:"Required values are missing.",identity:"NIK needs verification."}[s.finding]);
  let gate = check;
  if (layout.positions.adaptive) {
    gate = next(check);
    push(gate, s.mode === "shadow" ? "Shadow mode preserves the original values and status." :
      s.finding === "identity" && s.input !== "digital" ? "The region may be reread if evidence and budget allow. Confirmation is still required." :
      "No eligible identity region to reread.");
  }
  gate = next(gate);
  push(gate,"Look up internal context and destination by document type.");
  if (s.finding !== "pass") {
    push(next(gate,"hold"),"Wait for human verification. Final export is on hold.");
    return {status:"held", steps};
  }
  const ready = next(gate,"pass");
  push(ready,"This version can enter the local queue.");
  if (layout.positions.export) push(next(ready),"Authorized users can request an export.");
  return {status:"ready",steps};
}
