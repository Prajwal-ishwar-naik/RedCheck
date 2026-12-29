"""Canonical 8-grade engine (Step 6: grader.py)."""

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
from redcheck.core.shared import is_persisting_write


def _summarize_run(run: dict[str, Any] | None) -> dict[str, Any] | None:
    if run is None:
        return None
    fault = run.get("fault") or {}
    return {
        "repeat": run.get("repeat"),
        "op": fault.get("op"),
        "endpoint": fault.get("endpoint"),
        "path": fault.get("path"),
        "status": run.get("status"),
        "errorKind": run.get("errorKind"),
        "confirmed": run.get("confirmed"),
    }


def _classify_test(
    runs: list[dict[str, Any]],
    info: dict[str, Any],
    excluded_entry: dict[str, Any] | None,
) -> tuple[str, str, dict[str, Any] | None, str | None]:
    """Return `(grade_id, why, deciding_run, via)` following the 8-grade priority order."""
    if excluded_entry is not None:
        reason = excluded_entry.get("reason", "excluded in baseline")
        return ("not measurable", f"Excluded in baseline: {reason}.", None, None)

    non_skipped = [r for r in runs if r.get("status") != "skipped"]
    active_runs = [r for r in non_skipped if not is_lost(r)]
    if not active_runs:
        if non_skipped:
            return (
                "not measurable",
                "All fault runs were lost before the test body started.",
                _summarize_run(non_skipped[0]),
                None,
            )
        return ("not measurable", "No fault runs recorded for this test.", None, None)

    blackout_runs = [r for r in active_runs if (r.get("fault") or {}).get("op") == "blackout"]
    targeted_runs = [r for r in active_runs if (r.get("fault") or {}).get("op") != "blackout"]

    blackout_kill = next((r for r in blackout_runs if killed(r)), None)
    data_assert_kill = next(
        (
            r
            for r in targeted_runs
            if assertion_failed(r)
            and (r.get("fault") or {}).get("op") in ("change-value", "change-rows", "flip-booleans")
        ),
        None,
    )
    write_assert_kill = next(
        (
            r
            for r in targeted_runs
            if assertion_failed(r) and (r.get("fault") or {}).get("op") == "fail-write"
        ),
        None,
    )
    write_timeout_kill = next(
        (
            r
            for r in targeted_runs
            if killed(r)
            and not assertion_failed(r)
            and r.get("status") == "timedOut"
            and (r.get("fault") or {}).get("op") == "fail-write"
        ),
        None,
    )
    empty_list_kill = next(
        (
            r
            for r in targeted_runs
            if assertion_failed(r) and (r.get("fault") or {}).get("op") == "empty-list"
        ),
        None,
    )
    halve_list_kill = next(
        (
            r
            for r in targeted_runs
            if assertion_failed(r) and (r.get("fault") or {}).get("op") == "halve-list"
        ),
        None,
    )
    halve_list_survived = any(
        not killed(r) and (r.get("fault") or {}).get("op") == "halve-list"
        for r in targeted_runs
    )
    change_sent_kill = next(
        (
            r
            for r in targeted_runs
            if killed(r) and (r.get("fault") or {}).get("op") == "change-sent"
        ),
        None,
    )
    any_kill = next((r for r in active_runs if killed(r)), None)

    # 1. Decorative: survived blackout and all targeted faults.
    if any_kill is None:
        return (
            "decorative",
            "Survived blackout and all injected faults without failing.",
            _summarize_run(blackout_runs[0] if blackout_runs else active_runs[0]),
            None,
        )

    # 2. Request check: only caught outgoing request mutation.
    if (
        change_sent_kill is not None
        and data_assert_kill is None
        and write_assert_kill is None
    ):
        return (
            "request check",
            "Only failed when outgoing request payload was mutated (`change-sent`).",
            _summarize_run(change_sent_kill),
            None,
        )

    # 3. Strong: assertion failed on mutated data or failed persisting write.
    strong_run = data_assert_kill or write_assert_kill
    if strong_run is not None:
        if strong_run.get("confirmed") is False:
            return (
                "unproven",
                "Initial fault kill did not reproduce on second-look confirmation.",
                _summarize_run(strong_run),
                None,
            )
        fault = strong_run.get("fault") or {}
        op = fault.get("op")
        via = "helper" if strong_run.get("confirmed") is True else None
        if op == "fail-write":
            ep = str(fault.get("endpoint", ""))
            parts = ep.split(" ", 1)
            persisting = len(parts) == 2 and is_persisting_write(parts[0], parts[1], 500)
            why = (
                f"Assertion failed when persisting write `{ep}` returned 500."
                if persisting
                else f"Assertion failed when write `{ep}` returned 500."
            )
        else:
            path_str = ".".join(str(p) for p in (fault.get("path") or [])) or "response"
            why = f"Assertion failed when `{path_str}` was mutated (`{op}`)."
        return ("strong", why, _summarize_run(strong_run), via)

    # 4. Write-gated: stopped on failed write via timeout rather than assertion.
    if write_timeout_kill is not None:
        return (
            "write-gated",
            "Timed out on failed write instead of failing an assertion.",
            _summarize_run(write_timeout_kill),
            None,
        )

    # 5. Post-grade adjustments for halve-list / empty-list.
    if halve_list_kill is not None:
        if halve_list_kill.get("confirmed") is False:
            return (
                "unproven",
                "`halve-list` kill did not reproduce on confirmation.",
                _summarize_run(halve_list_kill),
                None,
            )
        via = "helper" if halve_list_kill.get("confirmed") is True else None
        return (
            "strong",
            "Assertion failed when list length was halved (`halve-list`).",
            _summarize_run(halve_list_kill),
            via,
        )

    if empty_list_kill is not None:
        if halve_list_survived:
            return (
                "unproven",
                "Failed on `empty-list`, but survived `halve-list` and row mutations.",
                _summarize_run(empty_list_kill),
                None,
            )
        return (
            "unproven",
            "Failed on `empty-list` / outage, but survived row data mutations.",
            _summarize_run(empty_list_kill),
            None,
        )

    # 6. Coarse outage only: no data check vs weak.
    if blackout_kill is not None:
        if int(info.get("assertionsLinked", 0)) == 0:
            return (
                "no data check",
                "Failed on outage, but has no assertion linked to server data.",
                _summarize_run(blackout_kill),
                None,
            )
        return (
            "weak",
            "Caught outage (`blackout`), but missed targeted data/write mutations.",
            _summarize_run(blackout_kill),
            None,
        )

    # 7. Fallback unproven for any remaining ambiguous kill.
    return (
        "unproven",
        "Killed by a non-assertion or ambiguous fault outcome.",
        _summarize_run(any_kill),
        None,
    )


