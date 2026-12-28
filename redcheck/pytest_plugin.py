"""Pytest plugin for RedCheck baseline recording (`-p redcheck.pytest_plugin`)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from redcheck.baseline import TestTrafficRecorder, _ensure_output_gitignore
from redcheck.expect_wrap import (
    ExpectRecorder,
    install_expect_hook,
    uninstall_expect_hook,
)

_SESSION_ROWS: list[dict[str, Any]] = []


def _is_baseline_mode() -> bool:
    return os.environ.get("REDCHECK_MODE") == "baseline"


class _FallbackPlaywrightPlugin:
    """Minimal fallback `page` fixture when `pytest-playwright` is not installed."""

    @pytest.fixture(scope="session")
    def _redcheck_pw_browser(self) -> Any:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                yield browser
            finally:
                browser.close()

    @pytest.fixture
    def page(self, _redcheck_pw_browser: Any) -> Any:
        context = _redcheck_pw_browser.new_context()
        pg = context.new_page()
        try:
            yield pg
        finally:
            context.close()


def pytest_configure(config: pytest.Config) -> None:
    """Reset session rows and ensure expect() is hooked before test modules import."""
    _SESSION_ROWS.clear()
    if not config.pluginmanager.hasplugin("playwright"):
        config.pluginmanager.register(_FallbackPlaywrightPlugin(), "redcheck_fallback_playwright")
    if _is_baseline_mode():
        # Pre-patch expect() before test collection imports test modules.
        from redcheck.expect_wrap import _ensure_patched

        _ensure_patched()


@pytest.fixture(autouse=True)
def _redcheck_baseline_fixture(request: pytest.FixtureRequest) -> Any:
    """Attach traffic & expect recorders to each Playwright test in baseline mode."""
    if not _is_baseline_mode() or "page" not in request.fixturenames:
        yield
        return

    page = request.getfixturevalue("page")
    traffic_rec = TestTrafficRecorder()
    traffic_rec.attach(page, page.context)

    expect_rec = ExpectRecorder()
    install_expect_hook(expect_rec)

    state = {
        "traffic": traffic_rec,
        "expect": expect_rec,
        "page": page,
        "scanned": False,
    }
    setattr(request.node, "_redcheck_state", state)

    try:
        yield
    finally:
        if not state["scanned"]:
            traffic_rec.scan_page(page)
            state["scanned"] = True
        uninstall_expect_hook()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Any:
    """Capture per-test status, timing, errorKind, expectations, and traffic."""
    outcome = yield
    if not _is_baseline_mode():
        return

    report = outcome.get_result()
    state: dict[str, Any] | None = getattr(item, "_redcheck_state", None)

    # Record on call phase, or on setup failure/skip before call runs.
    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        if state is not None and not state["scanned"]:
            if report.outcome == "passed":
                try:
                    state["page"].wait_for_load_state("networkidle", timeout=500)
                except Exception:
                    pass
            state["traffic"].scan_page(state["page"])
            state["scanned"] = True

        expect_rec: ExpectRecorder | None = state["expect"] if state else None
        traffic_rec: TestTrafficRecorder | None = state["traffic"] if state else None

        expects = list(expect_rec.expects) if expect_rec else []
        visibility_only = expect_rec.visibility_only if expect_rec else False

        status = report.outcome  # "passed" | "failed" | "skipped"
        error_text: str | None = None
        error_kind: str | None = None

        if status == "failed":
            error_text = report.longreprtext
            if "Timeout" in error_text and "exceeded" in error_text and not any(
                e["failed"] for e in expects
            ):
                status = "timedOut"
            is_assertion = (
                (call.excinfo is not None and issubclass(call.excinfo.type, AssertionError))
                or any(e["failed"] for e in expects)
            )
            error_kind = "assertion" if is_assertion else "action"

        if traffic_rec is not None:
            traffic_rec.asserted = [
                {"matcher": e["matcher"], "expected": e["expected"], "loc": e["loc"]}
                for e in expects
            ]
            traffic_dict = traffic_rec.to_dict()
        else:
            traffic_dict = {
                "endpoints": [],
                "asserted": [],
                "shown": [],
                "pageErrors": [],
            }

        try:
            rel_file = os.path.relpath(str(item.fspath), os.getcwd())
        except ValueError:
            rel_file = str(item.fspath)
        line_no = (item.location[1] + 1) if item.location and item.location[1] is not None else 0

        _SESSION_ROWS.append(
            {
                "key": f"{rel_file}::{item.name}",
                "file": rel_file,
                "line": line_no,
                "title": item.name,
                "repeat": int(os.environ.get("REDCHECK_REPEAT", "0")),
                "status": status,
                "ms": round(report.duration * 1000, 1),
                "error": error_text,
                "errorKind": error_kind,
                "expects": expects,
                "visibilityOnly": visibility_only,
                "traffic": traffic_dict,
            }
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Persist recorded baseline rows to `REDCHECK_RESULTS` (default `output/baseline.json`)."""
    if not _is_baseline_mode():
        return

    results_path = Path(os.environ.get("REDCHECK_RESULTS", "output/baseline.json"))
    _ensure_output_gitignore(results_path.parent)

    existing_rows: list[dict[str, Any]] = []
    if os.environ.get("REDCHECK_APPEND") == "1" and results_path.exists():
        try:
            data = json.loads(results_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rows"), list):
                existing_rows = data["rows"]
            elif isinstance(data, list):
                existing_rows = data
        except Exception:
            existing_rows = []

    all_rows = existing_rows + _SESSION_ROWS
    repeats = max((r.get("repeat", 0) for r in all_rows), default=0) + 1
    payload = {
        "repeats": repeats,
        "rows": all_rows,
    }
    results_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
