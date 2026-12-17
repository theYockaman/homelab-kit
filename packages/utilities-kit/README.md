# utilities-kit

`homelab-kit-utilities-kit` (`utilities_kit`): helpers any app could use. It knows nothing about Homelab Kit and imports
nothing from homelab_kit. It is standard library only.

## Folder contents

- [src/utilities_kit/config/](src/utilities_kit/config/__init__.py) - Layered TOML settings: `read_toml`,
  `deep_merge`, `load_layers` (base, then profile, then local) and `env_overrides` (`PREFIX_A__B=1` becomes
  `{"a": {"b": 1}}`).
- [src/utilities_kit/logging/](src/utilities_kit/logging/__init__.py) - JSON Lines logging: `configure` and
  `get_logger`, with key-value fields on each line.
- [tests/](tests/) - pytest suite.

Add a module here only when it is free of app concepts. Anything that knows about members, features or the
database belongs in `packages/homelab_kit`.

```sh
cd packages/utilities-kit && uv run pytest
```
