# Changelog

Changes to Homelab Kit, newest first.

## Unreleased

- Started from AppTemplate 0.2.0 (see `TEMPLATE_VERSION`).
- First-run setup wizard at `/setup`, taken from AppTemplate's setup wizard (app-template PR #51, not yet merged):
  the one-time setup code from the server's log, the first admin, app name, time zone, who can join (open, invite,
  off) and notification links. The installers no longer ask for an admin; they print the setup address and code.
  `users create-admin` still works headless, and `users reset-password` (alias `set-password`) is for lockouts.
- Sign-up for anyone who can reach the app, when setup opens it (new accounts are members).
