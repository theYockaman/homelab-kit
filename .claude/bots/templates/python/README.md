# python

The template for a new Python bot. It prints the project root and writes `result.txt` to the run folder, which shows the two environment variables every bot gets from the runner. Replace this README with one for your bot when you copy the folder.

## Use the template

1. Copy this folder to `.claude/bots/<name>/`. The name uses lowercase letters, digits and hyphens and starts with a letter.
2. In `bot.json`, set `name` to the folder name and write a one-line `description`.
3. Replace `main.py` with the bot's work. Read `HOMELAB_KIT_PROJECT_ROOT` for the repository root and write results under `HOMELAB_KIT_BOT_RUN_DIR`, never beside the source.
4. Rewrite this README: what the bot does, its arguments, dependencies, which files it changes and any external services it calls.
5. Run `uv run python scripts/bots.py validate`, then `uv run python scripts/bots.py run <name>` on a small input.

## Folder contents

- [bot.json](bot.json) - The manifest: `version: 1`, `name` (`my-bot` here), `description` and `entrypoint` (`main.py`). The entry point must be a `.py` file inside the bot's folder.
- [main.py](main.py) - Prints `Project: <root>`, writes `Bot completed.` to `result.txt` in the run folder and returns 0.

See [.claude/bots/README.md](../../README.md) for the full execution contract.
