"""UiPath Maestro webhook integration (Step 9: webhook.py)."""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any


def build_uipath_payload(report: dict[str, Any]) -> dict[str, Any]:
    """Filter ONLY `decorative`, `weak`, and `breaks` entries for UiPath Maestro."""
    tests = report.get("tests", [])
    decorative = [
        {
            "key": t["key"],
            "title": t["title"],
            "file": t.get("file"),
            "line": t.get("line"),
            "why": t.get("why"),
            "suggestion": (t.get("suggestion") or {}).get("diff"),
        }
        for t in tests
        if t.get("grade") == "decorative"
    ]
    weak = [
        {
            "key": t["key"],
            "title": t["title"],
            "file": t.get("file"),
            "line": t.get("line"),
            "why": t.get("why"),
            "suggestion": (t.get("suggestion") or {}).get("diff"),
        }
        for t in tests
        if t.get("grade") == "weak"
    ]
    breaks = list(report.get("breaks", []))
    return {
        "source": "redcheck",
        "summary": {
            "decorativeCount": len(decorative),
            "weakCount": len(weak),
            "breaksCount": len(breaks),
        },
        "decorative": decorative,
        "weak": weak,
        "breaks": breaks,
    }


def send_uipath_webhook(
    report_path: str = "output/report.json",
    webhook_url: str | None = None,
) -> dict[str, Any]:
    """POST filtered `decorative`/`weak`/`breaks` payload to UiPath Maestro or dry-run."""
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    payload = build_uipath_payload(report)
    target_url = webhook_url or os.environ.get("UIPATH_WEBHOOK_URL")

    if not target_url:
        print("UiPath webhook dry-run (no UIPATH_WEBHOOK_URL set):")
        print(json.dumps(payload, indent=2))
        return {"sent": False, "dryRun": True, "payload": payload}

    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        target_url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        status = int(resp.status)
    print(f"Sent UiPath webhook payload ({status}) -> {target_url}")
    return {"sent": True, "dryRun": False, "status": status, "payload": payload}
