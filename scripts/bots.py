"""Discover, validate and run the repository bots in ``.claude/bots`` without third-party dependencies.

Claude and Codex share them: Claude Code finds its agent and skill in ``.claude/``, and Codex is pointed here by
``AGENTS.md``. Each bot is a folder with a ``bot.json`` manifest and a Python entry point.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BOTS = Path(".claude") / "bots"


def discover(root: Path) -> dict[str, dict]:
    """Load and validate all immediate bot manifests (in ``.claude/bots``) before running any bot."""
    bots = {}
    for path in sorted((root / BOTS).glob("*/bot.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{path}: expected a JSON object")  # noqa: TRY004 - invalid file content
        name = data.get("name", "")
        if not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", name):
            raise ValueError(f"{path}: name must use lowercase letters, digits and hyphens")
        if name != path.parent.name or name in bots:
            raise ValueError(f"{path}: name must match its unique directory name")
        if type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError(f"{path}: version must be 1")
        for field in ("description", "entrypoint"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                raise ValueError(f"{path}: {field} must be a nonempty string")
        entrypoint = (path.parent / data["entrypoint"]).resolve()
        if not entrypoint.is_relative_to(path.parent.resolve()):
            raise ValueError(f"{path}: entrypoint must stay inside its bot directory")
        if not entrypoint.is_file() or entrypoint.suffix != ".py":
            raise ValueError(f"{path}: entrypoint must be an existing Python file")
        bots[name] = {**data, "entrypoint_path": entrypoint}
    return bots


def run_bot(root: Path, bot: dict, arguments: list[str]) -> int:
    """Run a bot from the project root and retain its output and exit status."""
    # Resolve symlinks (macOS /var -> /private/var) so HOMELAB_KIT_PROJECT_ROOT equals the bot's working directory.
    root = root.resolve()
    started = datetime.now(UTC)
    run_id = f"{started:%Y%m%dT%H%M%S}-{uuid4().hex[:12]}"
    output = root / "var" / "bots" / bot["name"] / run_id
    output.mkdir(parents=True, exist_ok=False)
    command = [sys.executable, str(bot["entrypoint_path"]), *arguments]
    metadata = {
        "bot": bot["name"],
        "run_id": run_id,
        "started_at": started.isoformat(),
        "status": "running",
    }
    result_path = output / "run.json"
    result_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    env = {**os.environ, "HOMELAB_KIT_PROJECT_ROOT": str(root), "HOMELAB_KIT_BOT_RUN_DIR": str(output)}
    print(f"Running {bot['name']} | output: {output}", flush=True)
    code = 1
    try:
        with (
            (output / "stdout.log").open("wb") as stdout,
            (output / "stderr.log").open("wb") as stderr,
        ):
            completed = subprocess.run(
                command, cwd=root, env=env, stdout=stdout, stderr=stderr, check=False
            )
            code = completed.returncode
        metadata["status"] = "succeeded" if code == 0 else "failed"
    except KeyboardInterrupt:
        code = 130
        metadata["status"] = "interrupted"
    except OSError as exc:
        metadata.update(status="failed", error=str(exc))
    finally:
        metadata.update(exit_code=code, finished_at=datetime.now(UTC).isoformat())
        result_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    for filename, stream in (("stdout.log", sys.stdout), ("stderr.log", sys.stderr)):
        path = output / filename
        if path.exists():
            print(path.read_text(encoding="utf-8", errors="replace"), end="", file=stream)
    print(f"{bot['name']}: {metadata['status']} (exit {code})")
    return code


def main(argv: list[str] | None = None) -> int:
    """Expose the list, validate and run commands."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List shared bots")
    commands.add_parser("validate", help="Check every bot manifest")
    run = commands.add_parser("run", help="Run a bot; arguments after its name go to the bot")
    run.add_argument("name")
    run.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        bots = discover(ROOT)
        if args.command == "list":
            for name, bot in bots.items():
                print(f"{name}: {bot['description']}")
        elif args.command == "validate":
            print(f"Validated {len(bots)} bot(s) in {BOTS.as_posix()}.")
        else:
            if args.name not in bots:
                raise ValueError(f"Unknown bot {args.name!r}; use 'list' to see available bots")
            arguments = args.arguments
            if arguments[:1] == ["--"]:
                arguments = arguments[1:]
            return run_bot(ROOT, bots[args.name], arguments)
    except (ValueError, OSError) as exc:
        print(f"Bot error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
