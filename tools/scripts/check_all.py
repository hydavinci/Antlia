"""Run Antlia's local validation suite.

This is intentionally small and dependency-light so CI and developers run the
same checks: Python unit tests, MCP server tests, dashboard regression tests,
and the central config schema validation.
"""

from __future__ import annotations

import subprocess
import sys
from shutil import which
from pathlib import Path
from typing import Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]


def run(name: str, command: Sequence[str], cwd: Path = REPO_ROOT) -> None:
    resolved = list(command)
    executable = which(resolved[0])
    if executable:
        resolved[0] = executable
    print(f"==> {name}", flush=True)
    subprocess.run(resolved, cwd=str(cwd), check=True)


def main() -> int:
    python = sys.executable
    run(
        "Python unit tests",
        [python, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
    )
    run(
        "Config schema",
        [
            python,
            "tools/scripts/validate_json.py",
            "--file",
            "tools/antlia-config.json",
            "--schema",
            "schemas/antlia-config.schema.json",
        ],
    )
    run("MCP server tests", ["npm", "test"], REPO_ROOT / "mcp-server")
    run("Dashboard tests", ["node", "--test", "dashboard/index.test.js"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
