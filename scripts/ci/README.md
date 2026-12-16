# ci

`check.py` is every check, from one command, for a terminal or a CI job. It installs nothing: run
`scripts/dev/bootstrap.py --web` first.

```sh
uv run python scripts/ci/check.py --dry-run        # list the commands
uv run python scripts/ci/check.py                  # everything
uv run python scripts/ci/check.py --no-node        # Python only
uv run python scripts/ci/check.py --scripts-only   # only the scripts folder
uv run python scripts/ci/check.py --e2e            # everything, plus the Playwright tests
uv run python scripts/ci/check.py --postgres       # everything, plus the Python tests again on Postgres
```

| Check | Command |
| --- | --- |
| bots | `scripts/bots.py validate`: every bot manifest in `.claude/bots` is valid |
| lint | `ruff check .`, with each package's own ruff settings |
| contracts | `scripts/check_python_contracts.py`: docstrings and annotations |
| content | `homelab_kit validate`: config loads, `content/` parses, every feature imports |
| tests | `pytest packages apps scripts/tests` |
| tests on postgres | Only with `--postgres`: `pytest packages apps --postgres`, each test on its own throwaway database on the server in `HOMELAB_KIT_TEST_DATABASE_URL` ([homelab_kit/testing.py](../../packages/homelab_kit/src/homelab_kit/testing.py) shows how to start one) |
| `<node package>` check | `npm run check` (typecheck and tests) in `packages/ui-kit` and each `apps/*` with a `package.json` |
| apps/web build | `npm run build`, the bundle the API serves |
| apps/web e2e | Only with `--e2e`: `npm run e2e`, Playwright on Chromium against a throwaway API (`bootstrap.py --e2e` installs the browser) |

The checks are independent: one failing does not stop the rest, a summary lists each result, and the command exits
1 if any failed (130 on Ctrl+C). A Node package without `node_modules` counts as failed, with a hint to bootstrap.

## Folder contents

- [check.py](check.py) - Run the checks and print the summary.
