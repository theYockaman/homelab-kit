"""Install locked dependencies and create an absent configs/local/homelab_kit.toml from its example."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, node_packages, run_steps

LOCAL = Path("configs/local/homelab_kit.toml")
EXAMPLE = Path("configs/local/homelab_kit.example.toml")


def create_local_config(root: Path, dry_run: bool) -> None:
    """Copy the example local config exclusively, so an existing file is never overwritten."""
    target = root / LOCAL
    if target.exists():
        print(f"Keeping existing {LOCAL.as_posix()}")
        return
    example = root / EXAMPLE
    if not example.is_file():
        print(f"No {EXAMPLE.as_posix()}; skipping the local config")
        return
    if dry_run:
        print(f"Would create {LOCAL.as_posix()} from {EXAMPLE.as_posix()}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(example.read_bytes())
        print(f"Created {LOCAL.as_posix()}")
    except FileExistsError:
        print(f"Keeping {LOCAL.as_posix()} created by another process")


def steps(root: Path, web: bool, e2e: bool = False) -> list[tuple[list[str], Path]]:
    """The setup commands in order: uv sync, then (with ``web``) npm ci and a ui-kit build when present.

    ``e2e`` implies ``web`` and then downloads the Chromium build Playwright drives in ``apps/web``.
    """
    plan = [(["uv", "sync", "--locked", "--all-packages"], root)]
    if web or e2e:
        ui_kit = root / "packages/ui-kit"
        if (ui_kit / "package.json").is_file():
            plan += [(["npm", "ci"], ui_kit), (["npm", "run", "build"], ui_kit)]
        plan += [(["npm", "ci"], folder) for folder in node_packages(root) if folder != ui_kit]
        if e2e and (root / "apps/web/package.json").is_file():
            plan.append((["npm", "run", "e2e:install"], root / "apps/web"))
    return plan


def main(argv: list[str] | None = None) -> int:
    """Set up Python, and optionally every Node package, without starting services."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", action="store_true", help="also npm ci every Node package (ui-kit is built first)")
    parser.add_argument("--e2e", action="store_true",
                        help="--web, then install the Chromium build the Playwright tests use")
    parser.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    args = parser.parse_args(argv)
    code = run_steps(steps(ROOT, args.web, args.e2e), args.dry_run)
    if code:
        return code
    create_local_config(ROOT, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
