# cli

`homelab-kit-cli`: a terminal client that talks to `homelab-kit-api` over HTTP. It imports nothing from the app layer, so it can
run on another machine.

Every command but `--help` needs a personal API token: sign in to the web UI, open **Account**, and create one
under **API tokens**. It is shown once. Put it in `HOMELAB_KIT_TOKEN` (`read -s HOMELAB_KIT_TOKEN; export HOMELAB_KIT_TOKEN` keeps it
out of your shell history); `HOMELAB_KIT_URL` picks the server (default `http://127.0.0.1:8150`).

```sh
uv run homelab-kit-cli health
uv run homelab-kit-cli notes add "Call back" --body "Tomorrow at 10"
uv run homelab-kit-cli notes list --search milk --sort title --limit 50
HOMELAB_KIT_URL=http://127.0.0.1:8097 uv run homelab-kit-cli health
```

A revoked token, or one whose user was deactivated, gets `401`.
