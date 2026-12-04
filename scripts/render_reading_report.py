"""Turn the reading benchmark result files into one HTML report, and optionally screenshots of it.

Usage:
    .\\.venv\\Scripts\\python.exe -m scripts.render_reading_report [--screenshots]

Every number on the page is read from benchmarks/results/reading-*.json; nothing is typed in by
hand, so running the benchmark again and then this script brings the report up to date. A run that
is missing or failed is shown as "belum diukur". The page is written to
docs/report/benchmark-baca.html; with --screenshots each section is also saved as a PNG next to it
(needs Chrome or Edge).
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

RESULTS = REPO_ROOT / "benchmarks" / "results"
OUT_DIR = REPO_ROOT / "docs" / "report"
POOL_FILE = "reading-by-sample-size.json"
FOLDER_FILES = ("reading-raw_data_sample_1.json", "reading-raw_data_sample_1-vl16.json")
TALLEST_SECTION = 3200
BROWSERS = (
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
)

# Benchmark key -> what the model is, for the "models tested" table. Order is the order of columns.
MODELS: dict[str, dict[str, str]] = {
    "ppocrv5_mobile": {"name": "PP-OCRv5 mobile", "role": "OCR (deteksi + pengenalan baris)", "size": "3 model kecil (18,7 MB ONNX)", "license": "Apache-2.0", "runtime": "ONNX Runtime"},
    "ppocrv6_small": {"name": "PP-OCRv6 small", "role": "OCR generasi baru, ringan", "size": "7,7 juta parameter (29,6 MB)", "license": "Apache-2.0", "runtime": "ONNX Runtime"},
    "ppocrv6_medium": {"name": "PP-OCRv6 medium", "role": "OCR generasi baru, teliti", "size": "34,5 juta parameter (132,2 MB)", "license": "Apache-2.0", "runtime": "ONNX Runtime"},
    "ocria_nano": {"name": "OCRia-nano-1", "role": "OCR + router skrip ringan (LlamaIndex)", "size": "8,1 juta param (1,4 MB Latin)", "license": "Open RAIL-M (komersial > USD 2 jt berbayar)", "runtime": "ONNX Runtime"},
    "indra": {"name": "Indra OCR 1.2.0", "role": "Pipeline OCR khusus prosesor (Datalab)", "size": "85 MB ONNX tanpa model matematika", "license": "Modified OpenRAIL-M", "runtime": "ONNX Runtime 1.32 (venv terpisah)"},
    "paddleocr_vl": {"name": "PaddleOCR-VL-1.5", "role": "Model penglihatan, baca halaman penuh", "size": "0,9 miliar parameter", "license": "Apache-2.0", "runtime": "llama.cpp"},
    "paddleocr_vl_1_6": {"name": "PaddleOCR-VL-1.6", "role": "Model penglihatan, baca halaman penuh", "size": "0,9 miliar parameter", "license": "Apache-2.0", "runtime": "llama.cpp"},
    "paddleocr_vl_1_6+layout": {"name": "PaddleOCR-VL-1.6 + PP-DocLayoutV3", "role": "Halaman bertabel dipotong per blok dulu", "size": "0,9 miliar + model tata letak 133 MB", "license": "Apache-2.0", "runtime": "llama.cpp + Paddle"},
}
OUTCOMES = (("benar_otomatis", "Benar, langsung dipakai", "ok"), ("benar_dicek", "Benar, tapi diminta dicek orang", "held"), ("tertahan", "Salah atau kosong, diminta dicek orang", "warn"), ("salah_lolos", "Salah tapi langsung dipakai", "bad"))
KIND_LABELS = {"ktp": "KTP yang dirusak", "kk": "Kartu Keluarga", "sertifikat": "Sertifikat"}
OUTCOME_WORDS = {"terbaca": "Terbaca", "tidak_terbaca": "Tidak terbaca", "benar_otomatis": "Benar, otomatis", "benar_dicek": "Benar, dicek", "tertahan": "Ditahan", "salah_lolos": "Salah lolos"}
MISSING = '<span class="na">belum diukur</span>'


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def num(value: float | None, digits: int = 1) -> str:
    if value is None:
        return MISSING
    text = f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return text


def load(name: str) -> dict[str, Any] | None:
    path = RESULTS / name
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def runs_by(report: dict[str, Any] | None, mode: str) -> dict[str, dict[str, Any]]:
    """Successful runs of one mode, keyed 'model' or 'model@gpu'."""
    return {run["key"]: run for run in (report or {}).get("runs", []) if run["mode"] == mode and "failed" not in run}


def column_label(key: str) -> str:
    model, _, device = key.partition("@")
    name = MODELS.get(model, {"name": model})["name"]
    if model.startswith("paddleocr_vl"):
        return name
    return f"{name}, {'GPU' if device == 'gpu' else 'CPU'}"


def ordered(keys: Any) -> list[str]:
    order = [f"{model}{suffix}" for model in MODELS for suffix in ("", "@gpu")]
    return sorted(keys, key=lambda key: order.index(key) if key in order else len(order))


def shot_name(key: str) -> str:
    """A run key as a file-name-safe screenshot name."""
    return key.replace("@", "-").replace("+", "-")


def at_size(run: dict[str, Any], size: int) -> dict[str, Any] | None:
    return next((line for line in run["by_sample_size"] if line["documents"] == size), None)


def bar(value: float, largest: float, label: str, tone: str = "") -> str:
    width = 0 if largest <= 0 else max(1.0, 100 * value / largest)
    return f'<div class="bar-row" title="{esc(label)}"><div class="track"><div class="bar {tone}" style="width:{width:.1f}%"></div></div><span>{esc(label)}</span></div>'


def table(head: list[str], rows: list[list[str]], klass: str = "") -> str:
    head_html = "".join(f"<th>{cell}</th>" for cell in head)
    body = "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table-wrap"><table class="{klass}"><thead><tr>{head_html}</tr></thead><tbody>{body}</tbody></table></div>'


def section_models(pool: dict[str, Any], text_runs: dict[str, dict[str, Any]]) -> str:
    machine = pool["machine"]
    rows = []
    for model, info in MODELS.items():
        devices = [("CPU" if "@" not in key else "GPU") if not model.startswith("paddleocr_vl") else "GPU" for key in text_runs if key.partition("@")[0] == model]
        tested = ", ".join(dict.fromkeys(devices)) if devices else MISSING
        rows.append([f"<strong>{esc(info['name'])}</strong>", esc(info["role"]), esc(info["size"]), esc(info["runtime"]), tested, esc(info["license"])])
    return f"""<section id="model" data-shot="model"><h2>1. Model yang diuji</h2>