def grade_all(
    baseline_path: str = "output/baseline.json",
    plan_path: str = "output/plan.json",
    faults_path: str = "output/faults.json",
    out_path: str = "output/grades.json",
) -> dict[str, Any]:
    """Read baseline/plan/faults JSONs, apply the 8-grade engine, and write `output/grades.json`."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    faults = json.loads(Path(faults_path).read_text(encoding="utf-8"))

    baseline_errors_by_key: dict[str, list[str]] = defaultdict(list)
    for row in baseline.get("rows", []):
        for err in (row.get("traffic") or {}).get("pageErrors", []):
            if err not in baseline_errors_by_key[row["key"]]:
                baseline_errors_by_key[row["key"]].append(err)

    fault_runs_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in faults.get("rows", []):
        fault_runs_by_key[row["key"]].append(row)

    info_map: dict[str, dict[str, Any]] = plan.get("info", {})
    excluded_map: dict[str, dict[str, Any]] = plan.get("excluded", {})
    all_keys = list(dict.fromkeys([*info_map.keys(), *excluded_map.keys(), *fault_runs_by_key.keys()]))

    graded_tests: list[dict[str, Any]] = []
    grade_counts: dict[str, int] = {g["id"]: 0 for g in GRADES}

    for key in all_keys:
        info = info_map.get(key, {})
        excluded_entry = excluded_map.get(key)
        runs = fault_runs_by_key.get(key, [])

        grade_id, why, deciding_run, via = _classify_test(runs, info, excluded_entry)
        g_meta = grade_info(grade_id)
        grade_counts[grade_id] = grade_counts.get(grade_id, 0) + 1

        active_runs = [r for r in runs if r.get("status") != "skipped"]
        lost_count = sum(1 for r in active_runs if is_lost(r))
        killed_count = sum(1 for r in active_runs if not is_lost(r) and killed(r))
        survived_count = sum(1 for r in active_runs if not is_lost(r) and not killed(r))

        base_errs = baseline_errors_by_key.get(key, [])
        new_errs: list[str] = []
        for r in active_runs:
            for err in new_page_errors(r, base_errs):
                if err not in new_errs:
                    new_errs.append(err)

        meta_src = excluded_entry or info
        graded_tests.append(
            {
                "key": key,
                "title": meta_src.get("title", key.split("::")[-1]),
                "file": meta_src.get("file", ""),
                "line": meta_src.get("line", 0),
                "grade": grade_id,
                "label": g_meta["label"],
                "rank": g_meta["rank"],
                "fixable": is_fixable(grade_id),
                "via": via,
                "why": why,
                "deciding_run": deciding_run,
                "kills": {
                    "total": len(active_runs),
                    "killed": killed_count,
                    "survived": survived_count,
                    "lost": lost_count,
                },
                "newPageErrors": new_errs,
            }
        )

    graded_tests.sort(key=cmp_to_key(lambda a, b: compare_grades(a["grade"], b["grade"])))

    result = {
        "summary": {
            "totalTests": len(graded_tests),
            "fixableCount": sum(1 for t in graded_tests if t["fixable"]),
            "gradeCounts": {k: v for k, v in grade_counts.items() if v > 0},
        },
        "tests": graded_tests,
    }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def print_grades_table(result: dict[str, Any]) -> None:
    """Print a clean terminal summary table of graded tests."""
    tests = result.get("tests", [])
    title_w = max([len(t["title"]) for t in tests] + [4])
    grade_w = max([len(t["grade"]) for t in tests] + [5])
    header = f"{'TEST':<{title_w}}  {'GRADE':<{grade_w}}  {'K/S/L':>7}  WHY"
    print(header)
    print("-" * len(header))
    for t in tests:
        k = t["kills"]
        ksl = f"{k['killed']}/{k['survived']}/{k['lost']}"
        via_tag = f" [via:{t['via']}]" if t.get("via") else ""
        print(f"{t['title']:<{title_w}}  {t['grade']:<{grade_w}}  {ksl:>7}  {t['why']}{via_tag}")
    summary = result.get("summary", {})
    print()
    print(
        f"Total: {summary.get('totalTests', 0)} tests | "
        f"Fixable: {summary.get('fixableCount', 0)} | "
        f"Grades: {summary.get('gradeCounts', {})}"
    )


if __name__ == "__main__":
    graded = grade_all()
    print_grades_table(graded)
