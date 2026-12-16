"""Shared paths and foreground command execution for repository scripts."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def python() -> str:
    """Prefer the workspace interpreter, falling back to the current interpreter."""
    for relative in (".venv/Scripts/python.exe", ".venv/bin/python"):
        candidate = ROOT / relative
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def node_packages(root: Path = ROOT) -> list[Path]:
    """Every npm package in the template, ui-kit first: ``packages/ui-kit`` and each ``apps/*`` with a package.json.

    Deleting an app's folder removes it from setup and CI; no script needs editing.
    """
    found = [root / "packages/ui-kit"] if (root / "packages/ui-kit/package.json").is_file() else []
    apps = root / "apps"
    if apps.is_dir():
        found += sorted(folder for folder in apps.iterdir() if (folder / "package.json").is_file())
    return found


def run(command: list[str], cwd: Path = ROOT, dry_run: bool = False) -> int:
    """Run an argument vector without a shell, preserving failures and interrupts."""
    print(f"[{cwd}] {subprocess.list2cmdline(command)}", flush=True, file=sys.stderr)
    if dry_run:
        return 0
    executable = shutil.which(command[0])
    if not executable:
        print(f"Missing executable: {command[0]}", file=sys.stderr)
        return 127
    try:
        return subprocess.run([executable, *command[1:]], cwd=cwd, check=False).returncode
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        print(f"Could not launch {command[0]}: {exc}", file=sys.stderr)
        return 1


def run_steps(steps: list[tuple[list[str], Path]], dry_run: bool = False) -> int:
    """Execute dependent steps in order, stopping at the first failure."""
    for command, cwd in steps:
        code = run(command, cwd, dry_run)
        if code:
            return code
    return 0
