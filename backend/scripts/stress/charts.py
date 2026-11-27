"""Small SVG charts for the stress report (no libraries: the report is one self-contained HTML file).

Colours come from CSS variables of the report page (`--c1`..`--c5`, `--grid`, `--text`), so the charts follow its light and dark theme.
"""

from __future__ import annotations

from html import escape
from typing import Sequence

W, H = 760, 300
PAD_L, PAD_R, PAD_T, PAD_B = 62, 18, 34, 46
COLORS = ["var(--c1)", "var(--c2)", "var(--c3)", "var(--c4)", "var(--c5)"]


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    step = 10 ** (len(str(int(value))) - 1)
    for factor in (1, 2, 2.5, 5, 10):
        if value <= factor * step:
            return factor * step
    return 10 * step


def _fmt(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value / 1000:g}k"
    return f"{value:.0f}" if value == int(value) or abs(value) >= 100 else f"{value:.1f}"


def _frame(title: str, y_label: str, y_max: float, body: str, legend: Sequence[tuple[str, str]], x_labels: Sequence[tuple[float, str]], x_title: str) -> str:
    inner_h = H - PAD_T - PAD_B
    grid = []
    for i in range(5):
        y = PAD_T + inner_h * i / 4
        grid.append(f'<line x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--grid)" stroke-width="1"/>')
        grid.append(f'<text x="{PAD_L - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" fill="var(--muted)">{_fmt(y_max * (4 - i) / 4)}</text>')
    ticks = "".join(f'<text x="{x:.1f}" y="{H - PAD_B + 16}" text-anchor="middle" font-size="11" fill="var(--muted)">{escape(label)}</text>' for x, label in x_labels)
    keys = "".join(f'<g transform="translate({PAD_L + 4 + i * 150},{PAD_T - 18})"><rect width="10" height="10" rx="2" fill="{color}"/><text x="15" y="9" font-size="11" fill="var(--text)">{escape(name)}</text></g>'
                   for i, (name, color) in enumerate(legend))
    return (f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}" class="chart"><title>{escape(title)}</title>'
            f'{"".join(grid)}{body}{ticks}'
            f'<text x="{(PAD_L + W - PAD_R) / 2:.0f}" y="{H - 6}" text-anchor="middle" font-size="11" fill="var(--muted)">{escape(x_title)}</text>'
            f'<text transform="translate(14,{(PAD_T + H - PAD_B) / 2:.0f}) rotate(-90)" text-anchor="middle" font-size="11" fill="var(--muted)">{escape(y_label)}</text>{keys}</svg>')


def line_chart(title: str, x_labels: Sequence[str], series: Sequence[tuple[str, Sequence[float]]], y_label: str, x_title: str, threshold: tuple[str, float] | None = None) -> str:
    """Lines over categories (the load stages). `threshold` draws a dashed limit line."""
    n = max(len(x_labels), 1)
    y_max = _nice_max(max([max(values, default=0) for _, values in series] + [threshold[1] if threshold else 0]))
    inner_w, inner_h = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    px = lambda i: PAD_L + (inner_w * (i + 0.5) / n)  # noqa: E731
    py = lambda v: PAD_T + inner_h * (1 - min(v, y_max) / y_max)  # noqa: E731
    body = []
    for index, (name, values) in enumerate(series):
        color = COLORS[index % len(COLORS)]
        points = " ".join(f"{px(i):.1f},{py(v):.1f}" for i, v in enumerate(values))
        body.append(f'<polyline fill="none" stroke="{color}" stroke-width="2.2" points="{points}"/>')
        body.extend(f'<circle cx="{px(i):.1f}" cy="{py(v):.1f}" r="3.2" fill="{color}"><title>{escape(name)} at {escape(str(x_labels[i]))}: {v:.1f}</title></circle>' for i, v in enumerate(values))
    if threshold:
        y = py(threshold[1])
        body.append(f'<line x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}" stroke="var(--c4)" stroke-width="1.5" stroke-dasharray="6 4"/>'
                    f'<text x="{W - PAD_R - 4}" y="{y - 5:.1f}" text-anchor="end" font-size="11" fill="var(--c4)">{escape(threshold[0])}</text>')
    legend = [(name, COLORS[i % len(COLORS)]) for i, (name, _) in enumerate(series)]
    return _frame(title, y_label, y_max, "".join(body), legend, [(px(i), str(label)) for i, label in enumerate(x_labels)], x_title)


def bar_chart(title: str, labels: Sequence[str], values: Sequence[float], y_label: str, x_title: str, color: str = "var(--c1)") -> str:
    n = max(len(labels), 1)
    y_max = _nice_max(max(values, default=0))
    inner_w, inner_h = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    slot = inner_w / n
    bars = []
    for i, value in enumerate(values):
        height = inner_h * min(value, y_max) / y_max
        bars.append(f'<rect x="{PAD_L + slot * i + slot * 0.18:.1f}" y="{PAD_T + inner_h - height:.1f}" width="{slot * 0.64:.1f}" height="{height:.1f}" rx="2" fill="{color}"><title>{escape(str(labels[i]))}: {value:.1f}</title></rect>')
    return _frame(title, y_label, y_max, "".join(bars), [], [(PAD_L + slot * (i + 0.5), str(label)) for i, label in enumerate(labels)], x_title)


def timeline_chart(title: str, series: Sequence[tuple[str, Sequence[tuple[float, float]]]], y_label: str, bands: Sequence[tuple[float, float, str]] = ()) -> str:
    """Lines over time (seconds). `bands` are (start, end, label) stage markers drawn behind the lines."""
    end = max([t for _, points in series for t, _ in points] + [1.0])
    y_max = _nice_max(max([v for _, points in series for _, v in points] + [0.0]))
    inner_w, inner_h = W - PAD_L - PAD_R, H - PAD_T - PAD_B
    px = lambda t: PAD_L + inner_w * t / end  # noqa: E731
    py = lambda v: PAD_T + inner_h * (1 - min(v, y_max) / y_max)  # noqa: E731
    body = []
    for i, (start, stop, label) in enumerate(bands):
        if i % 2 == 0:
            body.append(f'<rect x="{px(start):.1f}" y="{PAD_T}" width="{max(px(stop) - px(start), 0):.1f}" height="{inner_h}" fill="var(--band)"/>')
        body.append(f'<text x="{(px(start) + px(stop)) / 2:.1f}" y="{PAD_T + 12}" text-anchor="middle" font-size="9" fill="var(--muted)">{escape(label)}</text>')
    for index, (name, points) in enumerate(series):
        color = COLORS[index % len(COLORS)]
        body.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.8" points="{" ".join(f"{px(t):.1f},{py(v):.1f}" for t, v in points)}"/>')
    labels = [(px(end * i / 5), f"{end * i / 5:.0f}s") for i in range(6)]
    return _frame(title, y_label, y_max, "".join(body), [(name, COLORS[i % len(COLORS)]) for i, (name, _) in enumerate(series)], labels, "time since the start of the run")
