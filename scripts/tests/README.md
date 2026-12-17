# tests

Tests for the repository scripts, the shared bots and the content folder. The root `pytest` settings collect them
with the rest (`uv run pytest packages apps scripts/tests`), or run just these:

```sh
uv run pytest scripts/tests -q
```

All of them use temporary folders, stubs or dry runs: no network, servers or Docker.

## Folder contents

- [test_bots.py](test_bots.py) - [bots.py](../bots.py) in a temporary workspace: a run records its logs and
  `run.json`, invalid manifests are rejected, the bot template is not discovered.
- [test_card_worker.py](test_card_worker.py) - The [card-worker](../../.claude/bots/card-worker/README.md) bot on a
  disposable board.
- [test_maintenance_bots.py](test_maintenance_bots.py) - The docs-links and todo-report bots against a
  disposable repository.
- [test_workflows.py](test_workflows.py) - Setup, launch and CI: dry runs start nothing, the local config is never
  overwritten, deleted apps drop out of setup and CI, arguments reach services unchanged, failures propagate.
- [test_dependabot.py](test_dependabot.py) - `.github/dependabot.yml` covers the uv workspace and every Node app
  (each folder with a `package-lock.json`), weekly, with grouped minor and patch updates.
- [test_template_diff.py](test_template_diff.py) - [template_diff.py](../template_diff.py) against a small
  synthetic template repository with its own rename script: renamed paths and text, binary and new files, what is
  left out, applying the patch, branch targets, and refusals. Offline, and still valid inside a renamed app.
- [test_infra.py](test_infra.py) - `infra/compose.yaml` publishes every port on 127.0.0.1 only and restarts the
  API with Docker, as the infra README's Tailscale recipe relies on.
- [test_content.py](test_content.py) - Every TOML file in `content/` parses, schedules have their fields, and the
  content and scripts READMEs link only to files that exist.
