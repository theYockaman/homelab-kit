# web

`@homelab-kit/web`: the browser UI. React 19 on [`@theyockaman/ui`](vendor/README.md), with React Router, built by Vite
on Node.js 20+. In development Vite serves it on :5200 and proxies `/api`, `/health` and `/livez` to the API on :8150, so
there is one origin and no CORS. Once built, `homelab-kit-api` serves `dist/` at `/` (restart the API after building) and
sends `index.html` for any page path, so reloads and shared links work.

```sh
cd apps/web
npm ci
npm run dev      # http://127.0.0.1:5200, with `uv run homelab-kit-api` running in another terminal
npm run check    # tsc --noEmit, then vitest
npm run build    # type-check, then write dist/
npm run types    # after changing the API: regenerate src/api/schema.d.ts from openapi.json
```

To refresh `openapi.json` after an API change:

```sh
uv run python -c "import json; from homelab_kit_api.main import app; open('apps/web/openapi.json','w').write(json.dumps(app.openapi(), indent=1))"
```

## Pages

| Path | Page | Who |
| --- | --- | --- |
| `/` | Hosts: online or not, OS, disk and memory; add or import from `~/.ssh/config` | everyone (adding: admins) |
| `/hosts/:id` | One host: trust its SSH key, install the app's key, check it, see what's installed, run tasks | everyone (changes: admins) |
| `/tasks` | Everything the app can set up, with the ports each one opens | everyone (running: admins) |
| `/runs`, `/runs/:id` | Every run, and one run's live log | everyone (cancelling: admins) |
| `/network` | Ping, DNS lookup, port check of your own hosts, speed test | everyone |
| `/settings`, `/people` | Theme, password, the app's SSH public key; who can sign in | everyone / admins |
| `/setup` | First-run wizard: setup code, first admin, app basics, notification links. Every page goes here until it's done | no sign-in (needs the setup code) |
| `/sign-in` | Sign in, or make your own member account when setup opened sign-up | no sign-in |

Task forms are generated from each action's JSON schema (`GET /api/tasks`) by the kit's `SchemaForm`; secret fields
come marked `"secret": true` and render as password inputs. Every run is a dry run unless you switch it off, and a real
run asks first; deleting data asks for the host's name.
