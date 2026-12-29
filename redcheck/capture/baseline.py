"""Baseline 2x traffic recorder and runner (port of lib/fixture.js & lib/reporter.js)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from redcheck.core.shared import (
    endpoint_key,
    is_auth_url,
    is_persisting_write,
    is_telemetry_url,
    shape_of,
)

STATIC_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".css",
        ".js",
        ".mjs",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".webp",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".map",
    }
)


def _is_static_or_html(url: str, content_type: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return True
    path_lower = (parsed.path or "").lower()
    if any(path_lower.endswith(ext) for ext in STATIC_EXTENSIONS):
        return True
    ct_lower = content_type.lower()
    if "text/html" in ct_lower:
        return True
    return False


class TestTrafficRecorder:
    """Records API endpoints, shapes, page errors, and visible UI text for a single test."""

    def __init__(self) -> None:
        self._endpoints: dict[str, dict[str, Any]] = {}
        self.asserted: list[dict[str, Any]] = []
        self.shown: list[str] = []
        self.page_errors: list[str] = []

    def attach(self, page: Any, context: Any) -> None:
        """Attach Playwright response and pageerror listeners."""
        context.on("response", self._on_response)
        page.on("pageerror", self._on_page_error)

    def _on_page_error(self, err: Any) -> None:
        self.page_errors.append(str(err))

    def _on_response(self, response: Any) -> None:
        try:
            url: str = response.url
            if is_telemetry_url(url):
                return
            headers = response.headers or {}
            content_type = headers.get("content-type", "")
            if _is_static_or_html(url, content_type):
                return

            req = response.request
            method: str = (req.method or "GET").upper()
            status: int = int(response.status)
            key = endpoint_key(method, url)

            shape = None
            if "json" in content_type.lower():
                try:
                    body = response.json()
                    shape = shape_of(body)
                except Exception:
                    shape = None

            existing = self._endpoints.get(key)
            if existing is None:
                self._endpoints[key] = {
                    "key": key,
                    "method": method,
                    "url": url,
                    "status": status,
                    "count": 1,
                    "write": method in {"POST", "PUT", "PATCH", "DELETE"},
                    "auth": is_auth_url(url),
                    "telemetry": False,
                    "persisting": is_persisting_write(method, url, status),
                    "shape": shape,
                }
            else:
                existing["count"] += 1
                existing["status"] = status
                if shape is not None:
                    existing["shape"] = shape
        except Exception:
            return

    def scan_page(self, page: Any) -> None:
        """Capture visible text and input values currently rendered on the page."""
        try:
            items: list[str] = page.evaluate(
                """() => {
                    const out = [];
                    const text = (document.body && document.body.innerText) || "";
                    for (const line of text.split(/\\r?\\n/)) {
                        const trimmed = line.trim();
                        if (trimmed) out.push(trimmed);
                    }
                    for (const el of document.querySelectorAll("input, textarea, select")) {
                        if (el.value) out.push(String(el.value));
                    }
                    return out.slice(0, 100);
                }"""
            )
            self.shown = list(dict.fromkeys(items))
        except Exception:
            return

    def to_dict(self) -> dict[str, Any]:
        """Return the serialized traffic schema."""
        return {
            "endpoints": list(self._endpoints.values()),
            "asserted": list(self.asserted),
            "shown": list(self.shown),
            "pageErrors": list(self.page_errors),
        }


def _ensure_output_gitignore(out_path: Path) -> None:
    out_path.mkdir(parents=True, exist_ok=True)
    gitignore = out_path / ".gitignore"
    required = ["baseline.json", "plan.json", "faults.json"]
    existing_lines: list[str] = []
    if gitignore.exists():
        existing_lines = gitignore.read_text(encoding="utf-8").splitlines()
    updated = list(existing_lines)
    for entry in required:
        if entry not in updated:
            updated.append(entry)
    if updated != existing_lines or not gitignore.exists():
        gitignore.write_text("\n".join(updated) + "\n", encoding="utf-8")


def run_baseline(
    test_path: str = "demo/test_cart.py",
    out_dir: str = "output",
    repeats: int = 2,
) -> dict[str, Any]:
    """Run pytest `repeats` times in baseline mode and write `output/baseline.json`."""
    out_path = Path(out_dir)
    _ensure_output_gitignore(out_path)
    baseline_file = out_path / "baseline.json"
    if baseline_file.exists():
        baseline_file.unlink()

    for repeat_idx in range(repeats):
        env = os.environ.copy()
        env["REDCHECK_MODE"] = "baseline"
        env["REDCHECK_REPEAT"] = str(repeat_idx)
        env["REDCHECK_RESULTS"] = str(baseline_file)
        if repeat_idx > 0:
            env["REDCHECK_APPEND"] = "1"
        else:
            env.pop("REDCHECK_APPEND", None)

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            test_path,
            "-p",
            "redcheck.capture.pytest_plugin",
            "-q",
        ]
        subprocess.run(cmd, env=env, check=False)

    if baseline_file.exists():
        return json.loads(baseline_file.read_text(encoding="utf-8"))
    return {"repeats": repeats, "rows": []}
