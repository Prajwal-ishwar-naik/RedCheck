"""Retry fault runs that failed before test body started without applying a fault."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from redcheck.core.runs import is_lost
from redcheck.faults.runner import run_fault_round


def retry_lost_runs(
    faults_path: str = "output/faults.json",
    plan_path: str = "output/plan.json",
) -> dict[str, Any]:
    """Find lost runs in `faults_path`, re-run them via pytest, and merge results back."""
    faults_file = Path(faults_path)
    data: dict[str, Any] = json.loads(faults_file.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = list(data.get("rows", []))

    lost_indices = [idx for idx, row in enumerate(rows) if is_lost(row)]
    if not lost_indices:
        print(f"No lost fault runs in {faults_file}.")
        return data

    recovered = 0
    for idx in lost_indices:
        row = rows[idx]
        key = row["key"]
        repeat_idx = int(row.get("repeat", 0))
        retried_rows = run_fault_round(key, plan_path, repeat_idx)
        match = next(
            (r for r in retried_rows if r.get("key") == key and int(r.get("repeat", 0)) == repeat_idx),
            None,
        )
        if match is not None:
            match["retried"] = True
            rows[idx] = match
            if not is_lost(match):
                recovered += 1

    data["rows"] = rows
    faults_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(
        f"Retried {len(lost_indices)} lost fault runs ({recovered} recovered) -> {faults_file}"
    )
    return data


if __name__ == "__main__":
    retry_lost_runs()
