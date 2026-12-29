"""Final grading and report generation (Step 6)."""

from __future__ import annotations

import json
from collections import defaultdict
from functools import cmp_to_key
from pathlib import Path
from typing import Any

from redcheck.core.grades import (
    GRADES,
    compare_grades,
    grade_info,
    is_fixable,
)
from redcheck.core.runs import (
    assertion_failed,
    is_lost,
    killed,
    new_page_errors,
)


def _grade_test(
    runs: list[dict[str, Any]],
    info: dict[str, Any],
    excluded_entry: dict[str, Any] | None,
) -> str:
    """Assign one of the canonical grades from `GRADES` to a single test."""
    if excluded_entry is not None:
        return "not measurable"

    active_runs = [r for r in runs if r.get("status") != "skipped" and not is_lost(r)]
    if not active_runs:
        return "not measurable"

    blackout_runs = [r for r in active_runs if (r.get("fault") or {}).get("op") == "blackout"]
    targeted_runs = [r for r in active_runs if (r.get("fault") or {}).get("op") != "blackout"]

    blackout_killed = any(killed(r) for r in blackout_runs)
    data_mutation_killed = any(
        assertion_failed(r)
        and (r.get("fault") or {}).get("op") in ("change-value", "change-rows", "flip-booleans")
        for r in targeted_runs
    )
    fail_write_assert_killed = any(
        assertion_failed(r) and (r.get("fault") or {}).get("op") == "fail-write"
        for r in targeted_runs
    )
    write_gated = any(
        killed(r)
        and not assertion_failed(r)
        and r.get("status") == "timedOut"
        and (r.get("fault") or {}).get("op") == "fail-write"
        for r in targeted_runs
    )
    empty_list_killed = any(
        assertion_failed(r) and (r.get("fault") or {}).get("op") == "empty-list"
        for r in targeted_runs
    )
    any_killed = any(killed(r) for r in active_runs)

    if data_mutation_killed or fail_write_assert_killed:
        return "strong"
    if write_gated:
        return "write-gated"
    if empty_list_killed:
        return "unproven"
    if blackout_killed or any_killed:
        if int(info.get("assertionsLinked", 0)) == 0:
            return "no data check"
        return "weak"
    return "decorative"


def build_report(
    baseline_path: str = "output/baseline.json",
    plan_path: str = "output/plan.json",
    faults_path: str = "output/faults.json",
    out_path: str = "output/report.json",
) -> dict[str, Any]:
    """Read baseline/plan/faults JSONs, grade every test, and write `output/report.json`."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    faults = json.loads(Path(faults_path).read_text(encoding="utf-8"))

    baseline_errors_by_key: dict[str, list[str]] = defaultdict(list)
    for row in baseline.get("rows", []):
        errs = (row.get("traffic") or {}).get("pageErrors", [])
        for err in errs:
            if err not in baseline_errors_by_key[row["key"]]:
                baseline_errors_by_key[row["key"]].append(err)

    fault_runs_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in faults.get("rows", []):
        fault_runs_by_key[row["key"]].append(row)

    info_map: dict[str, dict[str, Any]] = plan.get("info", {})
    excluded_map: dict[str, dict[str, Any]] = plan.get("excluded", {})
    all_keys = list(dict.fromkeys([*info_map.keys(), *excluded_map.keys(), *fault_runs_by_key.keys()]))

    test_entries: list[dict[str, Any]] = []
    grade_counts: dict[str, int] = {g["id"]: 0 for g in GRADES}

    for key in all_keys:
        info = info_map.get(key, {})
        excluded_entry = excluded_map.get(key)
        runs = fault_runs_by_key.get(key, [])

        grade_id = _grade_test(runs, info, excluded_entry)
        g_meta = grade_info(grade_id)
        grade_counts[grade_id] = grade_counts.get(grade_id, 0) + 1

        active_runs = [r for r in runs if r.get("status") != "skipped"]
        lost_count = sum(1 for r in active_runs if is_lost(r))
        killed_runs = [r for r in active_runs if not is_lost(r) and killed(r)]
        killed_count = len(killed_runs)
        survived_count = sum(
            1 for r in active_runs if not is_lost(r) and not killed(r)
        )

        confirmed_runs = [r for r in killed_runs if "confirmed" in r]
        confirmation: dict[str, int] | None = None
        if confirmed_runs:
            confirmed_true = sum(1 for r in confirmed_runs if r.get("confirmed") is True)
            confirmation = {
                "checked": len(confirmed_runs),
                "confirmed": confirmed_true,
                "unconfirmed": len(confirmed_runs) - confirmed_true,
            }

        base_errs = baseline_errors_by_key.get(key, [])
        new_errs: list[str] = []
        for r in active_runs:
            for err in new_page_errors(r, base_errs):
                if err not in new_errs:
                    new_errs.append(err)

        meta_src = excluded_entry or info
        test_entries.append(
            {
                "key": key,
                "title": meta_src.get("title", key.split("::")[-1]),
                "file": meta_src.get("file", ""),
                "line": meta_src.get("line", 0),
                "grade": grade_id,
                "label": g_meta["label"],
                "rank": g_meta["rank"],
                "fixable": is_fixable(grade_id),
                "description": g_meta["description"],
                "excludedReason": excluded_entry.get("reason") if excluded_entry else None,
                "kills": {
                    "total": len(active_runs),
                    "killed": killed_count,
                    "survived": survived_count,
                    "lost": lost_count,
                },
                "confirmation": confirmation,
                "newPageErrors": new_errs,
            }
        )

    test_entries.sort(key=cmp_to_key(lambda a, b: compare_grades(a["grade"], b["grade"])))

    report = {
        "summary": {
            "totalTests": len(test_entries),
            "fixableCount": sum(1 for t in test_entries if t["fixable"]),
            "gradeCounts": {k: v for k, v in grade_counts.items() if v > 0},
        },
        "tests": test_entries,
    }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def print_report(report: dict[str, Any]) -> None:
    """Print a clean summary table of test grades and kill counts."""
    tests = report.get("tests", [])
    title_w = max([len(t["title"]) for t in tests] + [4])
    header = f"{'TEST':<{title_w}}  {'KILLED':>6}  {'SURVIVED':>8}  {'LOST':>4}  {'CONFIRMED':>9}  GRADE"
    print(header)
    print("-" * len(header))
    for t in tests:
        k = t["kills"]
        conf = t["confirmation"]
        conf_str = f"{conf['confirmed']}/{conf['checked']}" if conf else "-"
        print(
            f"{t['title']:<{title_w}}  {k['killed']:>6}  {k['survived']:>8}  "
            f"{k['lost']:>4}  {conf_str:>9}  {t['label']} ({t['grade']})"
        )
    summary = report.get("summary", {})
    print()
    print(
        f"Total: {summary.get('totalTests', 0)} tests | "
        f"Fixable: {summary.get('fixableCount', 0)} | "
        f"Grades: {summary.get('gradeCounts', {})}"
    )


if __name__ == "__main__":
    rep = build_report()
    print_report(rep)
