"""The stress report: one self-contained HTML page (charts included) and a short Markdown summary, both made from the plain `data` dict the runner collects."""

from __future__ import annotations

from html import escape
from typing import Any

import charts

CSS = """
:root{--bg:#f6f8fb;--card:#fff;--text:#1c2430;--muted:#5c6b7c;--grid:#e4e9f0;--band:rgba(37,99,235,.06);--line:#d8dfe9;--c1:#2563eb;--c2:#d97706;--c3:#059669;--c4:#dc2626;--c5:#7c3aed;
--good:#047857;--warn:#b45309;--high:#b91c1c;--info:#1d4ed8}
@media (prefers-color-scheme:dark){:root{--bg:#0f1520;--card:#18212f;--text:#e6ecf5;--muted:#9fb0c5;--grid:#2a3547;--band:rgba(96,165,250,.09);--line:#2a3547;--c1:#60a5fa;--c2:#fbbf24;--c3:#34d399;--c4:#f87171;--c5:#a78bfa;
--good:#34d399;--warn:#fbbf24;--high:#f87171;--info:#93c5fd}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 system-ui,'Segoe UI',sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 48px}h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:30px 0 10px}p{margin:6px 0}.muted{color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card b{display:block;font-size:24px;line-height:1.2}.card span{color:var(--muted);font-size:12px}
.verdict{border-left:5px solid var(--c1);background:var(--card);border-radius:8px;padding:12px 16px;margin:14px 0}.verdict.bad{border-color:var(--high)}.verdict.ok{border-color:var(--good)}.verdict.warn{border-color:var(--warn)}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:14px}.chartbox{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px}
.chart{width:100%;height:auto;display:block}table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--line);border-radius:8px;overflow:hidden;font-size:13px}
th,td{padding:6px 10px;text-align:right;border-bottom:1px solid var(--line);white-space:nowrap}th{background:var(--bg);color:var(--muted);font-weight:600}td:first-child,th:first-child{text-align:left}
.scroll{overflow-x:auto}.bad{color:var(--high);font-weight:600}.good{color:var(--good)}.rec{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--info);border-radius:8px;padding:10px 14px;margin:10px 0}
.rec.high{border-left-color:var(--high)}.rec.warn,.rec.medium{border-left-color:var(--warn)}.rec.good{border-left-color:var(--good)}.rec h3{margin:0 0 4px;font-size:15px}.tag{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
ul{margin:6px 0 6px 18px;padding:0}@media (max-width:560px){.charts{grid-template-columns:1fr}}
"""


def _n(value: float, digits: int = 0) -> str:
    return f"{value:,.{digits}f}"


def _table(headers: list[str], rows: list[list[Any]], bad_cells: set[tuple[int, int]] | None = None) -> str:
    bad_cells = bad_cells or set()
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f'<td class="{"bad" if (r, c) in bad_cells else ""}">{escape(str(v))}</td>' for c, v in enumerate(row)) + "</tr>" for r, row in enumerate(rows))
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _verdict(data: dict[str, Any]) -> tuple[str, str]:
    limits = data["limits"]
    if limits["reached_breaking"]:
        return "bad", (f"Breaking point: {limits['breaking_users']} virtual users. Degradation starts at {limits['degradation_users']}; the best stage that still met the limits was {limits['max_sustainable_users']} users "
                       f"({limits['max_sustainable_rps']:.0f} req/s).")
    if limits["reached_degradation"]:
        return "warn", (f"Degradation from {limits['degradation_users']} virtual users; no breaking point reached. Best stage within the limits: {limits['max_sustainable_users']} users ({limits['max_sustainable_rps']:.0f} req/s).")
    return "ok", f"No degradation up to {data['ramp'][-1]['users']} virtual users (peak {limits['peak_rps']:.0f} req/s). The real limit is above the tested range."


