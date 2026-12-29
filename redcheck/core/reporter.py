"""HTML, JSON, and Markdown report generation (Step 8: reporter.py)."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from redcheck.core.grades import GRADES

CANONICAL_KPI_ORDER: list[str] = [
    "not measurable",
    "decorative",
    "strong",
    "write-gated",
    "weak",
    "unproven",
    "no data check",
    "request check",
]

GRADE_COLORS: dict[str, str] = {
    "decorative": "#ff4d2e",
    "weak": "#fb923c",
    "no data check": "#f59e0b",
    "unproven": "#fbbf24",
    "not measurable": "#9ca3af",
    "request check": "#f97316",
    "write-gated": "#fdba74",
    "strong": "#10b981",
}


def _build_report_payload(
    baseline: dict[str, Any],
    grades: dict[str, Any],
    analysis: dict[str, Any],
) -> dict[str, Any]:
    ev_tests: dict[str, dict[str, Any]] = (analysis.get("evidence") or {}).get("tests", {})
    sugg_by_key: dict[str, dict[str, Any]] = {
        s["key"]: s for s in analysis.get("suggestions", [])
    }

    merged_tests: list[dict[str, Any]] = []
    for t in grades.get("tests", []):
        key = t["key"]
        ev = ev_tests.get(key, {})
        sugg = sugg_by_key.get(key)
        merged_tests.append(
            {
                **t,
                "endpoints": [
                    ep.get("key") for ep in ev.get("endpoints", []) if ep.get("key")
                ],
                "survived": ev.get("survived", []),
                "suggestion": sugg,
            }
        )

    breaks = list(analysis.get("breaks", []))
    stale_mocks = list(analysis.get("staleMocks", []))
    g_summary = grades.get("summary", {})

    return {
        "version": 1,
        "baselineRepeats": baseline.get("repeats", 0),
        "summary": {
            "totalTests": g_summary.get("totalTests", len(merged_tests)),
            "fixableCount": g_summary.get("fixableCount", 0),
            "gradeCounts": g_summary.get("gradeCounts", {}),
            "breaksCount": len(breaks),
            "staleMocksCount": len(stale_mocks),
        },
        "tests": merged_tests,
        "breaks": breaks,
        "staleMocks": stale_mocks,
    }


def _render_markdown(report: dict[str, Any]) -> str:
    summary = report.get("summary", {})
    lines: list[str] = [
        "# RedCheck Report",
        "",
        f"- **Total tests:** {summary.get('totalTests', 0)}",
        f"- **Fixable:** {summary.get('fixableCount', 0)}",
        f"- **Page breaks:** {summary.get('breaksCount', 0)}",
        f"- **Stale mocks:** {summary.get('staleMocksCount', 0)}",
        "",
        "| Grade | Test | Why |",
        "| --- | --- | --- |",
    ]
    for t in report.get("tests", []):
        why = str(t.get("why", "")).replace("|", "\\|")
        lines.append(f"| `{t['grade']}` | `{t['title']}` | {why} |")

    lines.extend(["", "## PAGES THAT BREAK WHEN AN API CALL FAILS", ""])
    breaks = report.get("breaks", [])
    if not breaks:
        lines.append("_None detected._")
    else:
        for b in breaks:
            lines.append(f"- **{b['title']}** (`{b['op']}`): {b['summary']}")

    lines.extend(["", "## STALE MOCKS", ""])
    stale = report.get("staleMocks", [])
    if not stale:
        lines.append("_None detected._")
    else:
        for m in stale:
            lines.append(
                f"- `{m['endpoint']}` — missing: `{m['missingKeys']}`, "
                f"extra: `{m['extraKeys']}`, mismatches: `{m['typeMismatches']}`"
            )

    suggestions = [t["suggestion"] for t in report.get("tests", []) if t.get("suggestion")]
    lines.extend(["", "## Fix Suggestions", ""])
    if not suggestions:
        lines.append("_No fix suggestions needed._")
    else:
        for s in suggestions:
            lines.append(f"### `{s['title']}` ({s['grade']})")
            lines.append(f"`{s['file']}:{s['line']}`")
            lines.append("")
            lines.append("```diff")
            lines.append(s["diff"])
            lines.append("```")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _render_diff_html(diff_text: str) -> str:
    rendered: list[str] = []
    for raw_line in diff_text.splitlines():
        esc = html.escape(raw_line)
        if raw_line.startswith("+"):
            rendered.append(f'<div class="diff-add">{esc}</div>')
        elif raw_line.startswith("-"):
            rendered.append(f'<div class="diff-del">{esc}</div>')
        else:
            rendered.append(f'<div class="diff-ctx">{esc}</div>')
    return "".join(rendered)


def _render_html(report: dict[str, Any]) -> str:
    grade_meta = {g["id"]: g for g in GRADES}
    counts = report.get("summary", {}).get("gradeCounts", {})

    kpi_cards_html: list[str] = []
    for gid in CANONICAL_KPI_ORDER:
        meta = grade_meta[gid]
        cnt = int(counts.get(gid, 0))
        color = GRADE_COLORS.get(gid, "#94a3b8")
        kpi_cards_html.append(
            f'<button type="button" class="kpi-card" data-grade="{html.escape(gid)}" '
            f'style="--grade-color: {color}">'
            f'<span class="kpi-count">{cnt}</span>'
            f'<span class="kpi-label">{html.escape(meta["label"])}</span>'
            f"</button>"
        )

    rows_html: list[str] = []
    for t in report.get("tests", []):
        gid = t["grade"]
        color = GRADE_COLORS.get(gid, "#94a3b8")
        k = t.get("kills", {})
        deciding = t.get("deciding_run")
        new_errs = t.get("newPageErrors", [])
        sugg = t.get("suggestion")

        details_parts: list[str] = [
            f'<div class="detail-meta">File: <code>{html.escape(str(t.get("file", "")))}:{t.get("line", 0)}</code> · '
            f'Kills: <code>{k.get("killed", 0)}/{k.get("total", 0)}</code> (survived {k.get("survived", 0)}, lost {k.get("lost", 0)})</div>'
        ]
        if deciding:
            details_parts.append(
                f'<div class="detail-block"><strong>Deciding run:</strong> '
                f'<code>{html.escape(json.dumps(deciding))}</code></div>'
            )
        if new_errs:
            err_items = "".join(f"<li><code>{html.escape(e)}</code></li>" for e in new_errs)
            details_parts.append(
                f'<div class="detail-block"><strong>New page errors:</strong><ul>{err_items}</ul></div>'
            )
        if sugg and sugg.get("diff"):
            details_parts.append(
                f'<div class="detail-block"><strong>Suggested fix:</strong>'
                f'<pre class="diff-box">{_render_diff_html(sugg["diff"])}</pre></div>'
            )

        rows_html.append(
            f'<tr class="test-row" data-grade="{html.escape(gid)}" '
            f'data-search="{html.escape((t["title"] + " " + t.get("why", "")).lower())}">'
            f'<td><span class="badge" style="--grade-color: {color}">{html.escape(gid)}</span></td>'
            f'<td><details><summary><code>{html.escape(t["title"])}</code></summary>'
            f'<div class="details-body">{"".join(details_parts)}</div></details></td>'
            f'<td>{html.escape(str(t.get("why", "")))}</td>'
            f"</tr>"
        )

    breaks = report.get("breaks", [])
    breaks_html = (
        "<ul>"
        + "".join(
            f"<li><code>{html.escape(b['title'])}</code> (<code>{html.escape(str(b.get('op')))}</code>): "
            f"{html.escape(str(b.get('summary', '')))}</li>"
            for b in breaks
        )
        + "</ul>"
        if breaks
        else '<p class="muted">None detected.</p>'
    )

    stale = report.get("staleMocks", [])
    stale_html = (
        "<ul>"
        + "".join(
            f"<li><code>{html.escape(m['endpoint'])}</code> — missing={html.escape(str(m['missingKeys']))} "
            f"extra={html.escape(str(m['extraKeys']))}</li>"
            for m in stale
        )
        + "</ul>"
        if stale
        else '<p class="muted">None detected.</p>'
    )

    total = report.get("summary", {}).get("totalTests", 0)
    fixable = report.get("summary", {}).get("fixableCount", 0)

    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>RedCheck Report</title>
    <style>
      :root {{
        color-scheme: dark;
        --bg: #0d0f12;
        --bg-elevated: #14171c;
        --glass: rgba(20, 23, 28, 0.78);
        --border: rgba(255, 255, 255, 0.1);
        --accent: #ff6b00;
        --accent-soft: #f97316;
        --text: #ffffff;
        --text-body: #e5e7eb;
        --muted: #9ca3af;
      }}
      * {{ box-sizing: border-box; }}
      body {{
        margin: 0;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        background:
          radial-gradient(circle at top right, rgba(255, 107, 0, 0.14), transparent 45%),
          linear-gradient(180deg, var(--bg-elevated) 0%, var(--bg) 100%);
        color: var(--text-body);
        min-height: 100vh;
        padding: 32px 24px 64px;
      }}
      .container {{ max-width: 1100px; margin: 0 auto; }}
      header {{
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        flex-wrap: wrap;
        gap: 12px;
        margin-bottom: 24px;
        padding-bottom: 14px;
        border-bottom: 1px solid rgba(255, 107, 0, 0.28);
      }}
      h1 {{ margin: 0; font-size: 1.65rem; letter-spacing: -0.02em; color: var(--text); }}
      h1::after {{
        content: "";
        display: inline-block;
        width: 8px;
        height: 8px;
        margin-left: 8px;
        border-radius: 999px;
        background: var(--accent);
        vertical-align: middle;
      }}
      .subtitle {{ color: var(--muted); font-size: 0.92rem; }}
      .kpi-grid {{
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
        gap: 10px;
        margin-bottom: 20px;
      }}
      .kpi-card {{
        background: var(--glass);
        backdrop-filter: blur(12px);
        border: 1px solid var(--border);
        border-top: 3px solid var(--grade-color);
        border-radius: 10px;
        padding: 12px 10px;
        color: var(--text);
        text-align: left;
        cursor: pointer;
        display: flex;
        flex-direction: column;
        gap: 4px;
        transition: transform 0.12s ease, border-color 0.12s ease, box-shadow 0.12s ease;
      }}
      .kpi-card:hover {{
        transform: translateY(-1px);
        border-color: rgba(255, 107, 0, 0.5);
      }}
      .kpi-card.active {{
        outline: 2px solid var(--accent);
        border-color: var(--accent);
        box-shadow: 0 0 0 3px rgba(255, 107, 0, 0.2);
      }}
      .kpi-count {{ font-size: 1.4rem; font-weight: 700; color: var(--text); }}
      .kpi-label {{ font-size: 0.78rem; color: var(--muted); }}
      .toolbar {{ display: flex; gap: 10px; margin-bottom: 16px; }}
      #search {{
        flex: 1;
        padding: 10px 14px;
        border-radius: 10px;
        border: 1px solid var(--border);
        background: var(--glass);
        color: var(--text);
        font-size: 0.95rem;
        outline: none;
        transition: border-color 0.15s ease, box-shadow 0.15s ease;
      }}
      #search::placeholder {{ color: var(--muted); }}
      #search:focus {{
        border-color: var(--accent);
        box-shadow: 0 0 0 3px rgba(255, 107, 0, 0.22);
      }}
      #clear-filter {{
        padding: 10px 16px;
        border-radius: 10px;
        border: 1px solid rgba(255, 107, 0, 0.45);
        background: rgba(255, 107, 0, 0.12);
        color: var(--text);
        font-weight: 600;
        cursor: pointer;
        transition: background 0.15s ease, border-color 0.15s ease;
      }}
      #clear-filter:hover {{
        background: var(--accent);
        border-color: var(--accent);
      }}
      .panel {{
        background: var(--glass);
        backdrop-filter: blur(12px);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 16px;
        margin-bottom: 20px;
        overflow-x: auto;
      }}
      table {{ width: 100%; border-collapse: collapse; }}
      th {{
        text-align: left;
        font-size: 0.78rem;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: var(--accent-soft);
        padding: 10px 12px;
        border-bottom: 1px solid rgba(255, 107, 0, 0.25);
      }}
      td {{ padding: 12px; border-bottom: 1px solid var(--border); vertical-align: top; font-size: 0.92rem; color: var(--text-body); }}
      .badge {{
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        color: var(--text);
        background: color-mix(in srgb, var(--grade-color) 24%, #14171c);
        border: 1px solid var(--grade-color);
        white-space: nowrap;
      }}
      summary {{ cursor: pointer; color: var(--text); }}
      summary:hover {{ color: var(--accent-soft); }}
      .details-body {{ margin-top: 10px; font-size: 0.85rem; color: var(--muted); }}
      .detail-meta {{ margin-bottom: 8px; }}
      .detail-block {{ margin-top: 8px; color: var(--text-body); }}
      .diff-box {{
        margin: 6px 0 0;
        padding: 10px 12px;
        border-radius: 8px;
        background: #0a0c0f;
        border: 1px solid rgba(255, 107, 0, 0.22);
        overflow-x: auto;
        font-size: 0.82rem;
      }}
      .diff-add {{ color: #4ade80; }}
      .diff-del {{ color: #ff6b6b; }}
      .diff-ctx {{ color: var(--muted); }}
      h2 {{ margin: 0 0 10px; font-size: 1rem; letter-spacing: 0.03em; color: var(--accent-soft); }}
      .muted {{ color: var(--muted); margin: 0; }}
    </style>
  </head>
  <body>
    <div class="container">
      <header>
        <h1>RedCheck Mutation Report</h1>
        <span class="subtitle">{total} tests · {fixable} fixable</span>
      </header>

      <div class="kpi-grid">
        {"".join(kpi_cards_html)}
      </div>

      <div class="toolbar">
        <input id="search" type="search" placeholder="Filter tests by name or reason..." />
        <button id="clear-filter" type="button">Clear</button>
      </div>

      <div class="panel">
        <table>
          <thead>
            <tr><th>Grade</th><th>Test</th><th>Why</th></tr>
          </thead>
          <tbody>
            {"".join(rows_html)}
          </tbody>
        </table>
      </div>

      <div class="panel">
        <h2>PAGES THAT BREAK WHEN AN API CALL FAILS</h2>
        {breaks_html}
      </div>

      <div class="panel">
        <h2>STALE MOCKS</h2>
        {stale_html}
      </div>
    </div>

    <script>
      const cards = Array.from(document.querySelectorAll(".kpi-card"));
      const rows = Array.from(document.querySelectorAll(".test-row"));
      const searchInput = document.getElementById("search");
      const clearBtn = document.getElementById("clear-filter");
      let activeGrade = null;

      function applyFilters() {{
        const q = searchInput.value.trim().toLowerCase();
        for (const row of rows) {{
          const gradeMatch = !activeGrade || row.dataset.grade === activeGrade;
          const textMatch = !q || row.dataset.search.includes(q);
          row.style.display = gradeMatch && textMatch ? "" : "none";
        }}
      }}

      for (const card of cards) {{
        card.addEventListener("click", () => {{
          const g = card.dataset.grade;
          activeGrade = activeGrade === g ? null : g;
          for (const c of cards) c.classList.toggle("active", c.dataset.grade === activeGrade);
          applyFilters();
        }});
      }}

      searchInput.addEventListener("input", applyFilters);
      clearBtn.addEventListener("click", () => {{
        activeGrade = null;
        searchInput.value = "";
        for (const c of cards) c.classList.remove("active");
        applyFilters();
      }});
    </script>
  </body>
</html>
"""


def generate_reports(
    baseline_path: str = "output/baseline.json",
    grades_path: str = "output/grades.json",
    analysis_path: str = "output/analysis.json",
    out_dir: str = "output",
) -> dict[str, Any]:
    """Generate `report.json`, `report.md`, and `report.html` inside `out_dir`."""
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    grades = json.loads(Path(grades_path).read_text(encoding="utf-8"))
    analysis = json.loads(Path(analysis_path).read_text(encoding="utf-8"))

    report = _build_report_payload(baseline, grades, analysis)

    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    json_file = out_path / "report.json"
    md_file = out_path / "report.md"
    html_file = out_path / "report.html"

    json_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_file.write_text(_render_markdown(report), encoding="utf-8")
    html_file.write_text(_render_html(report), encoding="utf-8")

    print(f"Generated {json_file}, {md_file}, and {html_file}")
    return report


if __name__ == "__main__":
    generate_reports()