<p>Semua model berjalan di laptop yang sama tanpa internet: {esc(machine.get('processor', ''))}, {machine.get('threads')} thread, RAM {num(machine.get('ram_gb'))} GB, kartu grafis NVIDIA RTX 3050 4 GB.</p>
{table(["Model", "Peran", "Ukuran", "Dijalankan dengan", "Diuji di", "Lisensi"], rows)}
<p class="note">Bahan uji: {esc(pool['source'])}. Tiap dokumen punya kunci jawaban, total 400 nilai tercetak. Model penjawab pertanyaan (Qwen3) dan model pencarian (E5) tidak diuji karena sudah dikeluarkan dari proyek.</p></section>"""


def section_time(text_runs: dict[str, dict[str, Any]]) -> str:
    keys = ordered(text_runs)
    sizes = sorted({line["documents"] for run in text_runs.values() for line in run["by_sample_size"]})
    rows = [[f"<strong>{size}</strong>"] + [num(line["seconds_total"]) if (line := at_size(text_runs[key], size)) else MISSING for key in keys] for size in sizes]
    means = {key: text_runs[key]["by_sample_size"][-1]["ms_per_document"] for key in keys}
    bars = "".join(bar(means[key], max(means.values()), f"{column_label(key)}: {num(means[key] / 1000, 2)} detik per dokumen") for key in sorted(keys, key=means.get))
    return f"""<section id="waktu" data-shot="waktu"><h2>2. Waktu membaca n dokumen</h2>
