# dev

Local setup and launchers. Each runs in the foreground and touches nothing outside the repository.

```sh
uv run --no-sync python scripts/dev/bootstrap.py --web --dry-run   # see the steps
uv run --no-sync python scripts/dev/bootstrap.py --web             # do them
uv run python scripts/dev/doctor.py --web
uv run python scripts/dev/serve.py api -- --log-level debug        # arguments after -- go to the service
```

- `bootstrap.py` runs `uv sync --locked --all-packages`. With `--web` it then runs `npm ci` in `packages/ui-kit`
  (and builds it) when that exists, then in every `apps/*` folder with a `package.json`. Last, it copies
  `configs/local/homelab_kit.example.toml` to `configs/local/homelab_kit.toml` if that file does not exist; an existing one is
  never overwritten. It stops at the first failed step. `--e2e` does everything `--web` does, then downloads the
  Chromium build the Playwright tests in `apps/web` use (`npm run e2e:install`).
- `doctor.py` reports `OK` or `MISSING` for Python 3.11+, uv, `uv.lock`, the `.venv`, the local config (it checks the
  file exists, never reads it) and, with `--web`, Node 20+, npm and each Node package's `node_modules`. Then it runs
  `uv pip check` and `bots.py validate`. Read-only.
- `serve.py api|worker|web` starts one service: the API with `uvicorn --reload` on `127.0.0.1` and
  `HOMELAB_KIT_API_PORT` (default 8150), the worker, or the Vite dev server in `apps/web`.

## Folder contents

- [bootstrap.py](bootstrap.py) - Install locked dependencies and create the local config.
- [doctor.py](doctor.py) - Check this machine's prerequisites.
- [serve.py](serve.py) - Start one service in the foreground.
