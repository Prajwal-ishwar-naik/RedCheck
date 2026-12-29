"""Page-break detection when API calls fail (Step 7: breaks.py)."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from redcheck.core.runs import is_lost, new_page_errors


def detect_breaks(
    baseline_path: str = "output/baseline.json",
    faults_path: str = "output/faults.json",
) -> list[dict[str, Any]]:
    """Detect new uncaught page errors or broken states during blackout/fail-write faults."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    faults = json.loads(Path(faults_path).read_text(encoding="utf-8"))

    base_errors_by_key: dict[str, list[str]] = defaultdict(list)
    for row in baseline.get("rows", []):
        for err in (row.get("traffic") or {}).get("pageErrors", []):
            if err not in base_errors_by_key[row["key"]]:
                base_errors_by_key[row["key"]].append(err)

    breaks: list[dict[str, Any]] = []
    for row in faults.get("rows", []):
        if row.get("status") == "skipped" or is_lost(row):
            continue
        fault = row.get("fault") or {}
        op = fault.get("op")
        if op not in ("blackout", "fail-write"):
            continue

        key = row["key"]
        fresh_errs = new_page_errors(row, base_errors_by_key.get(key, []))
        broken_action = row.get("status") == "timedOut" or (
            row.get("status") == "failed" and row.get("errorKind") == "action"
        )
        if fresh_errs or broken_action:
            breaks.append(
                {
                    "key": key,
                    "title": row.get("title", key.split("::")[-1]),
                    "op": op,
                    "endpoint": fault.get("endpoint"),
                    "status": row.get("status"),
                    "errorKind": row.get("errorKind"),
                    "newPageErrors": fresh_errs,
                    "summary": (
                        f"Uncaught page error(s) on `{op}`: {fresh_errs[0]}"
                        if fresh_errs
                        else f"Page interaction broke (`{row.get('status')}` / `{row.get('errorKind')}`) on `{op}`."
                    ),
                }
            )

    return breaks