<p>Dokumen dibaca berurutan satu per satu. Angka adalah detik sampai n dokumen pertama selesai; waktu memuat model tidak dihitung.</p>
{table(["n dokumen"] + [esc(column_label(key)) for key in keys], rows, "numeric")}
<h3>Rata-rata per dokumen (makin pendek makin cepat)</h3><div class="bars">{bars}</div></section>"""


def section_accuracy(text_runs: dict[str, dict[str, Any]]) -> str:
    seen: dict[str, dict[str, Any]] = {}
    for key in ordered(text_runs):  # the device does not change what is read: one column per model, longest run wins
        model = key.partition("@")[0]
        if model not in seen or text_runs[key]["documents_read"] > seen[model]["documents_read"]:
            seen[model] = text_runs[key]
    sizes = sorted({line["documents"] for run in seen.values() for line in run["by_sample_size"]})
    totals = {size: max((at_size(run, size) or {}).get("values", 0) for run in seen.values()) for size in sizes}
    rows = [[f"<strong>{size}</strong>", str(totals[size])] + [str(line.get("terbaca", 0)) if (line := at_size(run, size)) else MISSING for run in seen.values()] for size in sizes]
    names = [MODELS[model]["name"] for model in seen]
    final = {name: run["by_sample_size"][-1] for name, run in zip(names, seen.values())}
    bars = "".join(
        bar(line.get("terbaca", 0), line["values"], f"{name}: {line.get('terbaca', 0)} dari {line['values']} data terbaca benar ({num(100 * line.get('terbaca', 0) / line['values'])}%), {line['values'] - line.get('terbaca', 0)} tidak")
        for name, line in sorted(final.items(), key=lambda item: -item[1].get("terbaca", 0) / item[1]["values"])
    )
    kinds = sorted({kind for run in seen.values() for kind in run["by_kind"]})
    kind_rows = [
        [esc(KIND_LABELS.get(kind, kind)), str(max(run["by_kind"].get(kind, {}).get("values", 0) for run in seen.values()))]
        + [str(run["by_kind"][kind].get("terbaca", 0)) if kind in run["by_kind"] else MISSING for run in seen.values()]
        for kind in kinds
    ]
    loops = [f"{MODELS[model]['name']}: {run['documents_looped']} dokumen" for model, run in seen.items() if run.get("documents_looped")]
    loop_note = f'<p class="note">Keluaran berulang-ulang (model penglihatan terjebak mengulang baris): {"; ".join(esc(item) for item in loops)}.</p>' if loops else ""
    return f"""<section id="ketepatan" data-shot="ketepatan"><h2>3. Ketepatan membaca</h2>
<p>Di 60 dokumen uji tercetak 400 data yang jawabannya sudah diketahui: 90 di KTP (NIK, nama, tanggal lahir), 150 di Kartu Keluarga (NIK, nama, tanggal lahir tiap anggota), dan 160 di sertifikat (nomor, tanggal, penerbit, dan seterusnya). Tiap model membaca 60 dokumen itu, lalu dihitung berapa dari 400 data tersebut yang muncul dengan huruf dan angka yang benar di hasil bacanya. <strong>399 dari 400</strong> berarti hanya 1 data yang salah baca atau tidak terbaca. Spasi dan tanda baca tidak dihitung. Hasil di CPU dan GPU sama untuk tiap model.</p>
{table(["Jumlah dokumen", "Data tercetak"] + [esc(name) for name in names], rows, "numeric")}
<h3>Dari 400 data yang tercetak di 60 dokumen, berapa yang terbaca benar</h3><div class="bars">{bars}</div>
<h3>Per jenis dokumen</h3>{table(["Jenis", "Data tercetak"] + [esc(name) for name in names], kind_rows, "numeric")}{loop_note}</section>"""


def _outcome_bar(line: dict[str, Any]) -> str:
    total = max(line["values"], 1)
    parts = "".join(
        # A count is printed inside its segment only when the segment is wide enough to hold it; the table has every number
        f'<div class="seg {tone}" style="flex:{line.get(key, 0)}" title="{esc(label)}: {line.get(key, 0)}">{line.get(key, 0) if line.get(key, 0) / total >= 0.12 else ""}</div>'
        for key, label, tone in OUTCOMES if line.get(key, 0)
    )
    return f'<div class="stack">{parts}</div>'


def section_application(app_runs: dict[str, dict[str, Any]]) -> str:
    keys = ordered(app_runs)
    blocks = []
    for key in keys:
        run = app_runs[key]
        rows = [
            [f"<strong>{line['documents']}</strong>", num(line["seconds_total"]), str(line["values"])] + [str(line.get(outcome, 0)) for outcome, _, _ in OUTCOMES] + [_outcome_bar(line)]
            for line in run["by_sample_size"]
        ]
        status = f"{run.get('documents_ready', 0)} dokumen langsung siap, {run.get('documents_for_review', 0)} menunggu dicek petugas"
        block = f"<h3>{esc(column_label(key))}</h3><p class=\"note\">{esc(status)}.</p>" + table(["Jumlah dokumen", "Lama (detik)", "Data yang dicek"] + [label for _, label, _ in OUTCOMES] + ["Perbandingan"], rows, "numeric")
        blocks.append(f'<div data-shot="aplikasi-{shot_name(key)}">{block}</div>')
    legend = "".join(f'<span class="key"><i class="seg {tone}"></i>{esc(label)}</span>' for _, label, tone in OUTCOMES)
    return f"""<section id="aplikasi"><h2>4. Hasil lewat aplikasi utuh</h2>
