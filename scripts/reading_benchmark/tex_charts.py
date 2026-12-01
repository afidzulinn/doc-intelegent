"""Charts drawn in plain TikZ from measured numbers. Pure functions that return LaTeX.

Each chart has one axis that starts at zero, value labels taken from the data, and no decoration.
Series colours are fixed per model so a model keeps its colour in every chart.
"""

from __future__ import annotations

from scripts.exim_report.latex import num, tex

# Validated categorical order (light surface); a model keeps its slot in every chart
SERIES_COLOURS = ("257DE0", "F47230", "00B894", "F2A600", "EE7FAC", "008A17", "6A4CE2", "EC4647")
OUTCOME_COLOURS = {"benar_otomatis": "0AAC23", "benar_dicek": "84B9F3", "tertahan": "FBB315", "salah_lolos": "DC3C3D"}
GRID = "E7E7E7"
AXIS = "9A9A9A"


def _nice_top(value: float) -> float:
    """A round axis maximum at or above the largest value."""
    magnitude = 10 ** max(len(str(int(value))) - 1, 0)
    return next((step * magnitude for step in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if step * magnitude >= value), value)


def line_chart(series: list[tuple[str, list[tuple[float, float]]]], x_label: str, y_label: str, width: float = 13.0, height: float = 6.2) -> str:
    """One line per model: x = number of samples, y = seconds. Lines are labelled at their right end."""
    xs = [x for _, points in series for x, _ in points]
    top = _nice_top(max(y for _, points in series for _, y in points))
    right = max(xs)
    sx, sy = width / right, height / top
    out = [r"\begin{tikzpicture}[font=\sffamily\footnotesize]"]
    for tick in range(0, 5):
        y = top * tick / 4
        out.append(rf"\draw[draw={{rgb,255:red,231;green,231;blue,231}}] (0,{y * sy:.3f}) -- ({width:.2f},{y * sy:.3f}); \node[left] at (0,{y * sy:.3f}) {{{num(y, 0)}}};")
    for x in sorted(set(xs)):
        out.append(rf"\draw[draw=gray] ({x * sx:.3f},0) -- ({x * sx:.3f},-0.08); \node[below] at ({x * sx:.3f},-0.08) {{{int(x)}}};")
    out.append(rf"\draw[draw=gray] (0,0) -- ({width:.2f},0);")
    labels: list[tuple[float, str, str]] = []
    for index, (label, points) in enumerate(series):
        colour = SERIES_COLOURS[index % len(SERIES_COLOURS)]
        path = " -- ".join(f"({x * sx:.3f},{y * sy:.3f})" for x, y in points)
        out.append(rf"\definecolor{{s{index}}}{{HTML}}{{{colour}}}\draw[s{index}, line width=1.1pt] {path};")
        out += [rf"\fill[s{index}] ({x * sx:.3f},{y * sy:.3f}) circle (1.3pt);" for x, y in points]
        labels.append((points[-1][1] * sy, label, f"s{index}"))
    # Spread the end labels so they do not overlap, keeping their order
    placed = []
    for y, label, colour in sorted(labels):
        y = max(y, placed[-1][0] + 0.36) if placed else y
        placed.append((y, label, colour))
    for (y, label, colour), (true_y, _, _) in zip(placed, sorted(labels)):
        out.append(rf"\draw[{colour}, line width=0.4pt] ({width:.2f},{true_y:.3f}) -- ({width + 0.25:.2f},{y:.3f}); \node[right, text=black] at ({width + 0.25:.2f},{y:.3f}) {{\textcolor{{{colour}}}{{\rule{{6pt}}{{6pt}}}} {tex(label)}}};")
    out.append(rf"\node[below] at ({width / 2:.2f},-0.55) {{{tex(x_label)}}}; \node[rotate=90] at (-1.15,{height / 2:.2f}) {{{tex(y_label)}}};")
    out.append(r"\end{tikzpicture}")
    return "\n".join(out)


def bar_chart(bars: list[tuple[str, float, str]], top: float | None = None, width: float = 9.5) -> str:
    """Horizontal bars, one hue, each with its own value label. `bars` = (name, value, label)."""
    top = top or _nice_top(max(value for _, value, _ in bars))
    out = [r"\begin{tikzpicture}[font=\sffamily\footnotesize]", rf"\definecolor{{bar}}{{HTML}}{{{SERIES_COLOURS[0]}}}"]
    for row, (name, value, label) in enumerate(bars):
        y = -row * 0.62
        out.append(rf"\node[left] at (0,{y:.2f}) {{{tex(name)}}}; \fill[bar, rounded corners=1.5pt] (0,{y - 0.19:.2f}) rectangle ({max(value / top * width, 0.03):.3f},{y + 0.19:.2f}); \node[right] at ({value / top * width:.3f},{y:.2f}) {{{tex(label)}}};")
    out.append(rf"\draw[draw=gray] (0,0.4) -- (0,{-(len(bars) - 1) * 0.62 - 0.4:.2f});")
    out.append(r"\end{tikzpicture}")
    return "\n".join(out)


def stacked_bars(rows: list[tuple[str, dict[str, int]]], legend: list[tuple[str, str]], width: float = 10.5) -> str:
    """One full-width bar per row split by outcome; counts are printed in segments wide enough to hold them."""
    out = [r"\begin{tikzpicture}[font=\sffamily\footnotesize]"]
    for key, colour in OUTCOME_COLOURS.items():
        out.append(rf"\definecolor{{o{key.replace('_', '')}}}{{HTML}}{{{colour}}}")
    for row, (name, counts) in enumerate(rows):
        y = -row * 0.6
        total = sum(counts.get(key, 0) for key, _ in legend) or 1
        x = 0.0
        out.append(rf"\node[left] at (0,{y:.2f}) {{{tex(name)}}};")
        for key, _ in legend:
            share = counts.get(key, 0) / total * width
            if share <= 0:
                continue
            out.append(rf"\fill[o{key.replace('_', '')}] ({x + 0.02:.3f},{y - 0.19:.2f}) rectangle ({x + share - 0.02:.3f},{y + 0.19:.2f});")
            if share > 0.55:
                text_colour = "white" if key in ("benar_otomatis", "salah_lolos") else "black"
                out.append(rf"\node[text={text_colour}] at ({x + share / 2:.3f},{y:.2f}) {{{counts.get(key, 0)}}};")
            x += share
    y = -len(rows) * 0.6 - 0.15
    x = 0.0
    for key, label in legend:
        out.append(rf"\fill[o{key.replace('_', '')}] ({x:.2f},{y - 0.1:.2f}) rectangle ({x + 0.22:.2f},{y + 0.12:.2f}); \node[right] at ({x + 0.24:.2f},{y:.2f}) {{{tex(label)}}};")
        x += 0.75 + 0.17 * len(label)
    out.append(r"\end{tikzpicture}")
    return "\n".join(out)
