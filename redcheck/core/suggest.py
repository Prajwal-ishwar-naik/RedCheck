"""Actionable assertion diff suggestions and Step 7 analysis runner (Step 7: suggest.py)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from redcheck.core.breaks import detect_breaks
from redcheck.core.evidence import collect_evidence
from redcheck.core.mocks import detect_stale_mocks


def _find_shown_match(shown: list[str], value: Any) -> str | None:
    if value is None:
        return None
    val_str = str(value).strip()
    num_str = (
        f"{value:.2f}"
        if isinstance(value, (int, float)) and not isinstance(value, bool)
        else None
    )
    for text in shown:
        if val_str == text or (num_str and num_str == text):
            return text
        if len(val_str) >= 2 and val_str.lower() in text.lower():
            return text
    return None


def _suggest_assertions_for_test(ev: dict[str, Any]) -> list[str]:
    endpoints: list[dict[str, Any]] = ev.get("endpoints", [])
    shown: list[str] = ev.get("shown", [])
    survived: list[dict[str, Any]] = ev.get("survived", [])
    expects: list[dict[str, Any]] = ev.get("expects", [])

    suggestions: list[str] = []

    # 1. Surviving persisting write failure (e.g., POST /api/checkout)
    for s in survived:
        if s.get("op") == "fail-write":
            suggestions.append(
                'expect(page.locator("#done")).to_have_text("Order placed")'
            )
            return suggestions

    # 2. Surviving change-value on list rows (e.g., unproven list item visibility check)
    for s in survived:
        path = s.get("path") or []
        if s.get("op") == "change-value" and "*" in path:
            ep = next((e for e in endpoints if e["key"] == s.get("endpoint")), None)
            if ep and ep.get("shape"):
                arrs = ep["shape"].get("arrays", [])
                if arrs:
                    arr_len = arrs[0].get("length", 0)
                    if not any(e.get("matcher") == "to_have_count" for e in expects):
                        suggestions.append(
                            f'expect(page.get_by_role("listitem")).to_have_count({arr_len})'
                        )
                leaves = ep["shape"].get("leaves", [])
                for leaf in leaves:
                    if any(isinstance(p, int) for p in leaf.get("path", [])):
                        matched = _find_shown_match(shown, leaf.get("value"))
                        sample = matched or str(leaf.get("value"))
                        suggestions.append(
                            f'expect(page.get_by_role("listitem").first).to_contain_text("{sample}")'
                        )
                        break
            if suggestions:
                return suggestions

    # 3. General server-backed value check from endpoint leaves & shown UI text
    for ep in endpoints:
        shape = ep.get("shape") or {}
        for leaf in shape.get("leaves", []):
            path = leaf.get("path", [])
            val = leaf.get("value")
            if not path or val is None:
                continue
            field_name = str(path[-1])
            matched = _find_shown_match(shown, val)
            if matched is not None:
                if isinstance(val, (int, float)) and not isinstance(val, bool) and f"{val:.2f}" == matched:
                    suggestions.append(
                        f'expect(page.locator("#{field_name}")).to_have_text("{matched}")'
                    )
                else:
                    suggestions.append(
                        f'expect(page.get_by_text("{matched}")).to_be_visible()'
                    )
                return suggestions

        for arr in shape.get("arrays", []):
            if int(arr.get("length", 0)) >= 1:
                suggestions.append(
                    f'expect(page.get_by_role("listitem")).to_have_count({arr["length"]})'
                )
                return suggestions

    return ['expect(page.get_by_role("main")).to_contain_text("...")']


def _read_last_test_line(file_path: str, start_line: int) -> str | None:
    p = Path(file_path)
    if not p.exists() or start_line <= 0:
        return None
    lines = p.read_text(encoding="utf-8").splitlines()
    last_body_line: str | None = None
    for line in lines[start_line:]:
        stripped = line.strip()
        if line and not line[0].isspace() and stripped.startswith("def "):
            break
        if stripped and not stripped.startswith("#"):
            last_body_line = line
    return last_body_line


def build_suggestions(evidence: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Generate `- / +` code diff suggestions for every fixable non-strong test."""
    if evidence is None:
        evidence = collect_evidence()

    suggestions: list[dict[str, Any]] = []
    for key, ev in evidence.get("tests", {}).items():
        if ev.get("grade") == "strong" or not ev.get("fixable"):
            continue

        add_lines = _suggest_assertions_for_test(ev)
        existing_expects = ev.get("expects", [])
        last_line = _read_last_test_line(ev.get("file", ""), int(ev.get("line", 0)))

        diff_lines: list[str] = []
        if ev.get("grade") == "decorative" and existing_expects and last_line:
            diff_lines.append(f"- {last_line.strip()}")
        elif last_line:
            diff_lines.append(f"  {last_line.strip()}")

        for line in add_lines:
            diff_lines.append(f"+ {line}")

        suggestions.append(
            {
                "key": key,
                "title": ev["title"],
                "file": ev["file"],
                "line": ev["line"],
                "grade": ev["grade"],
                "diff": "\n".join(diff_lines),
                "addAssertions": add_lines,
            }
        )

    return suggestions


def run_analysis(
    baseline_path: str = "output/baseline.json",
    faults_path: str = "output/faults.json",
    grades_path: str = "output/grades.json",
    out_path: str = "output/analysis.json",
) -> dict[str, Any]:
    """Run evidence extraction, fix suggestions, break detection, and stale-mock checks."""
    evidence = collect_evidence(baseline_path, faults_path, grades_path)
    suggestions = build_suggestions(evidence)
    breaks = detect_breaks(baseline_path, faults_path)
    stale_mocks = detect_stale_mocks(baseline_path, faults_path)

    analysis = {
        "evidence": evidence,
        "suggestions": suggestions,
        "breaks": breaks,
        "staleMocks": stale_mocks,
    }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(analysis, indent=2) + "\n", encoding="utf-8")
    return analysis


def print_analysis(analysis: dict[str, Any]) -> None:
    """Print readable fix suggestions, page breaks, and stale-mock warnings."""
    suggestions = analysis.get("suggestions", [])
    print(f"=== FIX SUGGESTIONS ({len(suggestions)} fixable tests) ===")
    for s in suggestions:
        print(f"\n[{s['grade']}] {s['title']} ({s['file']}:{s['line']})")
        print(s["diff"])

    breaks = analysis.get("breaks", [])
    print(f"\n=== PAGES THAT BREAK WHEN AN API CALL FAILS ({len(breaks)}) ===")
    if not breaks:
        print("None detected.")
    for b in breaks:
        print(f"- {b['title']} ({b['op']}): {b['summary']}")

    stale = analysis.get("staleMocks", [])
    print(f"\n=== STALE MOCKS ({len(stale)}) ===")
    if not stale:
        print("None detected.")
    for m in stale:
        print(f"- {m['endpoint']}: missing={m['missingKeys']} extra={m['extraKeys']} mismatches={m['typeMismatches']}")


if __name__ == "__main__":
    res = run_analysis()
    print_analysis(res)