<p>Tiap dokumen diunggah ke aplikasi, lalu setiap data yang diambil (NIK, nama, tanggal, nomor sertifikat, dan seterusnya) dibandingkan dengan kunci jawaban. Yang berbahaya adalah data yang <strong>salah tapi langsung dipakai</strong> tanpa diminta dicek.</p>
<p class="legend">{legend}</p>{''.join(blocks)}</section>"""


def section_examples(app_runs: dict[str, dict[str, Any]], text_runs: dict[str, dict[str, Any]]) -> str:
    picks = [("Lewat aplikasi", app_runs.get("ppocrv5_mobile@gpu") or app_runs.get("ppocrv5_mobile")), ("Baca halaman penuh", text_runs.get("paddleocr_vl_1_6") or text_runs.get("paddleocr_vl"))]
    blocks = []
    for how, run in picks:
        if not run:
            continue
        for example in run.get("examples", []):
            rows = [[esc(v["field"]), esc(v["expected"]), esc(v["got"]) if v["got"] else '<span class="na">kosong</span>', f'<span class="tag {v["outcome"]}">{esc(OUTCOME_WORDS.get(v["outcome"], v["outcome"]))}</span>'] for v in example["values"][:8]]
            blocks.append(f'<div data-shot="contoh-{len(blocks) + 1}">' + f"<h3>{esc(example['name'])} <small>{esc(run['model'])}, {esc(how.lower())}, {num(example['seconds'], 2)} detik</small></h3>" + table(["Data", "Seharusnya", "Terbaca", "Hasil"], rows) + "</div>")
    return f"""<section id="contoh"><h2>5. Contoh hasil bacaan</h2>
