"""Run Antlia's local validation suite.

This is intentionally small and dependency-light so CI and developers run the
same checks: Python unit tests, MCP server tests, dashboard regression tests,
and the central config schema validation.
"""

from __future__ import annotations

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from shutil import which
from pathlib import Path
from typing import Sequence, Tuple


REPO_ROOT = Path(__file__).resolve().parents[2]


def run(name: str, command: Sequence[str], cwd: Path = REPO_ROOT) -> None:
    resolved = list(command)
    executable = which(resolved[0])
    if executable:
        resolved[0] = executable
    print(f"==> {name}", flush=True)
    subprocess.run(resolved, cwd=str(cwd), check=True)


Check = Tuple[str, Sequence[str], Path]


def run_many(checks: Sequence[Check], run_func=run) -> None:
    if not checks:
        return
    max_workers = min(len(checks), 6)
    failures = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_name = {
            executor.submit(run_func, name, command, cwd): name
            for name, command, cwd in checks
        }
        for future in as_completed(future_to_name):
            try:
                future.result()
            except subprocess.CalledProcessError as e:
                failures.append(e)
            except Exception as e:
                failures.append(e)
    if failures:
        raise failures[0]


def maybe_run_plugin_validate(which_func=which, run_func=run, print_func=print) -> bool:
    if not which_func("claude"):
        print_func("==> Claude plugin validation (skipped; claude CLI not found)", flush=True)
        return False
    run_func("Claude plugin validation", ["claude", "plugin", "validate", "."])
    return True


def main() -> int:
    python = sys.executable
    checks = [
        (
            "Python unit tests",
            [python, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
            REPO_ROOT,
        ),
        (
            "Workflow contract lint",
            [python, "tools/scripts/lint_workflow_contracts.py"],
            REPO_ROOT,
        ),
        (
            "Config schema",
            [
                python,
                "tools/scripts/validate_json.py",
                "--file",
                "tools/antlia-config.json",
                "--schema",
                "schemas/antlia-config.schema.json",
            ],
            REPO_ROOT,
        ),
        ("MCP server tests", ["npm", "test"], REPO_ROOT / "mcp-server"),
        ("Dashboard tests", ["node", "--test", "dashboard/index.test.js"], REPO_ROOT),
    ]
    if which("claude"):
        checks.append(("Claude plugin validation", ["claude", "plugin", "validate", "."], REPO_ROOT))
    else:
        print("==> Claude plugin validation (skipped; claude CLI not found)", flush=True)
    run_many(checks)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
