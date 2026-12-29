"""Smart fault planner (1:1 port of mustfail's lib/plan.js)."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from redcheck.capture.expect_wrap import BOOL_MATCHERS, VISIBILITY_MATCHERS
from redcheck.core.shared import is_auth_url, is_persisting_write, is_telemetry_url


def link_strength(leaf_value: Any, asserted_items: list[dict[str, Any]]) -> float | None:
    """Score how strongly a response JSON leaf is linked to test assertions.

    Returns:
        0.0 for exact value match, 0.2 for substring/locator match,
        1.2 for visibility-only or negated match, or None if unlinked.
    """
    if leaf_value is None:
        return None
    val_str = str(leaf_value).strip()
    if not val_str:
        return None

    val_num_str: str | None = None
    if isinstance(leaf_value, (int, float)) and not isinstance(leaf_value, bool):
        val_num_str = f"{leaf_value:.2f}"

    best: float | None = None
    for item in asserted_items:
        matcher = str(item.get("matcher", ""))
        negated = bool(item.get("negated", False))
        expected = item.get("expected")
        loc = str(item.get("loc", "")).lower()

        score: float | None = None
        if expected is not None:
            exp_str = str(expected).strip()
            if val_str == exp_str or (val_num_str is not None and val_num_str == exp_str):
                score = 1.2 if negated else 0.0
            elif len(val_str) >= 2 and (
                val_str.lower() in exp_str.lower() or exp_str.lower() in val_str.lower()
            ):
                score = 1.2 if negated else 0.2
        elif len(val_str) >= 2 and val_str.lower() in loc:
            score = 1.2 if (matcher in VISIBILITY_MATCHERS or negated) else 0.2

        if score is not None and (best is None or score < best):
            best = score

    return best


def _wildcard_path(path: list[str | int]) -> list[str | int]:
    return ["*" if isinstance(part, int) else part for part in path]


def _fault_identity(fault: dict[str, Any]) -> tuple[Any, ...]:
    path = tuple(fault.get("path") or [])
    return (fault.get("op"), fault.get("endpoint"), path)


def _area_key(fault: dict[str, Any]) -> str:
    ep = str(fault.get("endpoint", ""))
    path = fault.get("path") or []
    top = str(path[0]) if path else ""
    return f"{ep}|{top}"


def pick_diverse(
    candidates: list[dict[str, Any]],
    max_targeted: int,
    mandatory: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Select up to `max_targeted` faults round-robin across `endpoint|topField` areas."""
    selected: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    for item in mandatory or []:
        if len(selected) >= max_targeted:
            break
        ident = _fault_identity(item["fault"])
        if ident not in seen:
            seen.add(ident)
            selected.append(item["fault"])

    if len(selected) >= max_targeted:
        return selected

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in candidates:
        ident = _fault_identity(item["fault"])
        if ident not in seen:
            buckets[_area_key(item["fault"])].append(item)

    area_order = list(buckets.keys())
    last_op: str | None = selected[-1]["op"] if selected else None

    while len(selected) < max_targeted and any(buckets.values()):
        progressed = False
        for area in area_order:
            if len(selected) >= max_targeted:
                break
            bucket = buckets[area]
            if not bucket:
                continue
            # Prefer a candidate whose op differs from the previous pick.
            pick_idx = 0
            for idx, cand in enumerate(bucket):
                if cand["fault"]["op"] != last_op:
                    pick_idx = idx
                    break
            chosen = bucket.pop(pick_idx)
            ident = _fault_identity(chosen["fault"])
            if ident not in seen:
                seen.add(ident)
                selected.append(chosen["fault"])
                last_op = chosen["fault"]["op"]
                progressed = True
        if not progressed:
            break

    return selected


