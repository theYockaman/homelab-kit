# workspace-info

Prints a small report about the workspace: the repository root, the Python version the runner uses, and the folders under `packages/`. It is a quick way to check that the bot runner works and which interpreter it picked.

## Usage

From the repository root:

```sh
uv run python scripts/bots.py run workspace-info
```

## Arguments

None. Extra arguments are ignored.

## Output

The report is printed as JSON and also saved as `report.json` in the run folder (`var/bots/workspace-info/<run-id>/`). For example:

```json
{
  "project_root": "/path/to/homelab_kit",
  "python": "3.12.15",
  "packages": ["homelab_kit", "utilities-kit"]
}
```

`packages` lists every folder directly under `packages/` whose name does not start with `.`, sorted by name. The exit code is 0 unless the bot fails, for example when `packages/` is missing.

## Dependencies and side effects

- Python standard library only.
- It reads folder names, never file contents or credentials.
- It writes only `report.json` in its run folder. No network access or external services.

## Folder contents

- [bot.json](bot.json) - The manifest.
- [main.py](main.py) - Builds, prints and saves the report.
