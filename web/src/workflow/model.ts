// A draft contains only topology and layout. No files, OCR text, credentials or API actions.
export const stages = {
  input: ["Dokumen masuk", "Berkas & antrean", "Berkas disimpan terenkripsi. Worker mengambil satu pekerjaan dan memeriksa kualitas teks setiap halaman."],
  text: ["Teks PDF", "Lapisan teks asli", "Gunakan teks asli jika kualitasnya cukup. Halaman ini melewati pengenalan gambar."],
  ocr: ["OCR lokal", "Halaman pindai", "Rapikan citra lalu baca dengan mesin yang tersedia di server. Halaman yang selesai memiliki checkpoint terenkripsi."],
  validate: ["Validasi data", "Ekstraksi & aturan", "Kenali jenis halaman, ekstrak nilai dan bukti, lalu periksa format, kelengkapan serta kecocokan identitas."],
  adaptive: ["OCR adaptif", "Kandidat terbatas", "Periksa bukti dan sisa anggaran. Hanya wilayah NIK yang memenuhi syarat dapat dibaca ulang. Petugas memverifikasi kandidat."],
  ready: ["Siap digunakan", "Versi aktif", "Semua pemeriksaan yang disyaratkan sudah terpenuhi. Versi siap dipakai oleh pengguna berizin."],
  review: ["Tinjauan petugas", "Periksa bukti", "Petugas mencocokkan sumber, memperbaiki nilai atau meminta salinan baru. Versi tertahan sampai tinjauan selesai."],
  export: ["Ekspor data", "JSON atau CSV", "Dalam rancangan ini hanya versi siap yang dapat diteruskan ke ekspor. Uji alur tidak membuat berkas bisnis."],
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
export const required: Stage[] = ["input", "text", "ocr", "validate", "ready", "review"];
export const extensions: Extension[] = ["adaptive", "export"];
export const all = [...required, ...extensions];

export function arrange(adaptive = false, output = false): Layout {
  const end = adaptive ? 1024 : 768;
  const positions: Layout["positions"] = {
    input: {x: 0, y: 138}, text: {x: 256, y: 16}, ocr: {x: 256, y: 272},
    validate: {x: 512, y: 138}, ready: {x: end, y: 16}, review: {x: end, y: 272},
  };
  if (adaptive) positions.adaptive = {x: 768, y: 138};
  if (output) positions.export = {x: end + 256, y: 16};
  return {positions, disconnected: []};
}

export function links(layout: Layout): Connection[] {
  const decision = layout.positions.adaptive ? "adaptive" : "validate";
  const result: Connection[] = [
    {from: "input", to: "text", port: "digital"},
    {from: "input", to: "ocr", port: "scan"},
    {from: "text", to: "validate", port: "out"},
    {from: "ocr", to: "validate", port: "out"},
    {from: decision, to: "ready", port: "pass"},
    {from: decision, to: "review", port: "hold"},
  ];
  if (decision === "adaptive") result.push({from: "validate", to: "adaptive", port: "out"});
  if (layout.positions.export) result.push({from: "ready", to: "export", port: "out"});
  return result;
}
export const linkId = (c: Connection) => c.from + "-" + c.to;

export function changeExtension(layout: Layout, id: Extension, point?: Point): Layout {
  const adding = !layout.positions[id];
  const next = { ...layout.positions };
  if (id === "adaptive") {
    for (const stage of ["ready", "review", "export"] as const) {
      const pos = next[stage];
      if (pos) next[stage] = {...pos, x: pos.x + (adding ? 256 : -256)};
    }
  }
  if (adding) {
    const anchor = next[id === "adaptive" ? "validate" : "ready"]!;
    next[id] = point ?? {x: anchor.x + 256, y: anchor.y};
  } else delete next[id];
  const valid = links({positions: next, disconnected: []}).map(linkId);
  return {positions: next, disconnected: layout.disconnected.filter(k => valid.includes(k))};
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
  if (s.input !== "scan") push(next("input","digital"), "Teks asli cukup jelas. OCR dilewati pada halaman ini.");
  if (s.input !== "digital") {
    push(next("input","scan"), s.model ? "Jalur pengenalan citra lokal." : "Model pembaca belum tersedia. Tahan proses.");
    if (!s.model) return {status:"blocked", steps};
  }
  const check = next(s.input === "scan" ? "ocr" : "text");
  push(check, {pass:"Pemeriksaan awal lolos.",missing:"Nilai wajib belum lengkap.",identity:"NIK perlu diverifikasi."}[s.finding]);
  let gate = check;
  if (layout.positions.adaptive) {
    gate = next(check);
    push(gate, s.mode === "shadow" ? "Hanya pembanding. Nilai dan status awal dipertahankan." :
      s.finding === "identity" && s.input !== "digital" ? "Pemeriksaan wilayah mungkin dilakukan bila bukti dan anggaran cukup. Konfirmasi tetap wajib." :
      "Tidak ada wilayah identitas yang sesuai untuk dibaca ulang.");
  }
  if (s.finding !== "pass") {
    push(next(gate,"hold"),"Tunggu verifikasi petugas. Ekspor akhir tertahan.");
    return {status:"held", steps};
  }
  const ready = next(gate,"pass");
  push(ready,"Versi memenuhi syarat untuk digunakan.");
  if (layout.positions.export) push(next(ready),"Ekspor dapat diminta oleh pengguna berizin.");
  return {status:"ready",steps};
}
