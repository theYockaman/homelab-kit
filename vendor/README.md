# vendor

Private Python kits the app depends on, as built wheels. They are checked in so `uv sync` and `docker build` work
without a GitHub token, the same way [apps/web/vendor](../apps/web/vendor/README.md) carries ui-kit's tokens.

- [utilities_kit-0.2.0-py3-none-any.whl](utilities_kit-0.2.0-py3-none-any.whl) -
  [utilities-kit](https://github.com/theYockaman/utilities-kit) 0.2.0 (import `utilities_kit`), built from commit
  `6f0dffd`. `packages/homelab_kit` uses its layered TOML config (`utilities_kit.config`) and JSON Lines logging
  (`utilities_kit.logging`); the rest of the kit (errors, IO, time, cron, databases, ...) is there to use too.
  `packages/homelab_kit/pyproject.toml` points `[tool.uv.sources]` at this file.
- [tool_kit-0.3.0-py3-none-any.whl](tool_kit-0.3.0-py3-none-any.whl) -
  [tool-kit](https://github.com/theYockaman/tool-kit) 0.3.0 (import `tool_kit`), built from commit
  `6800e54`: the app's tools for AI clients
  (`homelab_kit.core.mcp`).

## Update it

In a utilities-kit checkout, on the commit or tag you want:

```sh
uv build --wheel          # in tool-kit's checkout for tool-kit; writes dist/utilities_kit-<version>-py3-none-any.whl
cp dist/utilities_kit-<version>-py3-none-any.whl <this app>/vendor/
```

Then point `utilities-kit` in `packages/homelab_kit/pyproject.toml`'s `[tool.uv.sources]` at the new file, delete the
old one, run `uv lock`, and update this README.

## Adding another kit

ai-kit depends on utilities-kit too, so vendor its wheel next to these and add it to `[tool.uv.sources]` the same way. They all share this one `utilities_kit`, so the versions have to agree (`>=0.2,<1`).
