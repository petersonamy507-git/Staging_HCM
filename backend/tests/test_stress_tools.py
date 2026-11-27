"""The stress tool's numbers and report (scripts/stress): percentiles, the degradation and breaking points, the recommendations, and a report built from made-up results.

The load itself is not run here: it needs a server and takes minutes (docs/19-stress-testing.md)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "stress"))

import charts  # noqa: E402
import report  # noqa: E402
import stats  # noqa: E402
from stats import Sample  # noqa: E402


def stage(users, rps, p95, errors=0.0, cpu=50.0, machine=20.0, rss=200.0, endpoints=None, error_latency=0.0, heavy_x=2.0):
    return {"label": f"{users} users", "phase": "ramp", "users": users, "seconds": 10, "requests": int(rps * 10), "errors": int(errors * rps * 10), "error_rate": errors, "rps": rps, "statuses": {},
            "error_kinds": {"HTTP 500": 5} if errors else {}, "latency": {"p50": p95 / 3, "p90": p95 * 0.8, "p95": p95, "p99": p95 * 1.3, "max": p95 * 2, "mean": p95 / 2}, "endpoints": endpoints or {},
            "light": {"p50": p95 / 3, "p90": p95 * 0.8, "p95": p95, "p99": p95 * 1.3, "max": p95 * 2, "mean": p95 / 2}, "heavy": {"p50": p95, "p90": p95, "p95": p95 * heavy_x, "p99": p95 * heavy_x, "max": p95 * heavy_x, "mean": p95},
            "error_latency_p50": error_latency, "server": {"cpu_avg": cpu, "cpu_max": cpu, "rss_avg": rss, "rss_max": rss, "threads_max": 20, "machine_cpu_avg": machine, "generator_cpu_avg": 30.0}}


def data_for(ramp, **extra):
    return {"title": "t", "target": "http://127.0.0.1:1", "started_at": "now", "ramp": ramp, "limits": stats.find_limits(ramp), "environment": {"cpu_cores": 8, "memory_gb": 16, "python": "3", "os": "x"},
            "timeline": [{"t": i, "cpu": 50.0, "rss_mb": 200.0 + i, "machine_cpu": 20.0, "generator_cpu": 10.0} for i in range(10)], "bands": [(0, 5, "a"), (5, 10, "b")], "config_review": [], "method": ["m"], **extra}


def test_percentile_interpolates_and_handles_edges():
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert stats.percentile(values, 50) == 30.0 and stats.percentile(values, 100) == 50.0 and stats.percentile(values, 0) == 10.0
    assert stats.percentile(values, 90) == pytest.approx(46.0)
    assert stats.percentile([], 95) == 0.0 and stats.percentile([7.0], 99) == 7.0


def test_a_stage_summary_counts_errors_separately_from_successful_latency():
    samples = [Sample("GET /a", 100.0, 200, size=2048), Sample("GET /a", 300.0, 200, size=2048), Sample("GET /b", 40000.0, 500, "HTTP 500"), Sample("GET /b", 0.0, 0, "timeout"), Sample("GET /report", 3000.0, 200)]
    row = stats.summarize_stage("2 users", "ramp", 2, 2.0, samples, [{"cpu": 80.0, "rss_mb": 150.0, "threads": 12, "machine_cpu": 30.0, "generator_cpu": 10.0}], frozenset({"GET /report"}))
    assert row["requests"] == 5 and row["errors"] == 2 and row["error_rate"] == 0.4 and row["rps"] == 1.5
    assert row["light"]["p50"] == 200.0 and row["heavy"]["p95"] == 3000.0  # heavy screens are measured apart from interactive calls
    assert row["error_kinds"] == {"HTTP 500": 1, "timeout": 1} and row["endpoints"]["GET /a"]["avg_kb"] == 2.0
    assert row["server"]["cpu_max"] == 80.0 and row["server"]["rss_max"] == 150.0


def test_the_limits_find_the_degradation_and_the_breaking_point():
    ramp = [stage(1, 20, 80), stage(10, 150, 300), stage(50, 300, 900), stage(100, 310, 2500), stage(200, 120, 6000, errors=0.2)]
    limits = stats.find_limits(ramp)
    assert (limits["max_sustainable_users"], limits["degradation_users"], limits["breaking_users"], limits["peak_rps_users"]) == (50, 100, 200, 100)
    healthy = stats.find_limits([stage(1, 20, 80), stage(10, 150, 300)])
    assert healthy["degradation_users"] is None and healthy["breaking_users"] is None and healthy["reached_degradation"] is False
    collapse = stats.find_limits([stage(10, 300, 200), stage(50, 100, 400)])  # throughput fell under half of the best before it
    assert collapse["breaking_users"] == 50
    slow_report = stats.find_limits([stage(1, 20, 80), stage(10, 150, 300, heavy_x=20.0)])  # interactive calls fine, but a heavy screen takes 6 s at the 95th percentile
    assert slow_report["degradation_users"] == 10 and slow_report["breaking_users"] is None


def test_memory_growth_is_measured_per_minute():
    series = [{"t": float(i), "rss_mb": 100.0 + i * 0.5} for i in range(60)]  # 0.5 MB per second
    assert stats.memory_slope_mb_per_min(series) == pytest.approx(30.0)
    assert stats.memory_slope_mb_per_min([{"t": 0.0, "rss_mb": 1.0}]) == 0.0


def titles(data):
    return {rec["title"] for rec in stats.recommendations(data)}


def test_recommendations_name_a_single_core_limit_pool_exhaustion_and_memory_growth():
    ramp = [stage(1, 20, 80), stage(50, 200, 1800, cpu=180.0, machine=8.0), stage(100, 90, 31000, errors=0.4, cpu=190.0, machine=9.0, error_latency=30000.0)]
    got = titles(data_for(ramp, soak={"memory_mb_per_min": 12.0, "memory_growth_pct": 30.0, "summary_text": "s"}, spike={"users": 300, "baseline_p95": 50.0, "probe_p95": 4000.0, "recovered": False, "summary_text": "s"}))
    assert {"One server process cannot use the machine", "Probable database connection-pool exhaustion", "Memory keeps growing under steady load", "The server did not recover after the spike", "Capacity limit found"} <= got
    calm = titles(data_for([stage(1, 20, 80), stage(10, 150, 300)], soak={"memory_mb_per_min": 0.1, "memory_growth_pct": 0.5, "summary_text": "s"}))
    assert "No degradation in the tested range" in calm and "Memory is stable under steady load" in calm and "One server process cannot use the machine" not in calm


def test_slow_and_large_endpoints_are_called_out():
    endpoints = {"GET /fast": {"count": 10, "errors": 0, "avg_kb": 1.0, "p50": 20.0, "p90": 30.0, "p95": 40.0, "p99": 50.0, "max": 60.0, "mean": 25.0},
                 "GET /heavy": {"count": 10, "errors": 0, "avg_kb": 180.0, "p50": 900.0, "p90": 1500.0, "p95": 2000.0, "p99": 2500.0, "max": 3000.0, "mean": 1000.0}}
    got = titles(data_for([stage(1, 20, 80), stage(10, 100, 300, endpoints=endpoints)]))
    assert "A few endpoints dominate the slow responses" in got and "Large responses" in got


def test_charts_are_svg_and_report_is_one_self_contained_page():
    svg = charts.line_chart("T", ["1", "10"], [("a", [1.0, 5.0])], "y", "x", threshold=("limit", 3.0))
    assert svg.startswith("<svg") and "polyline" in svg and "limit" in svg
    assert "<rect" in charts.bar_chart("B", ["a", "b"], [1.0, 2.0], "y", "x") and "polyline" in charts.timeline_chart("L", [("s", [(0.0, 1.0), (1.0, 2.0)])], "y", [(0.0, 1.0, "a")])
    endpoints = {"GET /x": {"count": 5, "errors": 0, "avg_kb": 1.0, "p50": 10.0, "p90": 20.0, "p95": 30.0, "p99": 40.0, "max": 50.0, "mean": 15.0}}
    data = data_for([stage(1, 20, 80, endpoints=endpoints), stage(10, 150, 300, endpoints=endpoints)], soak={"memory_mb_per_min": 0.0, "memory_growth_pct": 0.0, "summary_text": "steady"})
    data["recommendations"] = stats.recommendations(data)
    page = report.build_html(data)
    assert page.count("<svg") >= 7 and "https://" not in page and "<script" not in page and "prefers-color-scheme:dark" in page
    assert "| 10 |" in report.build_markdown(data) and "Recommendations" in report.build_markdown(data)


def test_the_runner_refuses_a_target_that_is_not_this_computer():
    import stress_test

    args = stress_test.parse_args(["--base-url", "https://hcm.example.com"])
    with pytest.raises(SystemExit):
        stress_test.check_target(args)
    assert stress_test.check_target(stress_test.parse_args(["--base-url", "http://127.0.0.1:8001"])) == 8001


def test_a_comparison_of_runs_puts_them_on_the_same_charts():
    import compare

    first = data_for([stage(1, 20, 80), stage(10, 150, 900), stage(50, 100, 3000)], spike={"users": 1, "baseline_p95": 1.0, "probe_p95": 1.0, "recovered": False, "summary_text": "s"})
    second = data_for([stage(1, 25, 60), stage(10, 300, 300), stage(50, 500, 700)], soak={"memory_mb_per_min": 0.2, "memory_growth_pct": 1.0, "summary_text": "s"})
    page = compare.build_html([first, second], ["before", "after"])
    assert page.count("<svg") == 6 and "before" in page and "after" in page and "did NOT recover" in page and "500 req/s" in page and "<script" not in page
