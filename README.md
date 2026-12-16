# HomelabKit

A general starting point for a new application: a uv monorepo of Python packages plus thin apps. A FastAPI API, a
background worker and a terminal client share one app package. A plain TypeScript web UI is served by the API and
wrapped for desktop (Electron) and phones (Capacitor). Layers only import to the right:
`apps -> homelab_kit -> utilities-kit`. `notes` is the worked example feature; copy it to start your own.

## Start a new app from this template

On GitHub, choose **Use this template** to make the new repository and clone it. Or copy a local checkout, leaving
out installs, runtime output and git history:

```sh
rsync -a --exclude .git --exclude .venv --exclude node_modules --exclude '*.egg-info' \
  --include /var/README.md --exclude '/var/*' AppTemplate/ ~/Desktop/task-tracker/
cd ~/Desktop/task-tracker
uv run --no-sync python scripts/dev/bootstrap.py --web
uv run pytest packages apps scripts/tests
uv run task-tracker-api                      # http://127.0.0.1:8150/livez
```

Delete what you don't need: `apps/web` (and its Playwright tests) for a backend-only app, and `apps/desktop`,
`apps/ios`, `apps/android` or `apps/cli` if you don't ship them. Remove a Python app from the root `pyproject.toml`
and `infra/Dockerfile` too. Setup and CI find the Node apps by their `package.json`, so deleting the folder is enough.

## Folder contents

- [.claude/](.claude/bots/README.md) - Project bots shared by Claude and Codex, plus Claude Code's card-worker agent and `/work-card` skill. [AGENTS.md](AGENTS.md) has the rules for both.
- [.github/dependabot.yml](.github/dependabot.yml) - Weekly dependency update PRs for the uv workspace and every
  Node app (minor and patch grouped). Check each one locally before merging (see Versions).
- [.kanbn/](.kanbn/README.md) - The board: one card per piece of work, and the plan in [plan.md](.kanbn/plan.md).
- [packages/](packages/README.md) - The layers: utilities-kit and homelab_kit.
- [apps/](apps/README.md) - Thin entry points: `api` (FastAPI on :8150), `worker` (background jobs), `cli` (terminal client), `web` (browser UI), and `desktop`, `ios` and `android` (the web UI wrapped in Electron and Capacitor).
- [configs/](configs/README.md) - TOML settings profiles (`base`, `dev`, `prod`, and a private `local`).
- [content/](content/README.md) - Data, not code: schedules and anything else the app reads that people edit.
- [infra/](infra/README.md) - The Docker image and the Compose stack, and how to run it on a Mac for your tailnet.
- [install.sh](install.sh), [update.sh](update.sh), [compose.sh](compose.sh) - Install the app in Docker, install a
  new version (backup and migrations first), and run any other Docker Compose command from any folder.
  [install.ps1](install.ps1), [update.ps1](update.ps1) and [compose.ps1](compose.ps1) do the same on Windows.
- [.gitattributes](.gitattributes) - Keeps the `.sh` scripts' LF line endings on Windows checkouts.
- [scripts/](scripts/README.md) - The bot runner, repository checks, local setup, CI helpers and the rename script.
- [var/](var/README.md) - Gitignored runtime output: database, logs, bot runs, end-to-end test roots.

## Getting started

From the repository root, with Python 3.11+, uv and Node.js 20+:

```sh
uv run --no-sync python scripts/dev/bootstrap.py --web   # uv sync, npm ci, local config
npm --prefix apps/web run build
uv run homelab-kit-api
```

Make the first admin with `uv run homelab_kit users create-admin <you>`, then open [HomelabKit](http://127.0.0.1:8150/) and
sign in. Admins add everyone else on the **Users** page. Start background jobs with `uv run python apps/worker/main.py` in a second
terminal. [scripts/dev](scripts/dev/README.md) has the launchers with auto-reload.

Or run the API, web UI and worker in Docker. [infra/](infra/README.md) has the details:

```sh
./install.sh                     # build, make the first admin, start: http://127.0.0.1:8150 (--postgres for Postgres)
./update.sh                      # later, after getting new files: build, back up, migrate, restart
./compose.sh ps                  # any other Compose command
./compose.sh --profile dev up    # adds Vite hot reload on :5200
```

On Windows, use the PowerShell versions in the same way: `.\install.ps1`, `.\update.ps1`, `.\compose.ps1 ps`. If
Windows says running scripts is disabled, run them as `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

Run tests per package (`cd packages/homelab_kit && uv run pytest`) or all at once from the root:
`uv run pytest packages apps scripts/tests`. Browser tests use Playwright: set up once with
`uv run --no-sync python scripts/dev/bootstrap.py --e2e`, then run `npm --prefix apps/web run e2e` or
`uv run python scripts/ci/check.py --e2e` ([apps/web](apps/web/README.md#end-to-end-tests) has the details).
Everything CI checks: `uv run python scripts/ci/check.py`.

## Versions

- [TEMPLATE_VERSION](TEMPLATE_VERSION) is the template's version, and [CHANGELOG.md](CHANGELOG.md) says what changed
  in each one. A release is a `v<version>` tag on `main` with a GitHub release whose notes come from the changelog.
- In an app made from the template, `TEMPLATE_VERSION` records the template version it started from. To catch up
  with a newer template, run `python3 scripts/template_diff.py -o template.patch` in the app. It fetches the
  template at that version and at the latest release, renames both to the app's name, and writes the difference as
  a patch, leaving out what the app owns (`CHANGELOG.md`, `.kanbn/`, `TEMPLATE_VERSION`, the README's Status) and
  anything the app removed. Apply it with `git apply --3way template.patch`, run the checks, then set
  `TEMPLATE_VERSION` to the new version. The template's changelog says what each version changed.
- The `0.1.0` in each `pyproject.toml` and `package.json` is the app's own version and starts at 0.1.0 in every
  new app.
- **Dependency updates:** Dependabot opens weekly PRs (Python minor and patch bumps in one, Node in another, majors
  alone, at most 3 open each). There is no CI workflow, so check each locally before merging:
  `gh pr checkout <number> && uv sync && uv run python scripts/ci/check.py --e2e`.
- [MIT license](LICENSE). Apps copied from the template carry it too; replace it if an app needs other terms.

## Status

Template. Replace this with what is built and what is next; the roadmap is [.kanbn/plan.md](.kanbn/plan.md).
