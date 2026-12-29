"""GitHub Actions step summary formatter (Step 8: summary.py)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


def format_step_summary(report: dict[str, Any]) -> str:
    """Format a compact Markdown summary from `output/report.json`."""
    summary = report.get("summary", {})
    counts = summary.get("gradeCounts", {})
    counts_str = ", ".join(f"{k}: {v}" for k, v in counts.items()) or "none"

    lines: list[str] = [
        "### RedCheck Summary",
        "",
        f"**Tests:** {summary.get('totalTests', 0)} | "
        f"**Fixable:** {summary.get('fixableCount', 0)} | "
        f"**Page breaks:** {summary.get('breaksCount', 0)} | "
        f"**Stale mocks:** {summary.get('staleMocksCount', 0)}",
        f"**Grades:** {counts_str}",
        "",
        "| Grade | Test | Why |",
        "| --- | --- | --- |",
    ]
    for t in report.get("tests", []):
        why = str(t.get("why", "")).replace("|", "\\|")
        lines.append(f"| `{t['grade']}` | `{t['title']}` | {why} |")

    return "\n".join(lines) + "\n"


def write_step_summary(report_path: str = "output/report.json") -> str:
    """Append the compact summary to `GITHUB_STEP_SUMMARY` if set, else print to stdout."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    md = format_step_summary(report)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with Path(summary_file).open("a", encoding="utf-8") as fh:
            fh.write(md)
        print(f"Appended summary to {summary_file}")
    else:
        print(md, end="")
    return md


if __name__ == "__main__":
    write_step_summary()
