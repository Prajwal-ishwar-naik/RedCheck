"""Fault mutator and runner (1:1 port of mustfail's lib/cli/run.js & lib/fixture.js)."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from redcheck.core.runs import killed
from redcheck.core.shared import SKIP_KEY, is_id_name


def apply_fault_to_json(data: Any, fault: dict[str, Any]) -> tuple[Any, bool]:
    """Apply a JSON mutation fault (`change-value`, `empty-list`, `change-rows`, `flip-booleans`).

    Returns `(mutated_data, changed_bool)`.
    """
    mutated = copy.deepcopy(data)
    op = fault.get("op")
    path = list(fault.get("path") or [])
    seq = [0]
    changed = False

    def mutate_scalar(val: Any) -> tuple[Any, bool]:
        if isinstance(val, bool):
            return (not val, True)
        if isinstance(val, int):
            return (val + 999 if val != -999 else val + 1001, True)
        if isinstance(val, float):
            return (round(val + 999.13, 2), True)
        if isinstance(val, str):
            seq[0] += 1
            return (f"mustfail-{seq[0]}", True)
        return (val, False)

    def walk_change_value(node: Any, rem: list[str | int]) -> bool:
        if not rem:
            return False
        head = rem[0]
        tail = rem[1:]

        if head == "*" and isinstance(node, list):
            any_changed = False
            for idx, item in enumerate(node):
                if not tail:
                    new_val, ok = mutate_scalar(item)
                    if ok:
                        node[idx] = new_val
                        any_changed = True
                elif walk_change_value(item, tail):
                    any_changed = True
            return any_changed

        if not tail:
            if isinstance(node, dict) and head in node:
                new_val, ok = mutate_scalar(node[head])
                if ok:
                    node[head] = new_val
                    return True
            elif isinstance(node, list) and isinstance(head, int) and 0 <= head < len(node):
                new_val, ok = mutate_scalar(node[head])
                if ok:
                    node[head] = new_val
                    return True
            return False

        if isinstance(node, dict) and head in node:
            return walk_change_value(node[head], tail)
        if isinstance(node, list) and isinstance(head, int) and 0 <= head < len(node):
            return walk_change_value(node[head], tail)
        return False

    def resolve_target(node: Any, rem: list[str | int]) -> Any:
        curr = node
        for part in rem:
            if isinstance(curr, dict) and part in curr:
                curr = curr[part]
            elif isinstance(curr, list) and isinstance(part, int) and 0 <= part < len(curr):
                curr = curr[part]
            else:
                return None
        return curr

    def flip_booleans_walk(node: Any) -> bool:
        any_changed = False
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, bool):
                    node[k] = not v
                    any_changed = True
                elif isinstance(v, (dict, list)):
                    if flip_booleans_walk(v):
                        any_changed = True
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                if isinstance(item, bool):
                    node[idx] = not item
                    any_changed = True
                elif isinstance(item, (dict, list)):
                    if flip_booleans_walk(item):
                        any_changed = True
        return any_changed

    if op == "change-value":
        if not path:
            mutated, changed = mutate_scalar(mutated)
        else:
            changed = walk_change_value(mutated, path)

    elif op == "empty-list":
        if not path:
            if isinstance(mutated, list):
                mutated = []
                changed = True
        else:
            parent = resolve_target(mutated, path[:-1])
            last = path[-1]
            if isinstance(parent, dict) and last in parent and isinstance(parent[last], list):
                parent[last] = []
                changed = True
            elif (
                isinstance(parent, list)
                and isinstance(last, int)
                and 0 <= last < len(parent)
                and isinstance(parent[last], list)
            ):
                parent[last] = []
                changed = True

    elif op == "change-rows":
        target = resolve_target(mutated, path) if path else mutated
        if isinstance(target, list):
            for idx, row in enumerate(target):
                if isinstance(row, dict):
                    for k, v in row.items():
                        if k in SKIP_KEY or is_id_name(k):
                            continue
                        if isinstance(v, str):
                            seq[0] += 1
                            row[k] = f"mustfail-{seq[0]}"
                            changed = True
                elif isinstance(row, str):
                    seq[0] += 1
                    target[idx] = f"mustfail-{seq[0]}"
                    changed = True

    elif op == "flip-booleans":
        target = resolve_target(mutated, path) if path else mutated
        if target is not None:
            changed = flip_booleans_walk(target)

    return mutated, changed


def run_fault_round(
    test_target: str,
    plan_path: str | Path,
    repeat_idx: int,
) -> list[dict[str, Any]]:
    """Execute a single fault round (`repeat_idx`) for `test_target` via pytest."""
    plan_file = Path(plan_path)
    with tempfile.TemporaryDirectory(prefix="redcheck_faults_") as tmp_dir:
        tmp_results = Path(tmp_dir) / f"faults_r{repeat_idx}.json"
        env = os.environ.copy()
        env["REDCHECK_MODE"] = "fault"
        env["REDCHECK_PLAN"] = str(plan_file)
        env["REDCHECK_REPEAT"] = str(repeat_idx)
        env["REDCHECK_RESULTS"] = str(tmp_results)
        env.pop("REDCHECK_APPEND", None)

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            test_target,
            "-p",
            "redcheck.capture.pytest_plugin",
            "-q",
        ]
        subprocess.run(cmd, env=env, check=False)

        if tmp_results.exists():
            data = json.loads(tmp_results.read_text(encoding="utf-8"))
            return data.get("rows", []) if isinstance(data, dict) else list(data)
    return []


def run_faults(
    test_path: str = "demo/test_cart.py",
    plan_path: str = "output/plan.json",
    out_path: str = "output/faults.json",
) -> dict[str, Any]:
    """Execute each planned fault round via pytest and write `output/faults.json`."""
    plan_file = Path(plan_path)
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    max_faults = int(plan.get("maxFaults", 0))

    all_rows: list[dict[str, Any]] = []
    for repeat_idx in range(max_faults):
        all_rows.extend(run_fault_round(test_path, plan_file, repeat_idx))

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    result = {"maxFaults": max_faults, "rows": all_rows}
    out_file.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    active_rows = [r for r in all_rows if r.get("status") != "skipped"]
    killed_count = sum(1 for r in active_rows if killed(r))
    survived_count = sum(1 for r in active_rows if r.get("status") == "passed")
    page_err_count = sum(len(r.get("pageErrors") or []) for r in active_rows)
    print(
        f"Fault runs: {len(active_rows)} active ({killed_count} killed, "
        f"{survived_count} survived, {page_err_count} page errors) -> {out_file}"
    )
    return result


if __name__ == "__main__":
    run_faults()
