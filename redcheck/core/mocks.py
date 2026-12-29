"""Stale-mock detection comparing recorded mocks against real API shapes (Step 7: mocks.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from redcheck.core.shared import shape_of


def _leaf_map(shape: dict[str, Any]) -> dict[tuple[str | int, ...], str]:
    out: dict[tuple[str | int, ...], str] = {}
    for leaf in shape.get("leaves", []):
        path = tuple("*" if isinstance(p, int) else p for p in leaf.get("path", []))
        out[path] = str(leaf.get("type", "unknown"))
    return out


def detect_stale_mocks(
    baseline_path: str = "output/baseline.json",
    faults_path: str = "output/faults.json",
    mocks: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Compare mocked responses against real baseline API response shapes."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    faults = json.loads(Path(faults_path).read_text(encoding="utf-8"))

    real_shapes: dict[str, dict[str, Any]] = {}
    recorded_mocks: dict[str, Any] = dict(mocks or {})

    for row in baseline.get("rows", []):
        traffic = row.get("traffic") or {}
        for ep in traffic.get("endpoints", []):
            if ep.get("shape") is not None and ep["key"] not in real_shapes:
                real_shapes[ep["key"]] = ep["shape"]
        for ep_key, mock_body in (traffic.get("mocks") or {}).items():
            recorded_mocks.setdefault(ep_key, mock_body)

    for row in faults.get("rows", []):
        for ep_key, mock_body in (row.get("mocks") or {}).items():
            recorded_mocks.setdefault(ep_key, mock_body)

    stale: list[dict[str, Any]] = []
    for ep_key, mock_body in recorded_mocks.items():
        real_shape = real_shapes.get(ep_key)
        if real_shape is None:
            continue

        mock_shape = (
            mock_body
            if isinstance(mock_body, dict) and "leaves" in mock_body and "arrays" in mock_body
            else shape_of(mock_body)
        )

        real_leaves = _leaf_map(real_shape)
        mock_leaves = _leaf_map(mock_shape)

        missing = [".".join(map(str, p)) for p in real_leaves if p not in mock_leaves]
        extra = [".".join(map(str, p)) for p in mock_leaves if p not in real_leaves]
        type_mismatches = [
            {
                "path": ".".join(map(str, p)),
                "realType": real_leaves[p],
                "mockType": mock_leaves[p],
            }
            for p in real_leaves
            if p in mock_leaves and real_leaves[p] != mock_leaves[p]
        ]

        if missing or extra or type_mismatches:
            stale.append(
                {
                    "endpoint": ep_key,
                    "missingKeys": missing,
                    "extraKeys": extra,
                    "typeMismatches": type_mismatches,
                }
            )

    return stale
