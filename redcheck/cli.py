"""Unified RedCheck CLI (`python3 -m redcheck.cli`)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from redcheck.capture.baseline import run_baseline
from redcheck.changed import get_changed_test_files
from redcheck.core.grader import grade_all, print_grades_table
from redcheck.core.reporter import generate_reports
from redcheck.core.suggest import run_analysis
from redcheck.core.summary import write_step_summary
from redcheck.faults.confirm import confirm_faults
from redcheck.faults.lost import retry_lost_runs
from redcheck.faults.planner import write_plan
from redcheck.faults.runner import run_faults
from redcheck.saved import compare_grades, save_grades
from redcheck.webhook import send_uipath_webhook


def _cmd_run(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    target = args.target

    if args.changed:
        changed_files = get_changed_test_files(args.base_ref)
        if not changed_files:
            print("No changed test files found.")
            return 0
        target = changed_files[0]
        print(f"Running on changed test file: {target}")

    run_baseline(test_path=target, out_dir=str(out_dir), repeats=args.repeats)
    write_plan(
        baseline_path=str(out_dir / "baseline.json"),
        plan_path=str(out_dir / "plan.json"),
        max_targeted=args.max_targeted,
    )
    run_faults(
        test_path=target,
        plan_path=str(out_dir / "plan.json"),
        out_path=str(out_dir / "faults.json"),
    )
    retry_lost_runs(
        faults_path=str(out_dir / "faults.json"),
        plan_path=str(out_dir / "plan.json"),
    )
    if not args.skip_confirm:
        confirm_faults(
            faults_path=str(out_dir / "faults.json"),
            plan_path=str(out_dir / "plan.json"),
        )
    graded = grade_all(
        baseline_path=str(out_dir / "baseline.json"),
        plan_path=str(out_dir / "plan.json"),
        faults_path=str(out_dir / "faults.json"),
        out_path=str(out_dir / "grades.json"),
    )
    print_grades_table(graded)
    run_analysis(
        baseline_path=str(out_dir / "baseline.json"),
        faults_path=str(out_dir / "faults.json"),
        grades_path=str(out_dir / "grades.json"),
        out_path=str(out_dir / "analysis.json"),
    )
    generate_reports(
        baseline_path=str(out_dir / "baseline.json"),
        grades_path=str(out_dir / "grades.json"),
        analysis_path=str(out_dir / "analysis.json"),
        out_dir=str(out_dir),
    )
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        write_step_summary(str(out_dir / "report.json"))

    if args.fail_on:
        fail_tokens = {tok.strip().lower() for tok in args.fail_on.split(",") if tok.strip()}
        cmp_res = compare_grades(
            report_path=str(out_dir / "report.json"),
            saved_path=args.saved_path,
        )
        should_fail = False
        if "weaker" in fail_tokens and cmp_res["weaker"]:
            print(f"Failing due to weaker tests: {[w['title'] for w in cmp_res['weaker']]}")
            should_fail = True
        if "decorative" in fail_tokens and cmp_res["decorative"]:
            print(
                f"Failing due to decorative tests: {[d['title'] for d in cmp_res['decorative']]}"
            )
            should_fail = True
        if should_fail:
            return 1
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="redcheck", description="RedCheck mutation-testing CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run full RedCheck pipeline")
    p_run.add_argument("target", nargs="?", default="demo/test_cart.py", help="Pytest test path")
    p_run.add_argument("--out-dir", default="output", help="Output directory")
    p_run.add_argument("--repeats", type=int, default=2, help="Baseline repeat count")
    p_run.add_argument("--max-targeted", type=int, default=3, help="Max targeted faults per test")
    p_run.add_argument("--changed", action="store_true", help="Only run git-changed test files")
    p_run.add_argument("--base-ref", default="HEAD~1", help="Git ref for --changed")
    p_run.add_argument(
        "--fail-on",
        default="",
        help="Comma-separated failure gates (e.g. weaker,decorative)",
    )
    p_run.add_argument("--saved-path", default="redcheck-grades.json", help="Saved grades snapshot")
    p_run.add_argument("--skip-confirm", action="store_true", help="Skip second-look confirmation")

    p_save = sub.add_parser("save", help="Save current test grades to redcheck-grades.json")
    p_save.add_argument("--report", default="output/report.json", help="Path to report.json")
    p_save.add_argument("--out", default="redcheck-grades.json", help="Snapshot output path")

    p_hook = sub.add_parser("webhook", help="Send or dry-run UiPath Maestro webhook")
    p_hook.add_argument("--report", default="output/report.json", help="Path to report.json")
    p_hook.add_argument("--url", default=None, help="Webhook URL (defaults to UIPATH_WEBHOOK_URL)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "run":
        return _cmd_run(args)
    if args.command == "save":
        save_grades(report_path=args.report, out_path=args.out)
        return 0
    if args.command == "webhook":
        send_uipath_webhook(report_path=args.report, webhook_url=args.url)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