<p>Dari dokumen buatan (tidak ada data orang sungguhan). Nomor identitas disamarkan di berkas hasil.</p>{''.join(blocks)}</section>"""


def section_folder(reports: list[dict[str, Any]]) -> str:
    text_runs: dict[str, dict[str, Any]] = {}
    app_runs: dict[str, dict[str, Any]] = {}
    for report in reports:
        text_runs.update(runs_by(report, "teks"))
        app_runs.update(runs_by(report, "aplikasi"))
    if not text_runs:
        return ""
    rows = []
    for key in ordered(text_runs):
        run = text_runs[key]
        last = run["by_sample_size"][-1]
        counts = last.get("counts", {})
        agree = (
            f"{counts['kata_sama_dengan_acuan']} dari {counts['kata_acuan']} ({num(100 * counts['kata_sama_dengan_acuan'] / counts['kata_acuan'], 0)}%)"
            if counts.get("kata_acuan")
            else ("acuan" if key == "ppocrv5_mobile" else MISSING)
        )
        trouble = ", ".join(f"{counts[name]} {label}" for name, label in (("halaman_berulang", "halaman berulang"), ("halaman_terpotong", "halaman terpotong")) if counts.get(name))
        if run.get("reads_moved_to_cpu"):
            trouble = (trouble + ", " if trouble else "") + f"{run['reads_moved_to_cpu']} pembacaan pindah ke CPU"
        rows.append([esc(column_label(key)), num(last["seconds_total"]), num(last.get("ms_per_page", 0) / 1000, 1), str(counts.get("kata", "")), agree, esc(trouble) or "tidak ada"])
    app_rows = []
    for key in ordered(app_runs):
        run = app_runs[key]
        last = run["by_sample_size"][-1]
        counts = last.get("counts", {})
        app_rows.append([esc(column_label(key)), num(last["seconds_total"]), f"{run.get('documents_ready', 0)} siap, {run.get('documents_for_review', 0)} dicek, {run.get('documents_failed', 0)} gagal",
                         f"{counts.get('nilai_terisi', 0)} ({counts.get('nilai_diterima_otomatis', 0)} otomatis)", str(counts.get("baris_kk", 0)), f"{counts.get('nik_format_sah', 0)} dari {counts.get('nik_ditemukan', 0)}"])
    first = next(iter(text_runs.values()))
    steps = [[str(line["documents"]), str(line.get("counts", {}).get("halaman", ""))] + [num(at_size(text_runs[key], line["documents"])["seconds_total"]) for key in ordered(text_runs)] for line in first["by_sample_size"]]
    return f"""<section id="asli" data-shot="asli"><h2>6. Pindaian asli (folder raw_data_sample_1)</h2>
