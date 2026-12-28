"""Canonical test-grade definitions and ordering helpers (1:1 port of lib/grades.js)."""

from __future__ import annotations

from typing import Any

GRADES: list[dict[str, Any]] = [
    {
        "id": "decorative",
        "label": "Decorative",
        "rank": 0,
        "color": "red",
        "description": "Stays green when the app is broken.",
        "fixable": True,
    },
    {
        "id": "weak",
        "label": "Weak",
        "rank": 1,
        "color": "orange",
        "description": "Notices outage, misses wrong data or failed write.",
        "fixable": True,
    },
    {
        "id": "no data check",
        "label": "No Data Check",
        "rank": 2,
        "color": "amber",
        "description": "Fails on outage, no assertion tied to server data.",
        "fixable": True,
    },
    {
        "id": "unproven",
        "label": "Unproven",
        "rank": 3,
        "color": "yellow",
        "description": "Needs data, nothing more could be proved.",
        "fixable": True,
    },
    {
        "id": "not measurable",
        "label": "Not Measurable",
        "rank": 4,
        "color": "gray",
        "description": "Failed/flaked in baseline, no API calls, or broken setup.",
        "fixable": False,
    },
    {
        "id": "request check",
        "label": "Request Check",
        "rank": 5,
        "color": "blue",
        "description": "Checks outgoing request body in an untestable way.",
        "fixable": False,
    },
    {
        "id": "write-gated",
        "label": "Write-Gated",
        "rank": 6,
        "color": "teal",
        "description": "Stopped on its own failed write via timeout, not assertion.",
        "fixable": False,
    },
    {
        "id": "strong",
        "label": "Strong",
        "rank": 7,
        "color": "green",
        "description": "An assertion failed when the data was wrong.",
        "fixable": False,
    },
]

GRADE_BY_ID: dict[str, dict[str, Any]] = {g["id"]: g for g in GRADES}


def grade_info(grade_id: str) -> dict[str, Any]:
    """Return the metadata dict for `grade_id`, raising ValueError if unknown."""
    if grade_id not in GRADE_BY_ID:
        raise ValueError(f"Unknown grade: {grade_id!r}")
    return GRADE_BY_ID[grade_id]


def grade_rank(grade_id: str) -> int:
    """Return the numeric rank (0..7) for `grade_id`."""
    return int(grade_info(grade_id)["rank"])


def is_fixable(grade_id: str) -> bool:
    """Return True if `grade_id` represents a fixable test weakness."""
    return bool(grade_info(grade_id)["fixable"])


def compare_grades(a: str, b: str) -> int:
    """Compare two grades by rank (-1 if a < b, 0 if equal, 1 if a > b)."""
    ra = grade_rank(a)
    rb = grade_rank(b)
    if ra < rb:
        return -1
    if ra > rb:
        return 1
    return 0
