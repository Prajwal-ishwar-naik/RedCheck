"""Structured per-test evidence extraction (Step 7: evidence.py)."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from redcheck.core.runs import is_lost, killed, new_page_errors
from redcheck.core.shared import is_auth_url, is_telemetry_url


def collect_evidence(
    baseline_path: str = "output/baseline.json",
    faults_path: str = "output/faults.json",
    grades_path: str = "output/grades.json",
) -> dict[str, Any]:
    """Build structured evidence per test from baseline, faults, and grades JSONs."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    faults = json.loads(Path(faults_path).read_text(encoding="utf-8"))
    grades = json.loads(Path(grades_path).read_text(encoding="utf-8"))

    baseline_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in baseline.get("rows", []):
        baseline_by_key[row["key"]].append(row)

    faults_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in faults.get("rows", []):
        faults_by_key[row["key"]].append(row)

    tests_evidence: dict[str, dict[str, Any]] = {}
    for g_entry in grades.get("tests", []):
        key = g_entry["key"]
        base_rows = baseline_by_key.get(key, [])
        first_base = base_rows[0] if base_rows else {}
        traffic = first_base.get("traffic") or {}

        endpoints = [
            ep
            for ep in traffic.get("endpoints", [])
            if not ep.get("auth")
            and not is_auth_url(ep.get("url", ""))
            and not ep.get("telemetry")
            and not is_telemetry_url(ep.get("url", ""))
        ]

        base_errors: list[str] = []
        for r in base_rows:
            for err in (r.get("traffic") or {}).get("pageErrors", []):
                if err not in base_errors:
                    base_errors.append(err)

        runs = [
            r
            for r in faults_by_key.get(key, [])
            if r.get("status") != "skipped" and not is_lost(r)
        ]

        fields_changed: list[dict[str, Any]] = []
        survived: list[dict[str, Any]] = []
        new_errs: list[str] = []

        for r in runs:
            f = r.get("fault") or {}
            was_killed = killed(r)
            item = {
                "op": f.get("op"),
                "endpoint": f.get("endpoint"),
                "path": f.get("path"),
                "killed": was_killed,
                "status": r.get("status"),
                "errorKind": r.get("errorKind"),
            }
            fields_changed.append(item)
            if not was_killed:
                survived.append(
                    {
                        "op": f.get("op"),
                        "endpoint": f.get("endpoint"),
                        "path": f.get("path"),
                    }
                )
            for err in new_page_errors(r, base_errors):
                if err not in new_errs:
                    new_errs.append(err)

        tests_evidence[key] = {
            "key": key,
            "title": g_entry["title"],
            "file": g_entry["file"],
            "line": g_entry["line"],
            "grade": g_entry["grade"],
            "fixable": g_entry["fixable"],
            "endpoints": endpoints,
            "expects": list(first_base.get("expects") or []),
            "shown": list(traffic.get("shown") or []),
            "fieldsChanged": fields_changed,
            "survived": survived,
            "baselinePageErrors": base_errors,
            "newPageErrors": new_errs,
        }

    return {"tests": tests_evidence}