def build_plan(baseline: dict[str, Any], max_targeted: int = 3) -> dict[str, Any]:
    """Build a targeted fault-injection plan from recorded baseline runs."""
    rows_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in baseline.get("rows", []):
        rows_by_key[row["key"]].append(row)

    excluded: dict[str, dict[str, Any]] = {}
    measurable: dict[str, dict[str, Any]] = {}
    ep_test_counts: Counter[str] = Counter()

    for key, rows in rows_by_key.items():
        first = rows[0]
        statuses = {r.get("status") for r in rows}
        if not rows or statuses != {"passed"}:
            excluded[key] = {
                "title": first.get("title", key),
                "file": first.get("file", ""),
                "line": first.get("line", 0),
                "reason": "unstable or failed in baseline",
            }
            continue

        traffic = first.get("traffic") or {}
        usable_eps = [
            ep
            for ep in traffic.get("endpoints", [])
            if not ep.get("auth")
            and not is_auth_url(ep.get("url", ""))
            and not ep.get("telemetry")
            and not is_telemetry_url(ep.get("url", ""))
        ]

        if not usable_eps:
            excluded[key] = {
                "title": first.get("title", key),
                "file": first.get("file", ""),
                "line": first.get("line", 0),
                "reason": "no API calls recorded",
            }
            continue

        for ep in usable_eps:
            ep_test_counts[ep["key"]] += 1

        measurable[key] = {
            "rows": rows,
            "first": first,
            "endpoints": usable_eps,
        }

    tests: dict[str, list[dict[str, Any]]] = {}
    info_map: dict[str, dict[str, Any]] = {}

    for key, entry in measurable.items():
        rows = entry["rows"]
        first = entry["first"]
        usable_eps = entry["endpoints"]

        expects: list[dict[str, Any]] = list(first.get("expects") or [])
        asserted: list[dict[str, Any]] = list(
            (first.get("traffic") or {}).get("asserted") or expects
        )
        visibility_only = bool(first.get("visibilityOnly", False))
        max_expect_ms = max((float(e.get("ms", 0)) for e in expects), default=0.0)
        baseline_ms = round(
            sum(float(r.get("ms", 0)) for r in rows) / max(len(rows), 1), 1
        )
        page_errors = list(
            dict.fromkeys(
                err
                for r in rows
                for err in (r.get("traffic") or {}).get("pageErrors", [])
            )
        )

        # Identify mainList: largest array with length >= 2 (preferring count-asserted lists).
        has_count_assert = any(e.get("matcher") == "to_have_count" for e in expects)
        main_list: dict[str, Any] | None = None
        for ep in usable_eps:
            shape = ep.get("shape") or {}
            for arr in shape.get("arrays", []):
                length = int(arr.get("length", 0))
                if length >= 2 and (main_list is None or length > main_list["length"]):
                    main_list = {
                        "endpoint": ep["key"],
                        "path": list(arr["path"]),
                        "length": length,
                    }

        candidates: list[dict[str, Any]] = []
        mandatory: list[dict[str, Any]] = []
        assertions_linked = 0
        seen_leaf_faults: set[tuple[str, tuple[str | int, ...]]] = set()
        strong_row_leaf = False

        for ep in usable_eps:
            ep_key = ep["key"]
            rarity = ep_test_counts[ep_key]
            shape = ep.get("shape") or {}

            # 1. change-value candidates on response leaves
            for leaf in shape.get("leaves", []):
                w_path = _wildcard_path(list(leaf["path"]))
                leaf_id = (ep_key, tuple(w_path))
                if leaf_id in seen_leaf_faults:
                    continue
                seen_leaf_faults.add(leaf_id)

                strength = link_strength(leaf.get("value"), asserted)
                if strength is not None:
                    assertions_linked += 1
                    score = strength
                    if (
                        main_list is not None
                        and ep_key == main_list["endpoint"]
                        and "*" in w_path
                        and strength < 0.5
                    ):
                        strong_row_leaf = True
                else:
                    score = 2.0

                candidates.append(
                    {
                        "score": score,
                        "rarity": rarity,
                        "fault": {
                            "op": "change-value",
                            "endpoint": ep_key,
                            "path": w_path,
                            "type": leaf.get("type", "string"),
                            "sameInRow": True,
                        },
                    }
                )

            # 2. empty-list candidates on non-empty arrays
            for arr in shape.get("arrays", []):
                if int(arr.get("length", 0)) < 1:
                    continue
                is_main = (
                    main_list is not None
                    and ep_key == main_list["endpoint"]
                    and list(arr["path"]) == main_list["path"]
                )
                score = 0.1 if (is_main and has_count_assert) else (0.5 if is_main else 1.5)
                candidates.append(
                    {
                        "score": score,
                        "rarity": rarity,
                        "fault": {
                            "op": "empty-list",
                            "endpoint": ep_key,
                            "path": list(arr["path"]),
                        },
                    }
                )

            # 3. fail-write candidates on persisting writes
            persisting = bool(
                ep.get("persisting")
                or is_persisting_write(
                    ep.get("method", "GET"), ep.get("url", ""), int(ep.get("status", 0))
                )
            )
            if persisting:
                fw_cand = {
                    "score": 0.1,
                    "rarity": rarity,
                    "fault": {
                        "op": "fail-write",
                        "endpoint": ep_key,
                        "status": 500,
                    },
                }
                candidates.append(fw_cand)
                mandatory.append(fw_cand)

        # 4. change-rows on mainList when no strong leaf link exists on its rows
        if main_list is not None and not strong_row_leaf:
            candidates.append(
                {
                    "score": 0.6,
                    "rarity": ep_test_counts[main_list["endpoint"]],
                    "fault": {
                        "op": "change-rows",
                        "endpoint": main_list["endpoint"],
                        "path": main_list["path"],
                    },
                }
            )

        # 5. flip-booleans if test uses boolean state matchers
        if any(e.get("matcher") in BOOL_MATCHERS for e in expects):
            bool_ep = next(
                (
                    ep
                    for ep in usable_eps
                    if any(
                        leaf.get("type") == "boolean"
                        for leaf in (ep.get("shape") or {}).get("leaves", [])
                    )
                ),
                usable_eps[0],
            )
            candidates.append(
                {
                    "score": 0.3,
                    "rarity": ep_test_counts[bool_ep["key"]],
                    "fault": {
                        "op": "flip-booleans",
                        "endpoint": bool_ep["key"],
                    },
                }
            )

        candidates.sort(key=lambda c: (c["score"], c["rarity"]))
        mandatory.sort(key=lambda c: (c["rarity"], c["score"]))
        mandatory_pick = mandatory[:1]

        targeted = pick_diverse(candidates, max_targeted, mandatory=mandatory_pick)
        tests[key] = [{"op": "blackout"}, *targeted]

        info_map[key] = {
            "title": first.get("title", key),
            "file": first.get("file", ""),
            "line": first.get("line", 0),
            "baselineMs": baseline_ms,
            "expects": expects,
            "maxExpectMs": max_expect_ms,
            "visibilityOnly": visibility_only,
            "assertionsLinked": assertions_linked,
            "mainList": main_list,
            "pageErrors": page_errors,
        }

    max_faults = max((len(faults) for faults in tests.values()), default=0)
    slowest_expect_ms = max(
        (float(info.get("maxExpectMs", 0)) for info in info_map.values()), default=0.0
    )

    return {
        "maxFaults": max_faults,
        "slowestExpectMs": slowest_expect_ms,
        "tests": tests,
        "excluded": excluded,
        "info": info_map,
    }


def write_plan(
    baseline_path: str = "output/baseline.json",
    plan_path: str = "output/plan.json",
    max_targeted: int = 3,
) -> dict[str, Any]:
    """Read `baseline_path`, build the fault plan, and write `plan_path`."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    plan = build_plan(baseline, max_targeted=max_targeted)

    out_file = Path(plan_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    total_faults = sum(len(faults) for faults in plan["tests"].values())
    print(
        f"Planned {total_faults} faults across {len(plan['tests'])} measurable tests "
        f"({len(plan['excluded'])} excluded) -> {out_file}"
    )
    return plan


if __name__ == "__main__":
    write_plan()