def build_html(data: dict[str, Any]) -> str:
    ramp, limits, env = data["ramp"], data["limits"], data["environment"]
    users = [str(stage["users"]) for stage in ramp]
    slo = limits["slo"]
    charts_html = [
        charts.line_chart("Throughput by load", users, [("successful req/s", [stage["rps"] for stage in ramp])], "requests per second", "virtual users"),
        charts.line_chart("Response time by load: interactive calls", users, [("p50", [stage["light"]["p50"] for stage in ramp]), ("p95", [stage["light"]["p95"] for stage in ramp]), ("p99", [stage["light"]["p99"] for stage in ramp])],
                          "milliseconds", "virtual users", threshold=(f"p95 limit {slo['p95_ms']:.0f} ms", slo["p95_ms"])),
        charts.line_chart("Response time by load: heavy screens", users, [("p50", [stage["heavy"]["p50"] for stage in ramp]), ("p95", [stage["heavy"]["p95"] for stage in ramp]), ("p99", [stage["heavy"]["p99"] for stage in ramp])],
                          "milliseconds", "virtual users", threshold=(f"p95 limit {slo['heavy_p95_ms']:.0f} ms", slo["heavy_p95_ms"])),
        charts.line_chart("Error rate by load", users, [("errors %", [stage["error_rate"] * 100 for stage in ramp])], "percent of requests", "virtual users", threshold=(f"limit {slo['error_rate'] * 100:.0f}%", slo["error_rate"] * 100)),
        charts.line_chart("Server CPU by load", users, [("server, % of one core", [stage["server"]["cpu_avg"] for stage in ramp]), ("whole machine %", [stage["server"]["machine_cpu_avg"] for stage in ramp]),
                                                       ("load generator, % of one core", [stage["server"]["generator_cpu_avg"] for stage in ramp])], "percent", "virtual users"),
        charts.line_chart("Server memory by load", users, [("average MB", [stage["server"]["rss_avg"] for stage in ramp]), ("peak MB", [stage["server"]["rss_max"] for stage in ramp])], "megabytes (resident)", "virtual users"),
    ]
    timeline = data.get("timeline") or []
    if timeline:
        bands = [tuple(band) for band in data.get("bands", [])]
        charts_html.append(charts.timeline_chart("CPU over the whole run", [("server, % of one core", [(row["t"], row["cpu"]) for row in timeline]), ("whole machine %", [(row["t"], row["machine_cpu"]) for row in timeline])], "percent", bands))
        charts_html.append(charts.timeline_chart("Server memory over the whole run", [("resident MB", [(row["t"], row["rss_mb"]) for row in timeline])], "megabytes", bands))
    top = max(ramp, key=lambda stage: stage["users"])
    slow = sorted(top["endpoints"].items(), key=lambda item: -item[1]["p95"])[:8]
    if slow:
        charts_html.append(charts.bar_chart(f"Slowest endpoints at {top['users']} users (p95)", [name.split(" ", 1)[1][:16] for name, _ in slow], [row["p95"] for _, row in slow], "milliseconds", "endpoint", "var(--c2)"))

    cards = [(_n(limits["peak_rps"]), f"peak requests/s (at {limits['peak_rps_users']} users)"), (str(limits["max_sustainable_users"]), "users within the limits"),
             (str(limits["degradation_users"] or "none"), "degradation starts at (users)"), (str(limits["breaking_users"] or "none"), "breaking point (users)"),
             (f"{max(stage['server']['rss_max'] for stage in ramp):,.0f} MB", "peak server memory"), (f"{max(stage['server']['cpu_max'] for stage in ramp):,.0f}%", "peak server CPU (one core = 100%)")]
    stage_rows, bad = [], set()
    for r, stage in enumerate(ramp):
        stage_rows.append([stage["users"], _n(stage["requests"]), _n(stage["rps"], 1), _n(stage["light"]["p50"]), _n(stage["light"]["p95"]), _n(stage["heavy"]["p95"]), _n(stage["latency"]["max"]),
                           f"{stage['error_rate'] * 100:.2f}%", f"{stage['server']['cpu_avg']:.0f}%", f"{stage['server']['rss_max']:.0f}", f"{stage['server']['machine_cpu_avg']:.0f}%"])
        if stage["light"]["p95"] > slo["p95_ms"]:
            bad.add((r, 4))
        if stage["heavy"]["p95"] > slo["heavy_p95_ms"]:
            bad.add((r, 5))
        if stage["error_rate"] > slo["error_rate"]:
            bad.add((r, 7))
    endpoint_rows = [[name, row["count"], _n(row["p50"]), _n(row["p95"]), _n(row["p99"]), _n(row["max"]), row["errors"], f"{row['avg_kb']:.1f}"] for name, row in sorted(top["endpoints"].items(), key=lambda item: -item[1]["p95"])]
    parts = [f"<h1>{escape(data['title'])}</h1>", f'<p class="muted">Target {escape(data["target"])} &middot; started {escape(data["started_at"])} &middot; {escape(env["os"])}, {env["cpu_cores"]} logical cores, {env["memory_gb"]:.0f} GB RAM &middot; Python {escape(env["python"])}</p>']
    css_class, text = _verdict(data)
    parts += [f'<div class="verdict {css_class}"><b>{escape(text)}</b></div>', '<div class="cards">' + "".join(f'<div class="card"><b>{escape(v)}</b><span>{escape(label)}</span></div>' for v, label in cards) + "</div>"]
    parts += ["<h2>Charts</h2>", '<div class="charts">' + "".join(f'<div class="chartbox">{c}</div>' for c in charts_html) + "</div>"]
    parts += ["<h2>Load stages</h2>", _table(["Users", "Requests", "Req/s", "Interactive p50 ms", "Interactive p95 ms", "Heavy p95 ms", "max ms", "Errors", "Server CPU", "Server MB (peak)", "Machine CPU"], stage_rows, bad)]
    for extra, label in (("spike", "Spike"), ("soak", "Soak (steady load)")):
        block = data.get(extra)
        if block:
            parts += [f"<h2>{label}</h2>", "<p>" + escape(block["summary_text"]) + "</p>"]
    parts += [f"<h2>Endpoints at {top['users']} users</h2>", _table(["Endpoint", "Requests", "p50 ms", "p95 ms", "p99 ms", "max ms", "Errors", "Avg KB"], endpoint_rows)]
    if data.get("config_review"):
        parts += ["<h2>Configuration that limits capacity</h2>", _table(["Setting", "Value", "Effect"], [[r["setting"], r["value"], r["effect"]] for r in data["config_review"]])]
    parts += ["<h2>Recommendations</h2>"]
    order = {"high": 0, "warn": 1, "medium": 2, "info": 3, "good": 4}
    for rec in sorted(data["recommendations"], key=lambda r: order.get(r["severity"], 9)):
        parts.append(f'<div class="rec {escape(rec["severity"])}"><div class="tag">{escape(rec["severity"])}</div><h3>{escape(rec["title"])}</h3><p>{escape(rec["evidence"])}</p><p><b>What to do:</b> {escape(rec["action"])}</p></div>')
    parts += ["<h2>Method and limits of this report</h2>", "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in data["method"]) + "</ul>"]
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(data["title"])}</title><style>{CSS}</style></head>'
            f'<body><main>{"".join(parts)}</main></body></html>')


