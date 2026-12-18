# Project automation

Repository bots for Codex and Claude live in one place: [.claude/bots/](.claude/bots/README.md). Read its README
before creating or changing a bot, and check the list there first so two bots never do the same job. From the
project root, with the workspace Python:

```sh
uv run python scripts/bots.py list
uv run python scripts/bots.py validate
uv run python scripts/bots.py run <name> [args]
```

Bots write their results to the run folder the runner gives them (`var/bots/<name>/<run-id>/`).

## Code rules

- Layers import only to the right: `apps -> homelab_kit -> utilities-kit` (the shared kit, vendored in `vendor/`).
- Apps are wiring only. Business logic lives in `packages/homelab_kit/src/homelab_kit/features/<name>/`.
- Every Python function and class has a docstring and annotated parameters
  (`uv run python scripts/bots.py run python-contracts`).
- Runtime output goes to `var/`, never into `content/` or the source tree.
- The web UI follows ui-kit's [design principles](https://github.com/theYockaman/ui-kit/blob/main/docs/design-principles.md)
  and uses the vendored `@theyockaman/ui` tokens ([apps/web](apps/web/README.md#look-and-feel)): no raw colours, one
  `primary` button per screen. It stays framework-free; an app that switches to React uses `@theyockaman/ui` itself.
- Settings come from `configs/` TOML files and `HOMELAB_KIT_*` variables. Secrets only in
  `configs/local/homelab_kit.toml` (gitignored) or the process environment.

## Before saying something works

Run it: `uv run python scripts/ci/check.py` (add `--e2e` after changing the web UI or the API).

## The board

To work the `.kanbn` board, one card at a time, follow the
[card worker agent](.claude/bots/card-worker/AGENT.md). Move cards only with
`uv run python scripts/bots.py run card-worker <board|next|start|tick|complete|release> ...`.
Codex passes `--as codex`.
