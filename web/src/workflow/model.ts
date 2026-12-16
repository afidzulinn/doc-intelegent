// A draft contains only topology and layout. No files, OCR text, credentials or API actions.
export const stages = {
  input: ["Orkestrator", "Klasifikasi dan rute", "Kelola satu versi dokumen, periksa sumber dan koordinasikan pemrosesan setiap halaman."],
  extract: ["Agen ekstraksi", "Pilih jalur per halaman", "Utamakan teks asli yang layak. Gunakan OCR bila perlu dan periksa tata letak pada kedua sumber."],
  text: ["Teks asli", "PDF digital", "Baca kata dan posisi langsung dari PDF bila lapisan teksnya layak."],
  layout: ["Tata letak", "Tabel dan label", "Analisis posisi kata, baris, kolom tabel serta pasangan label dan nilai di halaman digital maupun pindai."],
  ocr: ["OCR lokal", "Pindai dan foto", "Rapikan citra lalu deteksi, luruskan, dan baca tulisan pada CPU. Halaman yang sudah selesai tersimpan terenkripsi."],
  validate: ["Agen validasi", "Aturan dan bukti", "Periksa kelengkapan, ketepatan format, konflik identitas, batas skor dan aturan bisnis jenis dokumen."],
  adaptive: ["OCR adaptif", "Verifikasi terbatas", "Periksa bukti dan sisa anggaran. Pembacaan ulang khusus saat ini terbatas pada area NIK yang memenuhi syarat."],
  enrich: ["Agen pengayaan", "Tim dan tujuan", "Cari aturan tenant sesuai jenis dokumen. Tim penerima dan tujuan berasal dari konfigurasi internal, terpisah dari nilai sumber."],
  review: ["Tinjauan petugas", "Verifikasi pengecualian", "Periksa bukti dan koreksi data yang salah. Persetujuan hanya berlaku untuk versi aktif tanpa kekurangan wajib."],
  ready: ["Aksi sistem", "Antrean keluaran", "Teruskan referensi versi yang lolos otomatis atau disetujui petugas ke antrean lokal. Versi tertahan tidak bisa diekspor."],
  export: ["Unduh hasil", "JSON atau CSV", "Unduhan lokal memerlukan izin dan versi siap. Simulasi tidak membuat file."],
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

export type Trace = {status: "ready" | "held" | "blocked"; steps: {id: Stage; note: string}[]};

export function simulate(layout: Layout, s: Scenario): Trace {
  const steps: Trace["steps"] = [];
  const edges = links(layout);
  if (edges.some(c => layout.disconnected.includes(linkId(c)))) return {status:"blocked",steps};
  const push = (id: Stage, note: string) => steps.push({id,note});
  const next = (from: Stage, port = "out") => edges.find(c => c.from === from && c.port === port)!.to;
  push("input", "Satu pekerjaan. Setiap halaman memilih jalur baca sendiri.");
  push("extract","Tentukan jalur yang diperlukan untuk setiap halaman.");
  if (s.input !== "scan") push(next("extract","digital"), "Teks asli cukup jelas. OCR dilewati pada halaman ini.");
  if (s.input !== "digital") {
    push(next("extract","scan"), s.model ? "Jalur pengenalan citra lokal." : "Model pembaca belum tersedia. Tahan proses.");
    if (!s.model) return {status:"blocked", steps};
  }
  push(next("extract","layout"), "Periksa susunan kata, label dan tabel dari halaman yang terbaca.");
  const check = next(s.input === "scan" ? "ocr" : "text");
  push(check, {pass:"Pemeriksaan awal lolos.",missing:"Nilai wajib belum lengkap.",identity:"NIK perlu diverifikasi."}[s.finding]);
  let gate = check;
  if (layout.positions.adaptive) {
    gate = next(check);
    push(gate, s.mode === "shadow" ? "Hanya pembanding. Nilai dan status awal dipertahankan." :
      s.finding === "identity" && s.input !== "digital" ? "Pemeriksaan wilayah mungkin dilakukan bila bukti dan anggaran cukup. Konfirmasi tetap wajib." :
      "Tidak ada wilayah identitas yang sesuai untuk dibaca ulang.");
  }
  gate = next(gate);
  push(gate,"Cari konteks dan tujuan internal sesuai jenis dokumen.");
  if (s.finding !== "pass") {
    push(next(gate,"hold"),"Tunggu verifikasi petugas. Ekspor akhir tertahan.");
    return {status:"held", steps};
  }
  const ready = next(gate,"pass");
  push(ready,"Versi dapat masuk ke antrean lokal.");
  if (layout.positions.export) push(next(ready),"Ekspor dapat diminta oleh pengguna berizin.");
  return {status:"ready",steps};
}
