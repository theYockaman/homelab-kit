# scripts

Repository automation: the bot runner, repository checks, local setup, CI and the rename script. Run them from the
repository root with the workspace Python (`uv run python ...`). They use only the standard library, resolve the
repository from their own location (so any working directory works), and none of them is part of the app's runtime.

## Folder contents

- [template_diff.py](template_diff.py) - In an app made from the template: a patch of what changed in the template
  between the app's `TEMPLATE_VERSION` and a newer version (default: the latest release), renamed to the app's
  name, leaving out what the app owns or removed. Stays in every app.
- [bots.py](bots.py) - Lists, validates, syncs and runs the shared bots in [.claude/bots/](../.claude/bots/),
  shared by Claude and Codex.
- [check_python_contracts.py](check_python_contracts.py) - Every function and class has a docstring and every
  parameter an annotation (also the [python-contracts](../.claude/bots/python-contracts/README.md) bot).
- [dev/](dev/README.md) - Local setup (`bootstrap.py`), prerequisite checks (`doctor.py`) and service launchers
  (`serve.py`).
- [ci/](ci/README.md) - `check.py`: every check CI runs, from one command.
- [tests/](tests/README.md) - Tests for these scripts, the bots and the content folder.
- [_common.py](_common.py) - The repository root, the workspace interpreter, the Node packages, and foreground
  subprocess helpers.

## Daily commands

```sh
uv run --no-sync python scripts/dev/bootstrap.py --web   # uv sync, npm ci for every Node app, local config
uv run python scripts/dev/doctor.py --web                # what is missing on this machine
uv run python scripts/dev/serve.py api                   # API with reload on :8150 (HOMELAB_KIT_API_PORT)
uv run python scripts/dev/serve.py web                   # Vite dev server, in a second terminal
uv run python scripts/ci/check.py                        # everything CI checks
uv run python scripts/ci/check.py --scripts-only         # just this folder
```

`bootstrap.py`, `serve.py` and `check.py` take `--dry-run`: they print what they would run and change nothing.
Setup stops at the first failed step; `check.py` runs every check and fails if any failed. A missing program
exits 127 and Ctrl+C exits 130. Nothing here publishes, deploys or schedules anything.

Delete an app's folder (`apps/desktop`, `apps/ios`, ...) and setup and CI drop it on their own: the Node packages
are found by their `package.json`, not listed in the scripts.

## bots.py

```sh
uv run python scripts/bots.py list                  # name: description for every bot
uv run python scripts/bots.py validate              # every manifest is valid
uv run python scripts/bots.py run <name> [--] [args...]
```

A manifest (`.claude/bots/<name>/bot.json`) is a JSON object with `version: 1`, a `name` matching its folder, a
`description` and an `entrypoint` `.py` file inside the folder. `run` starts the entry point with the same Python,
from the repository root, without a shell, and adds two variables to its environment: `HOMELAB_KIT_PROJECT_ROOT` (the
resolved repository root) and `HOMELAB_KIT_BOT_RUN_DIR` (`var/bots/<name>/<run-id>/`, holding `run.json`, `stdout.log`,
`stderr.log` and anything the bot writes). It returns the bot's exit code. The runner is not a sandbox.
