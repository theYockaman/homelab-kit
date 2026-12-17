# Project bots

Small local Python programs for repository chores. Claude and Codex run the same ones ([AGENTS.md](../../AGENTS.md)
points Codex here). They are not part of the app's runtime, and the runner needs no model, API key or assistant CLI.

## Folder contents

- [card-worker/](card-worker/README.md) - Picks, claims, ticks and completes `.kanbn` cards one at a time (one card
  per worker, dependency and checklist rules), for the shared [card worker agent](card-worker/AGENT.md).
- [python-contracts/](python-contracts/README.md) - Runs `scripts/check_python_contracts.py` (docstrings and
  parameter annotations), optionally on one folder.
- [workspace-info/](workspace-info/README.md) - Prints and saves the repository root, Python version and workspace
  packages.
- [docs-links/](docs-links/README.md) - Finds broken local links in Markdown files, offline.
- [todo-report/](todo-report/README.md) - Lists TODO, FIXME and HACK markers in source and docs.
- [templates/](templates/README.md) - Starting points for new bots. Not discovered by the runner.

The runner is [scripts/bots.py](../../scripts/bots.py), documented in [scripts/README.md](../../scripts/README.md).

## Run a bot

From the repository root:

```sh
uv run python scripts/bots.py list
uv run python scripts/bots.py validate
uv run python scripts/bots.py run workspace-info
uv run python scripts/bots.py run python-contracts -- packages
```

Bots use the runner's Python and start in the repository root. Arguments after the bot name (an optional `--`
first) reach the bot unchanged, without a shell. Output prints when the bot finishes; follow a long run in its log
files. The runner returns the bot's exit code.

## Work the board

The [card-worker](card-worker/README.md) takes `.kanbn` cards to Done one at a time, following the shared
[agent instructions](card-worker/AGENT.md): pick, claim, test, tick with evidence, release or park. In Claude Code run
`/work-card [card-id]`, or use the `card-worker` subagent for one card. Codex follows AGENT.md with `--as codex`.

## Add a bot

Check the list above first, so two bots never do the same job.

1. Copy [templates/python/](templates/python/README.md) to `.claude/bots/<name>/`.
2. Set `name` in `bot.json` to the folder name (lowercase letters, digits and hyphens, starting with a letter) and
   write a one-line `description`.
3. Write `main.py`, and a README saying what the bot does, its arguments, dependencies, which files it changes and
   any external service it calls. Add it to the list above.
4. Run `uv run python scripts/bots.py validate`, then `run <name>` on a small input. Add a test in
   `scripts/tests/`.

Only manifests at `.claude/bots/*/bot.json` are discovered, so the nested template never runs.

## Execution contract

- `HOMELAB_KIT_PROJECT_ROOT` is the absolute, resolved repository root, and the bot's working directory.
- `HOMELAB_KIT_BOT_RUN_DIR` is a new folder for this run: `var/bots/<name>/<run-id>/`. Write results there, never beside
  the bot's source. The runner adds `run.json` (status, UTC times, exit code), `stdout.log` and `stderr.log`.
- Exit 0 on success and nonzero on failure. Document dependencies; the runner installs nothing.
- Bots run trusted local code with your permissions and environment. The runner is not a sandbox, so never print
  secrets.
- Nothing is scheduled: a bot runs only when someone runs it.

When handing work between Codex and Claude, name the bot, the command and the run folder.
