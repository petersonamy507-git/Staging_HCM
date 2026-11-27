"""Rebuild report.html and report.md of a finished run from its results.json (after changing the limits in stats.SLO or the wording of the recommendations; the load is not run again).

    python scripts/stress/rebuild.py stress_reports/<run>/results.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import report  # noqa: E402
import stats  # noqa: E402


def rebuild(path: Path) -> Path:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["limits"] = stats.find_limits(data["ramp"])
    data["recommendations"] = stats.recommendations(data)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    (path.parent / "report.html").write_text(report.build_html(data), encoding="utf-8")
    (path.parent / "report.md").write_text(report.build_markdown(data), encoding="utf-8")
    return path.parent / "report.html"


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        print("Rebuilt", rebuild(Path(argument)))
