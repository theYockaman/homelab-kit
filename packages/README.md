# packages

The shared libraries and the app layer, kept apart from the entry points in `apps/`. Python packages are members
of the uv workspace defined in the root `pyproject.toml`. Layers import only to the
right: `apps -> homelab_kit -> utilities-kit`.

## Folder contents

- [utilities-kit/](utilities-kit/README.md) - `homelab-kit-utilities-kit` (`utilities_kit`): everything that knows
  nothing about the app: layered TOML config and JSON logging, standard library only.
- [homelab_kit/](homelab_kit/README.md) - The app layer: `core/` (config, paths, database, lifecycle, jobs, CLI) and
  `features/` (one folder per domain, found by convention).

## Rules

- utilities-kit never imports homelab_kit. `homelab_kit` is the only package that knows what the app is.
- Each package has its own `pyproject.toml`, `README.md`, `src/` and `tests/`.
- Add a utilities-kit module only when it is free of app concepts, with its tests next to the others.
