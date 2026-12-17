"""Check local prerequisites without reading secrets, installing tools or starting services."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, node_packages, python, run_steps


def checks(root: Path, web: bool) -> dict[str, bool]:
    """Each prerequisite and whether it is present."""
    found = {
        "Python 3.11+ (current interpreter)": sys.version_info >= (3, 11),
        "uv on PATH": bool(shutil.which("uv")),
        "uv.lock": (root / "uv.lock").is_file(),
        "workspace Python (.venv)": any(
            (root / p).is_file() for p in (".venv/Scripts/python.exe", ".venv/bin/python")
        ),
        "configs/local/homelab_kit.toml (contents not read)": (root / "configs/local/homelab_kit.toml").is_file(),
    }
    if web:
        found["Node on PATH"] = bool(shutil.which("node"))
        found["npm on PATH"] = bool(shutil.which("npm"))
        for folder in node_packages(root):
            found[f"{folder.relative_to(root).as_posix()} dependencies"] = (folder / "node_modules").is_dir()
    return found


def main(argv: list[str] | None = None) -> int:
    """Report missing prerequisites, then check installed Python dependencies and the bots."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--web", action="store_true", help="also check Node and every Node package")
    args = parser.parse_args(argv)
    found = checks(ROOT, args.web)
    for label, ok in found.items():
        print(f"{'OK' if ok else 'MISSING'}: {label}")
    if not all(found.values()):
        print("Install the missing tools, then run scripts/dev/bootstrap.py (with --web for the Node apps).")
        return 1
    steps = [
        (["uv", "pip", "check", "--python", python()], ROOT),
        ([python(), str(ROOT / "scripts/bots.py"), "validate"], ROOT),
    ]
    if args.web:
        node_20 = "process.exit(Number(process.versions.node.split('.')[0]) < 20 ? 1 : 0)"
        steps.append((["node", "-e", node_20], ROOT))
    return run_steps(steps)


if __name__ == "__main__":
    raise SystemExit(main())
