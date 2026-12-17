# apps

Thin entry points. They wire the `homelab_kit` package up, or wrap the web UI, and contain no business logic: features all
live in [`packages/homelab_kit`](../packages/homelab_kit/README.md).

| App | Language | Talks to the app by | Run |
| --- | --- | --- | --- |
| [api](api/README.md) | Python (uv workspace) | importing `homelab_kit` | `uv run homelab-kit-api` |
| [worker](worker/README.md) | Python script | importing `homelab_kit` | `uv run python apps/worker/main.py` |
| [cli](cli/README.md) | Python (uv workspace) | HTTP to the API | `uv run homelab-kit-cli health` |
| [web](web/README.md) | TypeScript, Vite | HTTP to the API | `npm --prefix apps/web run dev` |
| [desktop](desktop/README.md) | TypeScript, Electron | opening the web UI the API serves | `npm --prefix apps/desktop start` |
| [ios](ios/README.md) | TypeScript config, Capacitor | the web UI, bundled, over HTTP | `npm --prefix apps/ios run sync` |
| [android](android/README.md) | TypeScript config, Capacitor | the web UI, bundled, over HTTP | `npm --prefix apps/android run sync` |

`api` and `cli` are members of the uv workspace. `worker` is not a package: its script runs from the repository
root. The Node apps are separate npm packages, each with its own `package.json` and `npm run check`.

## Folder contents

- [api/](api/README.md) - FastAPI on :8150 (`homelab-kit-api`). Mounts every feature's routes, `/livez`, `/health`, and the
  built web UI.
- [worker/](worker/README.md) - `main.py` runs the schedules in `content/schedules.toml` against the features' jobs.
- [cli/](cli/README.md) - `homelab-kit-cli`, a terminal client of the API over HTTP.
- [web/](web/README.md) - The browser UI in plain TypeScript, one file per page in `src/views/` (Vite dev server on
  :5200, served by the API once built).
- [desktop/](desktop/README.md) - An Electron window on the web UI that the API serves.
- [ios/](ios/README.md), [android/](android/README.md) - Capacitor shells that bundle the built web UI, with the
  generated Xcode and Gradle projects in `native/`.
