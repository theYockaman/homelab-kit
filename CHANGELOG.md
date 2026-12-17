# Changelog

Changes to Homelab Kit, newest first.

## Unreleased

- MCP tools: AI clients such as Winston can see hosts, tasks, runs and their logs, ping, look up DNS, and start a dry
  run (admins only) at `/mcp`, with a personal token (`homelab_kit mcp create`). No tool starts a real run. Off until
  `HOMELAB_KIT_MCP__ENABLED=true`.
- The network helpers moved from `features/network/tools.py` to `probes.py`, so `tools.py` means MCP tools in every
  feature.
- The shared utilities-kit (a vendored wheel) replaces the template's stand-in.
- Started from AppTemplate 0.2.0 (see `TEMPLATE_VERSION`).
- First-run setup wizard at `/setup`, taken from AppTemplate's setup wizard (app-template PR #51, not yet merged):
  the one-time setup code from the server's log, the first admin, app name, time zone, who can join (open, invite,
  off) and notification links. The installers no longer ask for an admin; they print the setup address and code.
  `users create-admin` still works headless, and `users reset-password` (alias `set-password`) is for lockouts.
- Sign-up for anyone who can reach the app, when setup opens it (new accounts are members).
- From the template's later setup-wizard commits (to ba74e61): `setup reset --keep-data` hands a running install back
  to the wizard, which offers to take over an old account with everything it owns; passwords need 8 characters
  (the forms read the minimum from the API); a browser's Origin only has to match the Host, so a tailnet name over
  http works; optional `allowed_hosts`; Docker's setup banner shows the host port; finishing setup no longer fails
  when Windows holds the code file open.
