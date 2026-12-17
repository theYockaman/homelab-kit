"""Launch one service in the foreground; use a separate terminal for each service."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from _common import ROOT, python, run


def commands(port: str) -> dict[str, tuple[list[str], Path]]:
    """Each service's command and working directory."""
    return {
        "api": ([python(), "-m", "uvicorn", "homelab_kit_api.main:app", "--host", "127.0.0.1",
                 "--port", port, "--reload"], ROOT),
        "worker": ([python(), str(ROOT / "apps/worker/main.py")], ROOT),
        "web": (["npm", "run", "dev", "--"], ROOT / "apps/web"),
    }


def main(argv: list[str] | None = None) -> int:
    """Start a service from the right folder, forwarding any arguments after its name."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="print the command without running it")
    parser.add_argument("service", choices=("api", "worker", "web"))
    parser.add_argument("args", nargs=argparse.REMAINDER, help="passed to the service unchanged")
    args = parser.parse_args(argv)
    extra = args.args[1:] if args.args[:1] == ["--"] else args.args
    command, cwd = commands(os.environ.get("HOMELAB_KIT_API_PORT", "8150"))[args.service]
    if not cwd.is_dir():
        print(f"{args.service}: {cwd.relative_to(ROOT).as_posix()} does not exist", file=sys.stderr)
        return 1
    return run([*command, *extra], cwd, args.dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
