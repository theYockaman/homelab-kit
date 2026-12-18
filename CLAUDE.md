# Claude Code

How to work in this repository. [AGENTS.md](AGENTS.md) has the rules shared with Codex (code rules, bots, the
board) and still applies; this file adds where things go, the rules to build by, and what "done" means.

## Start here

1. Read [README.md](README.md) (the map), then the README of every folder you will touch. Each folder's README
   lists its files and the conventions for them.
2. Read **Decisions** in [.kanbn/plan.md](.kanbn/plan.md). They are binding; don't relitigate them in code.
3. If the work is a board card, take it with `/work-card [card-id]` (or the `card-worker` subagent) and follow
   [the card worker](.claude/bots/card-worker/AGENT.md). One card at a time.
4. Several sessions may edit this repository at once. Work on your own branch, and re-read a file right before you
   edit it.

## Where things go

Copy the nearest existing example instead of inventing a new shape. `notes` is the worked example for a feature,
end to end.

| Adding | Put it in | Copy |
| --- | --- | --- |
| Business logic | `packages/homelab_kit/src/homelab_kit/features/<name>/service.py` (no FastAPI imports) | `features/notes/` |
| A database table or column | A model on `Base` in `features/<name>/models.py`, then `homelab_kit db revision -m "..."` | `notes/models.py`, [migrations/](packages/homelab_kit/src/homelab_kit/migrations/README.md) |
| API endpoints | `features/<name>/routes.py`, a `router` under `/api/<name>` with `CURRENT_USER` or `ADMIN`, sessions from `DATABASE` | `notes/routes.py`, [users/](packages/homelab_kit/src/homelab_kit/features/users/README.md#protect-a-route) |
| A background job | `features/<name>/jobs.py` `register(app)`, plus a schedule in `content/schedules.toml` | `notes/jobs.py` |
| A first-run setup step (an API key, an address) | `features/<name>/setup_steps.py`: `STEPS` with fields and a validator | `notifications/setup_steps.py`, [setup/](packages/homelab_kit/src/homelab_kit/features/setup/README.md#add-a-step-for-your-app) |
| Telling users about something | `NotificationsService.notify(...)` from the route or job where it happens | `notes/routes.py`, [notifications/](packages/homelab_kit/src/homelab_kit/features/notifications/README.md) |
| A setting | A field with a default on `AppConfig` in `core/config.py`; in `configs/base` only if it differs | [configs/](configs/README.md) |
| A secret | `configs/local/homelab_kit.toml` or a `HOMELAB_KIT_*` variable, never a tracked file | `configs/local/homelab_kit.example.toml` |
| A wrapper for an outside service or program | `packages/homelab_kit/src/homelab_kit/integrations/` | [integrations/](packages/homelab_kit/src/homelab_kit/integrations/README.md) |
| A helper that knows nothing about the app | Check `utilities_kit` first (vendored, [vendor/](vendor/README.md)); else `packages/homelab_kit/src/homelab_kit/core/` | `core/config.py` uses `utilities_kit.config` |
| A tool for AI clients | `TOOLS` in the feature's `tools.py`: a handful of useful actions, `read_only=True` unless it changes data, never money or commands | `features/tasks/tools.py`, `core/mcp.py` |
| A web page | `apps/web/src/views/<name>.ts`, its route in `ROUTES` and who may see it in `ACCESS`, mapped in `VIEWS` | [apps/web](apps/web/README.md#add-a-page) |
| A web client for a feature | `apps/web/src/api/<feature>-api.ts` | `notes-api.ts` |
| A keyboard shortcut or palette action | `ctx.command(label, run, keys?)` in the view; global ones in `shell/app.ts` | `views/notes.ts` ("Add note", `n`) |
| Asking before a destructive action, or telling the user it worked | `confirmDialog`, then `later(...)` for Undo; `toast(...)` for results | `views/note.ts`, `shell/undo.ts` |
| Recording who changed something | `record(...)` in the service before it commits; the service takes an `Actor` (`CURRENT_ACTOR` in routes) | `notes/service.py`, [audit/](packages/homelab_kit/src/homelab_kit/features/audit/README.md) |
| A list that can grow | `paginate` from `core/paging.py` in the service, `PAGE_QUERY` in the route, `createTable` in the view | `notes/service.py`, `views/notes.ts` |
| A terminal command for users | `apps/cli` (talks to the API over HTTP) | `homelab-kit-cli notes` |
| An admin command | `packages/homelab_kit/src/homelab_kit/core/cli.py` (`homelab_kit validate`, `config`, `paths`) | `validate` |
| A repository chore | A bot in `.claude/bots/` (check the list first) | [.claude/bots/](.claude/bots/README.md#add-a-bot) |
| Runtime output (database, logs, exports) | `var/`, through `Paths` | `core/paths.py` |
| Data people edit (schedules, lists) | `content/` | [content/](content/README.md) |

New features need no registration: `features/__init__.py` finds every folder. Apps stay wiring only.

## Rules to build by

**Layers and code**
- Imports go only to the right: `apps -> homelab_kit -> utilities-kit`. utilities-kit is the shared kit from its own
  repository (a vendored wheel); change it there, not here.
- Every Python function and class has a docstring and annotated parameters. Python lines stay within 100
  characters (ruff).
- Views never call `fetch`; they use a typed client from `src/api/`. Build elements with `h()`, which never parses
  HTML. Don't use `innerHTML` with data.
- Prefer the standard library and what's already installed. Ask before adding a dependency. When you do add one,
  add it in the package that needs it (`uv add` in that folder, `npm install` in that app) and commit the lock file.
  A new Node app also goes in `.github/dependabot.yml` (a test fails until it does).

**Data**
- Tables are SQLAlchemy 2 models (`Mapped[...]`) on `Base` from `core/db.py`. Services take a `Session` and
  return pydantic models, never ORM rows, so nothing reads the database after the session closes.
- Never share a session. A route takes `session: Session = DATABASE` from `core/web.py` (never
  `Depends(database)`: the shared `DATABASE` object closes the session when the route returns and keeps requests
  from waiting on the pool inside worker threads). A job or command uses `with app.session() as session:`.
- Every table change is a new migration: change the model, run `homelab_kit db revision -m "..."`, read the generated
  file (autogenerate sees a rename as a drop plus an add), then `homelab_kit db upgrade`. Never edit a migration that has
  shipped. Ask first before a migration that drops or rewrites data.
- Write queries and migrations that work on both SQLite and Postgres (no database-specific SQL unless a
  migration checks `op.get_bind().dialect.name`). `--postgres` runs prove it.
- Tests never send anything: the test plugin fakes the email and push senders (the `outbox` fixture). A new
  channel or outside service gets a fake there too.
- Tests never touch `var/data/` or real user data. Use the `cfg` and `app` fixtures in
  `packages/homelab_kit/tests/conftest.py`, which start the app on a throwaway root. If the app reads data from outside
  `HOMELAB_KIT_ROOT` (a notes folder, a mailbox), point the fixtures **and** the Playwright `webServer` env at a
  throwaway copy too.

**Security (ask before changing any of these)**
- Every route needs a signed-in user: give each router `CURRENT_USER`, or `ADMIN` for admin-only routes, from
  `features/users/auth.py`. Only `/livez`, `/api/auth/status`, sign-in, sign-up (when setup opened it), the setup
  wizard (until an admin exists, with the code), `/docs` and the web UI are open. The web UI's `ACCESS` only hides
  pages; the API's check is the one that counts.
- Until an admin exists the only open door is the setup wizard (`features/setup`), and it needs the one-time setup
  code from the server's console or `var/data/setup-code.txt`. Keep the code out of HTTP responses and the JSON log,
  keep the rate limits, and keep the claim atomic (the `setup_state` row) and locked for good after.
- Passwords are scrypt hashes and tokens are stored only as SHA-256; a new token is shown once. Never log, return or
  store a password or token in the clear, and never put one in an audit entry (`record` refuses them).
- Cookie requests that change something need `X-Requested-With: homelab_kit` (CSRF). Never allow cookies across origins
  (`allow_credentials`); the mobile apps use bearer tokens.
- Docker publishes ports on `127.0.0.1` only.
- No `.env` files, and no secrets in tracked files, logs, test output or pull requests. `homelab_kit config` masks them;
  keep it that way.
- Unknown config keys fail startup on purpose. Add the field; don't loosen the check.

**Docs**
- Each folder's README has a **Folder contents** list. Add or remove the line when you add or remove a file.
- User-visible changes get a line under `## Unreleased` in [CHANGELOG.md](CHANGELOG.md) (add the heading if it's
  missing).
- Keep docs plain and short: say what a thing does and how to run it.

## Tests

| Change | Test it in | Run |
| --- | --- | --- |
| A feature or core | `packages/homelab_kit/tests/test_<feature>.py` | `cd packages/homelab_kit && uv run pytest` |
| API wiring | `apps/api/tests/` | `cd apps/api && uv run pytest` |
| A web view or client | `apps/web/tests/` (Vitest, fake API) | `npm --prefix apps/web run check` |
| A user flow in the browser | `apps/web/e2e/<page>.spec.ts` (Playwright, real API) | `npm --prefix apps/web run e2e` |
| Scripts or bots | `scripts/tests/` | `uv run pytest scripts/tests -q` |
| Anything touching the database, on Postgres | the same tests, with `--postgres` | `uv run pytest packages apps --postgres` |

- Write the test with the change, in the same pull request.
- Never delete, skip or loosen a test to make it pass, and never hardcode an answer for a check. If a test is wrong,
  say so and stop.
- In e2e specs, import `test` from `e2e/fixtures.ts`, find elements by role and label, and use `unique()` for data,
  since parallel tests share one database. Lists are paged, so find your rows with the table's filter, not on page 1.

## Done means

1. `uv run python scripts/ci/check.py` passes. Add `--e2e` after changing the web UI or the API, and `--postgres`
   after changing models, migrations or queries. Show the summary.
2. For UI work, open the page and check it in light and dark mode.
3. Folder READMEs and `CHANGELOG.md` are updated.
4. Say what you didn't do or couldn't verify. For example, the iOS and Android projects need full Xcode or the
   Android SDK to build, and many machines have neither.

## Git and pull requests

- Never commit to `main`: changes reach it only through a reviewed pull request. Work on a branch named for the
  change (`feature/<name>`, `fix/<name>`, `release/<version>`).
- Stage the files you changed by name, never `git add -A`. Never commit `configs/local/`, `var/`, `.venv`,
  `node_modules` or build output.
- Push your branch and open a pull request when asked. **Never approve or merge it, and never force-push**: the
  owner reviews and merges.
- A pull request says what changed, the checks you ran with their results, what's not done, and the risks.
- A release bumps the version, renames `## Unreleased` in the changelog to that version and date, and is tagged
  `v<version>` on `main` after the merge.

## Ask first

- Adding a dependency, a new app or a new top-level folder.
- A migration that drops or rewrites data, sign-in, sessions, tokens, roles or route protection, ports, Docker or
  anything else security related.
- Deleting an app, a feature or data, or restoring a backup over a real database. Take `homelab_kit backup now`
  before any risky data change.
- Work beyond the task. If you spot another problem, report it instead of fixing it.

## Commands

```sh
uv run --no-sync python scripts/dev/bootstrap.py --web   # set up: uv sync, npm ci, local config
uv run python scripts/dev/doctor.py --web                # what this machine is missing
uv run python scripts/dev/serve.py api                   # API with reload on :8150
uv run python scripts/dev/serve.py web                   # Vite on :5200, in a second terminal
uv run homelab_kit validate                                    # config, content and features load
uv run homelab_kit db revision -m "add due date"               # the next migration, from the models
uv run homelab_kit db upgrade                                  # apply migrations (startup does too)
uv run homelab_kit backup now                                  # snapshot the database into var/backups
uv run homelab_kit setup code                                  # the setup wizard's code (open :8150/setup)
uv run homelab_kit users create-admin <you>                    # headless: the first admin, without the wizard
uv run python scripts/ci/check.py [--e2e] [--postgres]   # everything CI checks
./install.sh   /   ./update.sh   /   ./compose.sh ps       # Docker: install, update, any Compose command
.\install.ps1  /   .\update.ps1  /   .\compose.ps1 ps     # the same on Windows (PowerShell)
uv run python scripts/bots.py list                       # repository bots
uv run python scripts/bots.py run card-worker board      # the board
```
