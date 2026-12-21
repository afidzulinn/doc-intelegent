"""Write one evaluation run folder: config, manifest, metrics, CSV tables, summary and an HTML report.

Values in error_analysis.csv are masked by default (identity numbers keep their last two digits,
names their initials). Charts are static SVG with a native tooltip per mark; N/A is drawn as text,
never as a zero-length bar. Palette: the validated default slots (blue #257de0, orange #f47230).
"""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from scripts.evaluation.records import Metric

BLUE, ORANGE, INK, MUTED, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"


def mask(field: str, value: str | None) -> str | None:
    if value in (None, ""):
        return value
    if field in ("nik", "nomor_kk") or value.isdigit():
        return "*" * max(0, len(value) - 2) + value[-2:]
    return " ".join(w[0] + "*" * (len(w) - 1) for w in value.split())


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in r.items()})


def fmt(v: float | None, pct: bool = True) -> str:
    if v is None:
        return "N/A"
    return f"{100 * v:.2f}%" if pct else f"{v:.3f}"


# ---- SVG charts ---------------------------------------------------------------------------------

def bars(title: str, items: list[tuple[str, float | None]], *, pct: bool = True, maximum: float | None = None,
         series: list[tuple[str, str]] | None = None, groups: list[tuple[str, list[float | None]]] | None = None) -> str:
    """Horizontal bars. groups = [(label, [v_series1, v_series2])] for a grouped chart."""
    rows = groups or [(label, [v]) for label, v in items]
    k = len(rows[0][1]) if rows else 1
    colours = [BLUE, ORANGE][:k]

    def name_of(j: int) -> str:
        return f" ({html.escape(series[j][0])})" if series else ""
    finite = [v for _, vs in rows for v in vs if v is not None]
    top = maximum or (1.0 if pct else (max(finite) if finite else 1.0)) or 1.0
    label_w, plot_w, bar_h, gap = 230, 420, 14, 2
    row_h = k * (bar_h + gap) + 10
    height = 40 + row_h * len(rows) + 24
    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(title)}" viewBox="0 0 {label_w + plot_w + 90} {height}" '
            f'width="100%" style="max-width:760px;font:12px Arial,sans-serif">'),
           f'<text x="0" y="16" fill="{INK}" font-weight="700">{html.escape(title)}</text>']
    for t in (0, 0.5, 1):
        x = label_w + plot_w * t
        out.append(f'<line x1="{x}" y1="26" x2="{x}" y2="{height - (24 if series else 14)}" stroke="{GRID}"/>')
        if not series:
            tick = fmt(top * t) if pct else f"{top * t:.3g}"
            out.append(f'<text x="{x}" y="{height - 2}" fill="{MUTED}" font-size="10" text-anchor="middle">{tick}</text>')
    y = 32
    for label, vals in rows:
        out.append(f'<text x="{label_w - 8}" y="{y + bar_h}" fill="{INK}" text-anchor="end">{html.escape(label[:34])}</text>')
        for j, v in enumerate(vals):
            yy = y + j * (bar_h + gap)
            if v is None:
                out.append(f'<text x="{label_w + 4}" y="{yy + bar_h - 3}" fill="{MUTED}">N/A</text>')
                continue
            w = max(1.0, plot_w * min(v, top) / top)
            text = fmt(v, pct) if pct else f"{v:.3g}"
            out.append(f'<rect x="{label_w}" y="{yy}" width="{w:.1f}" height="{bar_h}" rx="4" fill="{colours[j]}">'
                       f'<title>{html.escape(label)}{name_of(j)}: {text}</title></rect>')
            out.append(f'<text x="{label_w + w + 6:.1f}" y="{yy + bar_h - 3}" fill="{INK}">{text}</text>')
        y += row_h
    if series:
        x = label_w
        for (name, _), colour in zip(series, colours):
            out.append(f'<rect x="{x}" y="{height - 16}" width="11" height="11" rx="3" fill="{colour}"/>'
                       f'<text x="{x + 16}" y="{height - 6}" fill="{INK}">{html.escape(name)}</text>')
            x += 200
    out.append("</svg>")
    return "".join(out)