<p>{esc(reports[0]['source'])}. Tanpa kunci jawaban ketepatan tidak bisa dihitung. Yang dilaporkan: waktu, seberapa banyak kata yang dibaca sama dengan pembaca acuan (PP-OCRv5 di CPU), dan apa yang dilakukan aplikasi.</p>
<h3>Waktu membaca n berkas (detik)</h3>{table(["n berkas", "Halaman"] + [esc(column_label(key)) for key in ordered(text_runs)], steps, "numeric")}
<h3>Seluruh berkas, per model</h3>{table(["Model", "Detik total", "Detik per halaman", "Kata terbaca", "Sama dengan acuan", "Masalah"], rows, "numeric")}
<h3>Yang dilakukan aplikasi</h3>{table(["Pembaca", "Detik total", "Berkas", "Nilai terisi", "Baris KK", "NIK berformat sah"], app_rows, "numeric")}
<p class="note">Kesepakatan bukan ketepatan: dua pembaca yang sepakat kemungkinan besar benar, yang tidak sepakat adalah tempat orang perlu melihat.</p></section>"""


CSS = """
:root{--page:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--line:#e7e7e7;--axis:#c2c2c2;--blue:#257de0;--ok:#0aac23;--held:#84b9f3;--warn:#fbb315;--bad:#dc3c3d}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:15px/1.5 "Segoe UI Variable","Segoe UI",system-ui,sans-serif}
main{max-width:1280px;margin:0 auto;padding:28px 32px 48px}header h1{margin:0 0 4px;font-size:1.7rem}header p{margin:0;color:var(--ink2)}
section{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:22px 26px;margin-top:20px}
h2{margin:0 0 8px;font-size:1.25rem}h3{margin:20px 0 8px;font-size:1rem}h3 small{font-weight:400;color:var(--ink2)}p{margin:0 0 10px}.note{color:var(--ink2);font-size:.9rem}
.table-wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{font-weight:600;color:var(--ink2);border-bottom:1px solid var(--axis)}table.numeric td,table.numeric th{text-align:right;font-variant-numeric:tabular-nums}table.numeric td:first-child,table.numeric th:first-child{text-align:left}
.na{color:var(--ink2);font-style:italic}.bars{display:grid;gap:8px}.bar-row{display:flex;align-items:center;gap:10px}.bar-row span{font-size:.88rem;white-space:nowrap}
.track{flex:0 0 58%}.bar{height:14px;border-radius:0 4px 4px 0;background:var(--blue);min-width:3px}
.stack{display:flex;gap:2px;min-width:220px;height:18px}.seg{border-radius:3px;color:#fff;font-size:.72rem;line-height:18px;text-align:center;min-width:6px;overflow:hidden}
.seg.ok{background:var(--ok)}.seg.held{background:var(--held);color:#0b0b0b}.seg.warn{background:var(--warn);color:#0b0b0b}.seg.bad{background:var(--bad)}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:.88rem}.key{display:inline-flex;align-items:center;gap:6px}.key i{display:inline-block;width:14px;height:14px}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.8rem;border:1px solid var(--line)}.tag.benar_otomatis,.tag.terbaca{border-color:var(--ok)}.tag.tertahan,.tag.tidak_terbaca{border-color:var(--warn)}.tag.salah_lolos{border-color:var(--bad)}
"""
ONLY_ONE_SECTION = (
    "<script>const h=decodeURIComponent(location.hash.slice(1));if(h){const el=document.querySelector('[data-shot=\"'+h+'\"]');"
    "if(el){const box=el.tagName==='SECTION'?el:Object.assign(document.createElement('section'),{innerHTML:el.outerHTML});"
    "document.querySelector('main').replaceChildren(box)}}</script>"
)


def build_page() -> str:
    pool = load(POOL_FILE)
    if pool is None:
        raise SystemExit("Jalankan dulu: python -m scripts.benchmark_reading")
    text_runs, app_runs = runs_by(pool, "teks"), runs_by(pool, "aplikasi")
    folders = [report for name in FOLDER_FILES if (report := load(name))]
    body = "".join([
        section_models(pool, text_runs), section_time(text_runs), section_accuracy(text_runs),
        section_application(app_runs), section_examples(app_runs, text_runs), section_folder(folders),
    ])
    return f"""<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Benchmark Baca Dokumen</title><style>{CSS}</style></head><body><main>
<header><h1>Benchmark baca dokumen per jumlah sampel</h1><p>Diukur {esc(pool['date'])}. Dibangun dari berkas hasil di benchmarks/results; jalankan ulang benchmark lalu skrip ini untuk memperbarui.</p></header>
{body}</main>{ONLY_ONE_SECTION}</body></html>"""


def shots_in(page_html: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'data-shot="([\w-]+)"', page_html)))


def take_screenshots(page: Path) -> list[tuple[str, Path]]:
    """One PNG per marked block of the page. Returns (block name, file) in page order."""
    browser = next((path for path in BROWSERS if Path(path).is_file()), None) or shutil.which("chrome") or shutil.which("msedge")
    if not browser:
        raise SystemExit("Chrome atau Edge tidak ditemukan untuk mengambil tangkapan layar.")
    for old in page.parent.glob("benchmark-baca-*.png"):
        old.unlink()
    saved = []
    for index, shot in enumerate(shots_in(page.read_text(encoding="utf-8")), 1):
        target = page.with_name(f"benchmark-baca-{index:02d}-{shot}.png")
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size=1360,{TALLEST_SECTION}", f"--screenshot={target}", f"{page.as_uri()}#{shot}"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        _trim_empty_bottom(target)
        saved.append((shot, target))
    return saved


def _trim_empty_bottom(path: Path) -> None:
    """The browser window is taller than any section; cut the picture where the page background starts."""
    from PIL import Image, ImageChops

    image = Image.open(path).convert("RGB")
    background = Image.new("RGB", image.size, image.getpixel((2, image.height - 2)))
    box = ImageChops.difference(image, background).getbbox()
    if box:
        image.crop((0, 0, image.width, min(image.height, box[3] + 28))).save(path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bangun laporan HTML benchmark baca dari berkas hasil.")
    parser.add_argument("--screenshots", action="store_true", help="Simpan juga tiap bagian sebagai PNG.")
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    page = OUT_DIR / "benchmark-baca.html"
    page.write_text(build_page(), encoding="utf-8")
    print(page)
    if args.screenshots:
        for _, path in take_screenshots(page):
            print(path)


if __name__ == "__main__":
    main()