def build_markdown(data: dict[str, Any]) -> str:
    limits, env = data["limits"], data["environment"]
    lines = [f"# {data['title']}", "", f"Target `{data['target']}`, {data['started_at']}; {env['os']}, {env['cpu_cores']} logical cores, {env['memory_gb']:.0f} GB RAM.", "", f"**{_verdict(data)[1]}**", "",
             "| Users | Requests | Req/s | Interactive p50 ms | Interactive p95 ms | Heavy p95 ms | Errors | Server CPU | Server MB (peak) |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for stage in data["ramp"]:
        lines.append(f"| {stage['users']} | {stage['requests']} | {stage['rps']:.1f} | {stage['light']['p50']:.0f} | {stage['light']['p95']:.0f} | {stage['heavy']['p95']:.0f} | {stage['error_rate'] * 100:.2f}% | {stage['server']['cpu_avg']:.0f}% | {stage['server']['rss_max']:.0f} |")
    for extra, label in (("spike", "Spike"), ("soak", "Soak")):
        if data.get(extra):
            lines += ["", f"**{label}:** {data[extra]['summary_text']}"]
    lines += ["", "## Recommendations", ""]
    for rec in data["recommendations"]:
        lines.append(f"- **[{rec['severity']}] {rec['title']}**: {rec['evidence']} {rec['action']}")
    lines += ["", f"Limits used: interactive p95 under {limits['slo']['p95_ms']:.0f} ms, heavy p95 under {limits['slo']['heavy_p95_ms']:.0f} ms and errors under {limits['slo']['error_rate']:.0%} (degraded above), errors over {limits['slo']['break_error_rate']:.0%}, interactive p95 over {limits['slo']['break_p95_ms']:.0f} ms or heavy p95 over {limits['slo']['break_heavy_p95_ms']:.0f} ms (broken)."]
    return "\n".join(lines) + "\n"
