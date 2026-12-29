"""Second-look confirmation for killed fault runs to rule out flakiness."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from redcheck.core.runs import is_lost, killed
from redcheck.faults.runner import run_fault_round


def confirm_faults(
    faults_path: str = "output/faults.json",
    plan_path: str = "output/plan.json",
) -> dict[str, Any]:
    """Re-run killed fault runs once more and record `confirmed: True/False`."""
    faults_file = Path(faults_path)
    data: dict[str, Any] = json.loads(faults_file.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = list(data.get("rows", []))

    killed_indices = [
        idx
        for idx, row in enumerate(rows)
        if killed(row) and row.get("status") != "skipped"
    ]
    if not killed_indices:
        print(f"No killed fault runs to confirm in {faults_file}.")
        return data

    confirmed_count = 0
    for idx in killed_indices:
        row = rows[idx]
        key = row["key"]
        repeat_idx = int(row.get("repeat", 0))
        retried_rows = run_fault_round(key, plan_path, repeat_idx)
        match = next(
            (r for r in retried_rows if r.get("key") == key and int(r.get("repeat", 0)) == repeat_idx),
            None,
        )
        is_confirmed = bool(
            match is not None
            and killed(match)
            and not is_lost(match)
            and (match.get("fault") or {}).get("applied", 0) > 0
        )
        row["confirmed"] = is_confirmed
        row["confirmRun"] = (
            {
                "status": match.get("status"),
                "errorKind": match.get("errorKind"),
                "ms": match.get("ms"),
            }
            if match is not None
            else None
        )
        if is_confirmed:
            confirmed_count += 1

    data["rows"] = rows
    faults_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    flaky_count = len(killed_indices) - confirmed_count
    print(
        f"Confirmed {confirmed_count}/{len(killed_indices)} killed fault runs "
        f"({flaky_count} did not reproduce) -> {faults_file}"
    )
    return data


if __name__ == "__main__":
    confirm_faults()
