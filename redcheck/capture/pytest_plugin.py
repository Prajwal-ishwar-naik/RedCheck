"""Pytest plugin for RedCheck baseline and fault modes (`-p redcheck.capture.pytest_plugin`)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest

from redcheck.capture.baseline import STATIC_EXTENSIONS, TestTrafficRecorder, _ensure_output_gitignore
from redcheck.capture.expect_wrap import (
    ExpectRecorder,
    install_expect_hook,
    uninstall_expect_hook,
)
from redcheck.faults.runner import apply_fault_to_json
from redcheck.core.shared import endpoint_key, is_auth_url, is_telemetry_url

_SESSION_ROWS: list[dict[str, Any]] = []
_CACHED_PLAN: dict[str, Any] | None = None


def _mode() -> str:
    return os.environ.get("REDCHECK_MODE", "")


def _is_baseline_mode() -> bool:
    return _mode() == "baseline"


def _is_fault_mode() -> bool:
    return _mode() == "fault"


def _load_plan() -> dict[str, Any]:
    global _CACHED_PLAN
    if _CACHED_PLAN is None:
        plan_path = Path(os.environ.get("REDCHECK_PLAN", "output/plan.json"))
        _CACHED_PLAN = json.loads(plan_path.read_text(encoding="utf-8"))
    return _CACHED_PLAN


def _test_key(item: pytest.Item) -> str:
    try:
        rel_file = os.path.relpath(str(item.fspath), os.getcwd())
    except ValueError:
        rel_file = str(item.fspath)
    return f"{rel_file}::{item.name}"


def _is_ignored_fault_request(url: str, resource_type: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return True
    if is_auth_url(url) or is_telemetry_url(url):
        return True
    path_lower = (parsed.path or "").lower()
    if any(path_lower.endswith(ext) for ext in STATIC_EXTENSIONS):
        return True
    if resource_type in ("document", "stylesheet", "image", "font", "script", "media"):
        return True
    return False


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
    global _CACHED_PLAN
    _SESSION_ROWS.clear()
    _CACHED_PLAN = None
    if not config.pluginmanager.hasplugin("playwright"):
        config.pluginmanager.register(_FallbackPlaywrightPlugin(), "redcheck_fallback_playwright")
    if _is_baseline_mode() or _is_fault_mode():
        from redcheck.capture.expect_wrap import _ensure_patched

        _ensure_patched()


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    """Mark that the test body actually began executing."""
    state: dict[str, Any] | None = getattr(item, "_redcheck_state", None)
    if state is not None:
        state["bodyStarted"] = True


@pytest.fixture(autouse=True)
def _redcheck_fixture(request: pytest.FixtureRequest) -> Any:
    """Attach baseline or fault-injection instrumentation to each Playwright test."""
    if _is_baseline_mode() and "page" in request.fixturenames:
        page = request.getfixturevalue("page")
        traffic_rec = TestTrafficRecorder()
        traffic_rec.attach(page, page.context)

        expect_rec = ExpectRecorder()
        install_expect_hook(expect_rec)

        state: dict[str, Any] = {
            "mode": "baseline",
            "traffic": traffic_rec,
            "expect": expect_rec,
            "page": page,
            "scanned": False,
            "bodyStarted": False,
        }
        setattr(request.node, "_redcheck_state", state)
        try:
            yield
        finally:
            if not state["scanned"]:
                traffic_rec.scan_page(page)
                state["scanned"] = True
            uninstall_expect_hook()
        return

    if _is_fault_mode():
        plan = _load_plan()
        repeat_idx = int(os.environ.get("REDCHECK_REPEAT", "0"))
        key = _test_key(request.node)
        entry = plan.get("tests", {}).get(key)
        fault_list = entry.get("faults", []) if isinstance(entry, dict) else (entry or [])
        if repeat_idx >= len(fault_list):
            pytest.skip("no fault scheduled for this repeat")

        fault = dict(fault_list[repeat_idx])
        expect_rec = ExpectRecorder()
        install_expect_hook(expect_rec)

        page_errors: list[str] = []
        fault_stats = {"applied": 0, "handlerErrors": 0}
        state = {
            "mode": "fault",
            "expect": expect_rec,
            "fault": fault,
            "faultStats": fault_stats,
            "pageErrors": page_errors,
            "bodyStarted": False,
        }
        setattr(request.node, "_redcheck_state", state)

        if "page" in request.fixturenames:
            page = request.getfixturevalue("page")
            state["page"] = page
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            def route_handler(route: Any) -> None:
                try:
                    req = route.request
                    url = req.url
                    method = (req.method or "GET").upper()
                    resource_type = getattr(req, "resource_type", "") or ""
                    if _is_ignored_fault_request(url, resource_type):
                        route.continue_()
                        return

                    op = fault.get("op")
                    req_key = endpoint_key(method, url)

                    if op == "blackout":
                        fault_stats["applied"] += 1
                        route.fulfill(
                            status=500,
                            content_type="application/json",
                            body=json.dumps({"error": "redcheck: simulated outage"}),
                        )
                        return

                    if op == "fail-write":
                        if req_key == fault.get("endpoint"):
                            fault_stats["applied"] += 1
                            route.fulfill(
                                status=int(fault.get("status", 500)),
                                content_type="application/json",
                                body=json.dumps({"error": "redcheck: simulated write failure"}),
                            )
                            return
                        route.continue_()
                        return

                    if op in ("change-value", "empty-list", "change-rows", "flip-booleans"):
                        if req_key == fault.get("endpoint"):
                            resp = route.fetch()
                            try:
                                body = resp.json()
                            except Exception:
                                route.fulfill(response=resp)
                                return
                            mutated, did_change = apply_fault_to_json(body, fault)
                            if did_change:
                                fault_stats["applied"] += 1
                                route.fulfill(
                                    status=resp.status,
                                    content_type="application/json",
                                    body=json.dumps(mutated),
                                )
                            else:
                                route.fulfill(response=resp)
                            return
                        route.continue_()
                        return

                    route.continue_()
                except Exception:
                    fault_stats["handlerErrors"] += 1
                    try:
                        route.continue_()
                    except Exception:
                        pass

            page.context.route("**/*", route_handler)

        try:
            yield
        finally:
            uninstall_expect_hook()
        return

    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Any:
    """Capture per-test status, timing, errorKind, expectations, and traffic/fault results."""
    outcome = yield
    if not (_is_baseline_mode() or _is_fault_mode()):
        return

    report = outcome.get_result()
    state: dict[str, Any] | None = getattr(item, "_redcheck_state", None)

    if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
        expect_rec: ExpectRecorder | None = state["expect"] if state else None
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

        try:
            rel_file = os.path.relpath(str(item.fspath), os.getcwd())
        except ValueError:
            rel_file = str(item.fspath)
        line_no = (item.location[1] + 1) if item.location and item.location[1] is not None else 0
        key = f"{rel_file}::{item.name}"

        if _is_baseline_mode():
            traffic_rec: TestTrafficRecorder | None = state["traffic"] if state else None
            if state is not None and not state["scanned"]:
                if report.outcome == "passed" and "page" in state:
                    try:
                        state["page"].wait_for_load_state("networkidle", timeout=500)
                    except Exception:
                        pass
                if traffic_rec is not None:
                    traffic_rec.scan_page(state["page"])
                state["scanned"] = True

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

            _SESSION_ROWS.append(
                {
                    "key": key,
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

        elif _is_fault_mode():
            if status == "skipped":
                return
            fault_info = dict(state["fault"]) if state and "fault" in state else {}
            stats = state["faultStats"] if state and "faultStats" in state else {}
            fault_info["applied"] = stats.get("applied", 0)
            fault_info["handlerErrors"] = stats.get("handlerErrors", 0)

            _SESSION_ROWS.append(
                {
                    "key": key,
                    "title": item.name,
                    "file": rel_file,
                    "line": line_no,
                    "repeat": int(os.environ.get("REDCHECK_REPEAT", "0")),
                    "status": status,
                    "ms": round(report.duration * 1000, 1),
                    "error": error_text,
                    "errorKind": error_kind,
                    "bodyStarted": bool(state.get("bodyStarted", False)) if state else False,
                    "pageErrors": list(state.get("pageErrors", [])) if state else [],
                    "fault": fault_info,
                }
            )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Persist recorded baseline or fault rows to `REDCHECK_RESULTS`."""
    if not (_is_baseline_mode() or _is_fault_mode()):
        return

    default_path = "output/faults.json" if _is_fault_mode() else "output/baseline.json"
    results_path = Path(os.environ.get("REDCHECK_RESULTS", default_path))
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
