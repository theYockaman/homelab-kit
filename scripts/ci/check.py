"""Run every repository check: bots, lint, contracts, content, Python tests and the Node packages."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, node_packages, python, run


def plan(root: Path, scripts_only: bool, node: bool, e2e: bool = False,
         postgres: bool = False) -> list[tuple[str, list[str], Path]]:
    """The checks to run, as (label, command, working directory). Independent: one failing does not stop the rest.

    ``e2e`` adds the Playwright suite in ``apps/web`` (it needs ``npm run e2e:install`` once). ``postgres`` runs the
    package and app tests a second time on Postgres (it needs ``HOMELAB_KIT_TEST_DATABASE_URL``; see ``homelab_kit/testing.py``).
    """
    py = python()
    if scripts_only:
        return [
            ("bots", [py, "scripts/bots.py", "validate"], root),
            ("lint", [py, "-m", "ruff", "check", "scripts"], root),
            ("contracts", [py, "scripts/check_python_contracts.py", "scripts"], root),
            ("tests", [py, "-m", "pytest", "scripts/tests", "-q", "-ra"], root),
        ]
    checks = [
        ("bots", [py, "scripts/bots.py", "validate"], root),
        ("lint", [py, "-m", "ruff", "check", "."], root),
        ("contracts", [py, "scripts/check_python_contracts.py"], root),
        ("content", [py, "-m", "homelab_kit.core.cli", "validate"], root),
        ("tests", [py, "-m", "pytest", "packages", "apps", "scripts/tests", "-q", "-ra"], root),
    ]
    if postgres:
        checks.append(("tests on postgres", [py, "-m", "pytest", "packages", "apps", "-q", "-ra", "--postgres"], root))
    if node:
        for folder in node_packages(root):
            name = folder.relative_to(root).as_posix()
            checks.append((f"{name} check", ["npm", "run", "check"], folder))
            if name == "apps/web":
                checks.append((f"{name} build", ["npm", "run", "build"], folder))
                if e2e:
                    checks.append((f"{name} e2e", ["npm", "run", "e2e"], folder))
    return checks


def main(argv: list[str] | None = None) -> int:
    """Run the selected checks, print a summary, and exit 1 if any failed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts-only", action="store_true",
                        help="only the scripts folder: bots, lint, contracts and scripts/tests")
    parser.add_argument("--no-node", action="store_true", help="skip the Node packages")
    parser.add_argument("--e2e", action="store_true", help="also run the Playwright end-to-end tests in apps/web")
    parser.add_argument("--postgres", action="store_true",
                        help="also run the Python tests on Postgres (needs HOMELAB_KIT_TEST_DATABASE_URL)")
    parser.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    args = parser.parse_args(argv)
    results: list[tuple[str, int]] = []
    for label, command, cwd in plan(ROOT, args.scripts_only, not args.no_node, args.e2e, args.postgres):
        if cwd != ROOT and not (cwd / "node_modules").is_dir() and not args.dry_run:
            print(f"{label}: no node_modules; run scripts/dev/bootstrap.py --web", file=sys.stderr)
            results.append((label, 1))
            continue
        code = run(command, cwd, args.dry_run)
        if code == 130:
            return code
        results.append((label, code))
    print("\nSummary:")
    for label, code in results:
        print(f"  {'ok  ' if code == 0 else 'FAIL'}  {label}")
    return int(any(code for _, code in results))


if __name__ == "__main__":
    raise SystemExit(main())
