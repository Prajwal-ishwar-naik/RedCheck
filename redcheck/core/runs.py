"""Pure predicates on fault-run result dicts (1:1 port of lib/runs.js)."""

from __future__ import annotations

from typing import Any


def killed(run: dict[str, Any]) -> bool:
    """Return True if the test run failed or timed out."""
    return run.get("status") in ("failed", "timedOut")


def assertion_failed(run: dict[str, Any]) -> bool:
    """Return True if the test run was killed specifically by an assertion failure."""
    return killed(run) and run.get("errorKind") == "assertion"


def is_lost(run: dict[str, Any]) -> bool:
    """Return True if a run failed/skipped before the test body started and without applying a fault."""
    if run.get("status") not in ("failed", "timedOut", "skipped"):
        return False
    if run.get("bodyStarted") is not False:
        return False
    fault = run.get("fault") or {}
    return fault.get("applied") == 0 and fault.get("handlerErrors") == 0


def new_page_errors(run: dict[str, Any], baseline_errors: list[str]) -> list[str]:
    """Return uncaught pageErrors in `run` that were not present in `baseline_errors`."""
    baseline_set = set(baseline_errors)
    return [err for err in (run.get("pageErrors") or []) if err not in baseline_set]
