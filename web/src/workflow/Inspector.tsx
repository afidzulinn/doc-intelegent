import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, ArrowUpRight, CircleAlert, ChevronRight, X } from "lucide-react";
import { extensions, linkId, links, stages, type Extension, type Layout, type Scenario, type Stage, type Trace } from "./model";
import { icons } from "./StageCard";

export type Panel = "test" | "details" | "trace" | "add";
export const tabs: Record<Panel,string> = {test:"Skenario", details:"Tahap",trace:"Hasil",add:"Tambah tahap"};
export const resultLabel = {ready:"Siap digunakan",held:"Menunggu tinjauan",blocked:"Proses terhenti"};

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
  return <aside className="wf-side" aria-label="Panel alur">
    <div className="wf-sidehead"><strong>{panel === "add" ? tabs.add : "Uji alur"}</strong>
      <button aria-label="Tutup panel" onClick={() => open(null)}><X size={18}/></button></div>
    {panel !== "add" && <div className="wf-tabs">
      {(["test","details","trace"] as const).map(k => <button key={k} aria-pressed={k===panel}
        onClick={() => open(k)}>{tabs[k]}</button>)}
    </div>}
    <div className="wf-scroll">
      {panel === "add" && <>
        <p>Seret tahap ke kanvas atau klik untuk menempatkannya otomatis.</p>
        {extensions.map(id => {
          const AddIcon = icons[id], installed = !!layout.positions[id];
          return <button key={id} className="wf-add" draggable={!installed} onDragStart={e => {
            e.dataTransfer.setData("application/x-docintel",id); e.dataTransfer.effectAllowed="copy";
          }} onClick={() => installed ? focus(id) : toggle(id)}>
            <AddIcon size={19}/><span><strong>{stages[id][0]}</strong>
              <small>{installed ? "Sudah di kanvas" : id === "adaptive" ? "Sesudah validasi awal" : "Sesudah aksi sistem"}</small></span>
            <ChevronRight size={17}/>
          </button>;
        })}
        <p className="wf-hint">Tahap wajib tetap tersedia. Sambungan dibatasi agar pemeriksaan data tidak bisa dilewati.</p>
      </>}
      {panel === "test" && <>
        <div className="wf-eyebrow">Sumber dokumen</div>
        <div className="wf-switch">
          {(["digital","scan","mixed"] as const).map((key,i) => <button key={key}
            aria-pressed={scenario.input === key} onClick={() => change({input:key})}>{["Digital","Pindai","Campuran"][i]}</button>)}
        </div>
        <p className="wf-helper">{scenario.input === "mixed" ? "Halaman teks dan gambar melewati jalur berbeda dalam satu berkas." :
          scenario.input === "digital" ? "Teks asli cukup jelas untuk melewati OCR." : "Gambar memerlukan pengenalan teks lokal."}</p>
        {scenario.input !== "digital" && <label className="wf-check"><input type="checkbox" checked={scenario.model}
          onChange={e => change({model:e.target.checked})}/>Model OCR tersedia</label>}
        <label className="wf-field">Hasil validasi awal
          <select value={scenario.finding} onChange={e => change({finding:e.target.value as Scenario["finding"]})}>
            <option value="pass">Semua syarat terpenuhi</option>
            <option value="missing">Nilai wajib belum lengkap</option>
            <option value="identity">NIK perlu diverifikasi</option>
          </select>
        </label>
        {layout.positions.adaptive && <label className="wf-field">Peran OCR adaptif
          <select value={scenario.mode} onChange={e => change({mode:e.target.value as Scenario["mode"]})}>
            <option value="shadow">Pembanding</option><option value="assisted">Pendamping</option>
            <option value="active">Aktif</option>
          </select>
        </label>}
        {showRun && <button type="button" className="wf-action" onClick={run}>Uji alur</button>}
        <div className="wf-outlook">
          <span>{Object.keys(layout.positions).length} tahap</span><span>{connections.length - missing.length} sambungan</span>
        </div>
        <p className="wf-hint">Simulasi menguji keputusan alur dengan kondisi pilihan Anda. Tidak ada OCR, pelatihan, atau perubahan produksi.</p>
      </>}
      {panel === "details" && <>
        <div className="wf-picked"><Icon size={20}/><strong>{stages[selected][0]}</strong></div>
        <p>{stages[selected][2]}</p>
        <div className="wf-eyebrow">Pindahkan tahap</div>
        <div className="wf-move">
          <button aria-label="Geser kiri" onClick={() => move(-32,0)}><ArrowLeft size={17}/></button>
          <button aria-label="Geser atas" onClick={() => move(0,-32)}><ArrowUp size={17}/></button>
          <button aria-label="Geser bawah" onClick={() => move(0,32)}><ArrowDown size={17}/></button>
          <button aria-label="Geser kanan" onClick={() => move(32,0)}><ArrowRight size={17}/></button>
        </div>
        <div className="wf-eyebrow">Sambungan keluar</div>
        {!connections.some(c => c.from === selected) && <p>Jalur berakhir di tahap ini.</p>}
        {connections.filter(c => c.from === selected).map(c => {
          const id = linkId(c), off = layout.disconnected.includes(id);
          return <label className="wf-check" key={id}><input type="checkbox" checked={!off}
            onChange={() => update({...layout,disconnected:off ? layout.disconnected.filter(x => x!==id) : [...layout.disconnected,id]})}/>
            {stages[c.to][0]}</label>;
        })}
        {(selected === "adaptive" || selected === "export") &&
          <button className="wf-remove" onClick={() => toggle(selected)}>Hapus tahap ini</button>}
      </>}
      {panel === "trace" && (!trace ? <>
        <p>Uji satu skenario untuk menelusuri setiap keputusan.</p><button className="wf-action" onClick={run}>Uji sekarang</button>
      </> : <>
        <div role="status" className="wf-verdict" data-status={trace.status}>
          <span>Hasil simulasi</span><strong>{resultLabel[trace.status]}</strong>
        </div>
        {trace.steps.map(({id,note},i) => <button key={id} className="wf-record" onClick={() => focus(id)}>
          <span>{i+1}</span><div><strong>{stages[id][0]}</strong><small>{note}</small></div><ArrowUpRight size={15}/>
        </button>)}
        <button className="wf-action" onClick={() => open("test")}>Ubah skenario</button>
      </>)}
      {!!missing.length && <div className="wf-warning" role="alert">
        <CircleAlert size={16}/> <strong>Sambungan terputus</strong>
        {missing.map(c => <p key={linkId(c)}>{stages[c.from][0]} → {stages[c.to][0]}</p>)}
        <button onClick={() => update({...layout,disconnected:[]})}>Pulihkan sambungan</button>
      </div>}
    </div>
  </aside>;
}
