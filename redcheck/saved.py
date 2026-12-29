"""Snapshot and regression comparison for saved test grades (Step 9: saved.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from redcheck.core.grades import compare_grades as cmp_grade_rank


def save_grades(
    report_path: str = "output/report.json",
    out_path: str = "redcheck-grades.json",
) -> dict[str, Any]:
    """Snapshot current test grades from `report_path` to `out_path`."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    grades_map = {
        t["key"]: {
            "title": t["title"],
            "grade": t["grade"],
            "rank": t["rank"],
        }
        for t in report.get("tests", [])
    }
    snapshot = {"version": 1, "grades": grades_map}
    out_file = Path(out_path)
    out_file.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(grades_map)} test grades -> {out_file}")
    return snapshot


def compare_grades(
    report_path: str = "output/report.json",
    saved_path: str = "redcheck-grades.json",
) -> dict[str, Any]:
    """Detect tests that got weaker vs `saved_path` or regressed to `decorative`."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    saved_file = Path(saved_path)
    saved_grades: dict[str, dict[str, Any]] = {}
    has_saved = saved_file.exists()
    if has_saved:
        saved_data = json.loads(saved_file.read_text(encoding="utf-8"))
        saved_grades = saved_data.get("grades", {})

    weaker: list[dict[str, Any]] = []
    decorative: list[dict[str, Any]] = []
    improved: list[dict[str, Any]] = []

    for t in report.get("tests", []):
        key = t["key"]
        curr_grade = t["grade"]
        if curr_grade == "decorative":
            decorative.append({"key": key, "title": t["title"], "grade": curr_grade})

        prev = saved_grades.get(key)
        if prev is None:
            continue
        prev_grade = prev["grade"]
        diff = cmp_grade_rank(curr_grade, prev_grade)
        if diff < 0:
            weaker.append(
                {
                    "key": key,
                    "title": t["title"],
                    "previous": prev_grade,
                    "current": curr_grade,
                }
            )
        elif diff > 0:
            improved.append(
                {
                    "key": key,
                    "title": t["title"],
                    "previous": prev_grade,
                    "current": curr_grade,
                }
            )

    return {
        "hasSaved": has_saved,
        "weaker": weaker,
        "decorative": decorative,
        "improved": improved,
    }
