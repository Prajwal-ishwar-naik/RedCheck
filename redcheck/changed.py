"""Git changed-test discovery helper (Step 9: changed.py)."""

from __future__ import annotations

import subprocess
from pathlib import Path


def _is_test_file(path_str: str) -> bool:
    p = Path(path_str)
    if p.suffix != ".py" or not p.exists():
        return False
    return p.name.startswith("test_") or p.name.endswith("_test.py")


def get_changed_test_files(base_ref: str = "HEAD~1") -> list[str]:
    """Return changed Python test file paths compared against `base_ref`."""
    changed: list[str] = []
    res = subprocess.run(
        ["git", "diff", "--name-only", base_ref],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0:
        changed.extend(line.strip() for line in res.stdout.splitlines() if line.strip())

    # Also include uncommitted/untracked test files in the working tree.
    status_res = subprocess.run(
        ["git", "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if status_res.returncode == 0:
        for line in status_res.stdout.splitlines():
            if len(line) >= 4:
                path_part = line[3:].strip().split(" -> ")[-1]
                if path_part:
                    changed.append(path_part)

    seen: set[str] = set()
    test_files: list[str] = []
    for path_str in changed:
        if path_str not in seen and _is_test_file(path_str):
            seen.add(path_str)
            test_files.append(path_str)
    return test_files