def line(title: str, points: list[tuple[float, float | None]], xlabel: str, ylabel: str, *, pct_y: bool = True) -> str:
    pts = [(x, y) for x, y in points if y is not None]
    if len(pts) < 2:
        return f"<p><b>{html.escape(title)}</b>: N/A (fewer than two measured points)</p>"
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y1 = 1.0 if pct_y else max(p[1] for p in pts) * 1.1 or 1.0
    W, H, L, B = 640, 260, 60, 40
    sx = lambda x: L + (W - L - 20) * ((x - x0) / ((x1 - x0) or 1))
    sy = lambda y: H - B - (H - B - 30) * (y / y1)
    path = " ".join(f"{'M' if i == 0 else 'L'}{sx(x):.1f},{sy(y):.1f}" for i, (x, y) in enumerate(pts))
    out = [(f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{html.escape(title)}" viewBox="0 0 {W} {H}" width="100%" '
            f'style="max-width:680px;font:12px Arial,sans-serif">'),
           f'<text x="0" y="16" fill="{INK}" font-weight="700">{html.escape(title)}</text>',
           f'<line x1="{L}" y1="{H - B}" x2="{W - 20}" y2="{H - B}" stroke="{GRID}"/>',
           f'<line x1="{L}" y1="30" x2="{L}" y2="{H - B}" stroke="{GRID}"/>',
           f'<text x="{(W + L) / 2}" y="{H - 6}" fill="{MUTED}" text-anchor="middle">{html.escape(xlabel)}</text>',
           (f'<text x="12" y="{(H - B) / 2 + 20}" fill="{MUTED}" transform="rotate(-90 12 {(H - B) / 2 + 20})" '
            f'text-anchor="middle">{html.escape(ylabel)}</text>'),
           f'<path d="{path}" fill="none" stroke="{BLUE}" stroke-width="2"/>']
    for x, y in pts:
        ytext = fmt(y) if pct_y else f"{y:.3g}"
        out.append(f'<circle cx="{sx(x):.1f}" cy="{sy(y):.1f}" r="4" fill="{BLUE}" stroke="#fff" stroke-width="2">'
                   f'<title>{xlabel} {x:.3g}: {ylabel} {ytext}</title></circle>')
    for x in sorted({p[0] for p in pts})[:: max(1, len(pts) // 8)]:
        out.append(f'<text x="{sx(x):.1f}" y="{H - B + 14}" fill="{MUTED}" font-size="10" text-anchor="middle">{x:.3g}</text>')
    for t in (0, 0.5, 1):
        out.append(f'<text x="{L - 6}" y="{sy(y1 * t) + 4:.1f}" fill="{MUTED}" font-size="10" text-anchor="end">'
                   f'{fmt(y1 * t) if pct_y else f"{y1 * t:.3g}"}</text>')
    out.append("</svg>")
    return "".join(out)


def histogram(title: str, values: list[float], bins: int = 12) -> str:
    if not values:
        return f"<p><b>{html.escape(title)}</b>: N/A</p>"
    lo, hi = min(values), max(values)
    width = (hi - lo) / bins or 1.0
    counts = [0] * bins
    for v in values:
        counts[min(bins - 1, int((v - lo) / width))] += 1
    items: list[tuple[str, float | None]] = [(f"{lo + i * width:.2f}-{lo + (i + 1) * width:.2f} s", float(c)) for i, c in enumerate(counts)]
    return bars(title, items, pct=False, maximum=max(counts) or 1)


# ---- run folder ---------------------------------------------------------------------------------

def _target_row(t: dict) -> str:
    ci = "" if t["ci_low"] is None else f"[{fmt(t['ci_low'])}, {fmt(t['ci_high'])}]"
    return (f"<tr><td><code>{t['metric']}</code></td><td>{t['operator']} {t['target']}</td><td>{fmt(t['score'])}</td>"
            f"<td>{ci}</td><td>{t['sample_size']}</td><td><b>{t['status']}</b></td></tr>")


def metric_table(metrics: list[Metric]) -> str:
    rows = []
    for m in metrics:
        score = "N/A" if m.score is None else (f"{m.score:.4f}")
        ci = "" if m.ci_low is None else f"[{m.ci_low:.4f}, {m.ci_high:.4f}]"
        num = "" if m.numerator is None else f"{m.numerator:g} / {m.denominator:g}"
        rows.append(f"<tr><td>{html.escape(m.level)}</td><td><code>{html.escape(m.name)}</code></td><td>{score}</td>"
                    f"<td>{ci}</td><td>{num}</td><td>{m.sample_size}</td><td>{html.escape(m.definition)}"
                    f"{(' <i>' + html.escape(m.note) + '</i>') if m.note else ''}</td></tr>")
    return ("<table><thead><tr><th>Level</th><th>Metric</th><th>Score</th><th>95% CI</th><th>Numerator / denominator</th>"
            "<th>n docs</th><th>Definition</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def write_run(run_dir: Path, *, config: dict, manifest: dict, metrics: dict[str, list[Metric]], tables: dict[str, list[dict]],
              targets: list[dict], charts: list[str], summary_md: str) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "charts").mkdir(exist_ok=True)
    # JSON is a subset of YAML 1.2, so config.yaml needs no YAML library.
    (run_dir / "config.yaml").write_text(json.dumps(config, indent=2, default=str) + "\n", encoding="utf-8")
    (run_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    (run_dir / "metrics.json").write_text(json.dumps({k: [m.as_dict() for m in v] for k, v in metrics.items()} | {"targets": targets},
                                                    indent=1, default=str) + "\n", encoding="utf-8")
    for name, rows in tables.items():
        write_csv(run_dir / f"{name}.csv", rows)
    for i, svg in enumerate(charts):
        if svg.startswith("<svg"):
            (run_dir / "charts" / f"chart_{i:02d}.svg").write_text(svg, encoding="utf-8")
    (run_dir / "benchmark_summary.md").write_text(summary_md, encoding="utf-8")
    target_rows = "".join(_target_row(t) for t in targets)
    sections = "".join(f"<h2>{html.escape(name)}</h2>{metric_table(ms)}" for name, ms in metrics.items())
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>Document intelligence evaluation</title>
<style>body{{font:14px Arial,sans-serif;color:{INK};max-width:1200px;margin:24px auto;padding:0 16px}}
table{{border-collapse:collapse;width:100%;margin:12px 0 28px;font-size:12px}}td,th{{border-bottom:1px solid {GRID};padding:5px 6px;
text-align:left;vertical-align:top}}th{{color:{MUTED}}}code{{font-size:11px}}.note{{background:#fff7e6;border:1px solid #f2c46d;
padding:10px 14px;border-radius:8px}}.charts{{display:grid;grid-template-columns:1fr;gap:28px;margin:20px 0}}</style>
<h1>Document intelligence evaluation</h1>
<p class="note">Data: <b>{html.escape(manifest.get('data_kind', ''))}</b>, dataset version {html.escape(str(manifest.get('dataset_version')))},
{len(manifest.get('documents', []))} documents. Synthetic results are not real-world accuracy. A target is PASS or FAIL only
when the whole 95% interval is on one side of it; otherwise INSUFFICIENT_DATA.</p>
<h2>Engineering targets</h2><table><thead><tr><th>Metric</th><th>Target</th><th>Score</th><th>95% CI</th><th>n docs</th>
<th>Status</th></tr></thead><tbody>{target_rows}</tbody></table>
<h2>Charts</h2><div class="charts">{''.join(charts)}</div>{sections}</html>"""
    (run_dir / "evaluation_report.html").write_text(page, encoding="utf-8")
