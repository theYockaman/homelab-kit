# desktop

`@homelab-kit/desktop`: an Electron window around the web UI. It opens the address `homelab-kit-api` serves the built
[web UI](../web/README.md) at, so the page and the API share one origin: no CORS, and the same Settings page and
sign-in cookie as a browser. It does not start the API; if nothing answers, the window says how to start it and
offers Try again.

The window is locked down like a browser tab: no Node.js in the page, sandboxed, context isolation on, permission
requests refused, and links off the app's origin opened in the system browser (only `http`, `https` and `mailto`).

```sh
npm --prefix apps/web run build && uv run homelab-kit-api   # the API, serving the web UI (another terminal)
cd apps/desktop
npm install                                          # if Electron's binary is missing: node node_modules/electron/install.js
npm start                                            # compile src/ to dist/, open the window
HOMELAB_KIT_URL=https://homelab_kit.example.com npm start        # a different server
npm run check                                        # tsc, then vitest
npm run smoke                                        # launch hidden, print what loaded, quit (exit 1 if it failed)
```

Packaging into a signed `.app`, `.exe` or AppImage (for example with `electron-builder`) is not set up yet.

## Folder contents

- [src/main.ts](src/main.ts) - The Electron main process: the window, the navigation and permission rules, the
  offline page, and the smoke mode.
- [src/config.ts](src/config.ts) - The decisions, with no Electron import so they are unit-tested: `appUrl`
  (`HOMELAB_KIT_URL`, default `http://127.0.0.1:8150`), `isInternal`, `isSafeExternal`, `offlinePage`.
- [tests/](tests/) - Vitest for `config.ts`.
- [tsconfig.json](tsconfig.json) - Compiles `src/` to `dist/` (Node ESM), which `package.json` `main` points at.
