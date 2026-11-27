"""Compare several stress runs (their results.json) on the same charts: what a change, or more workers, did to throughput, response time and errors.

    python scripts/stress/compare.py run-a/results.json run-b/results.json --names "before,after" --out comparison.html
"""

from __future__ import annotations

import argparse
import json
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import charts  # noqa: E402
import report  # noqa: E402


def _by_users(run: dict, key) -> dict[int, float]:
    return {stage["users"]: key(stage) for stage in run["ramp"]}


def build_html(runs: list[dict], names: list[str], title: str = "InovioHCM stress test: comparison") -> str:
    users = sorted({stage["users"] for run in runs for stage in run["ramp"]})
    labels = [str(u) for u in users]

    def series(key, scale: float = 1.0):
        out = []
        for name, run in zip(names, runs):
            found = _by_users(run, key)
            values = []
            for u in users:
                if u not in found:
                    break  # a run that stopped early (the server was failing) simply ends there, not at zero
                values.append(found[u] * scale)
            out.append((name, values))
        return out

    boxes = [
        charts.line_chart("Throughput (successful requests per second)", labels, series(lambda s: s["rps"]), "requests per second", "virtual users"),
        charts.line_chart("Interactive response time, p95", labels, series(lambda s: s["light"]["p95"]), "milliseconds", "virtual users", threshold=("limit 1000 ms", 1000.0)),
        charts.line_chart("Heavy screens response time, p95", labels, series(lambda s: s["heavy"]["p95"]), "milliseconds", "virtual users", threshold=("limit 5000 ms", 5000.0)),
        charts.line_chart("Failed or refused requests", labels, series(lambda s: s["error_rate"], 100.0), "percent of requests", "virtual users"),
        charts.line_chart("Server CPU (percent of one core)", labels, series(lambda s: s["server"]["cpu_avg"]), "percent", "virtual users"),
        charts.line_chart("Server memory, peak", labels, series(lambda s: s["server"]["rss_max"]), "megabytes", "virtual users"),
    ]
    head = ["Run", "Peak req/s", "Best sustainable users", "Degradation at", "Breaking at", "After the spike", "Memory per minute (soak)"]
    rows = []
    for name, run in zip(names, runs):
        limits, spike, soak = run["limits"], run.get("spike"), run.get("soak")
        rows.append([name, f"{limits['peak_rps']:.1f} (at {limits['peak_rps_users']})", limits["max_sustainable_users"], limits["degradation_users"] or "none", limits["breaking_users"] or "none",
                     ("recovered" if spike["recovered"] else "did NOT recover") if spike else "-", f"{soak['memory_mb_per_min']:+.1f} MB" if soak else "-"])
    stage_rows = []
    for u in users:
        row: list = [u]
        for run in runs:
            stage = next((s for s in run["ramp"] if s["users"] == u), None)
            row.append(f"{stage['rps']:.0f} req/s, p95 {stage['light']['p95']:.0f} ms, errors {stage['error_rate'] * 100:.0f}%" if stage else "not run")
        stage_rows.append(row)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title><style>{report.CSS}</style></head>'
            f'<body><main><h1>{escape(title)}</h1><p class="muted">Same test, same data, same machine; only what is named below differs. {escape(runs[0]["environment"]["os"])}, {runs[0]["environment"]["cpu_cores"]} logical cores.</p>'
            f'<h2>Summary</h2>{report._table(head, rows)}<h2>Charts</h2><div class="charts">{"".join(f"<div class=chartbox>{box}</div>" for box in boxes)}</div>'
            f'<h2>Stage by stage (interactive p95)</h2>{report._table(["Users", *names], stage_rows)}</main></body></html>')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("results", nargs="+", help="results.json files, first = the baseline")
    parser.add_argument("--names", default="", help="comma separated names, one per file")
    parser.add_argument("--out", default="comparison.html")
    parser.add_argument("--title", default="InovioHCM stress test: comparison")
    args = parser.parse_args()
    runs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.results]
    names = [n.strip() for n in args.names.split(",")] if args.names else [Path(p).parent.name for p in args.results]
    if len(names) != len(runs):
        sys.exit("--names needs one name per results file")
    Path(args.out).write_text(build_html(runs, names, args.title), encoding="utf-8")
    print(f"Comparison: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
