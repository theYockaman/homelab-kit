# python-contracts

Runs the repository's Python contract checker ([scripts/check_python_contracts.py](../../../scripts/check_python_contracts.py)) through the shared bot runner, so its output and exit code are kept in a run folder. The checker reports every class or function without a docstring, every parameter without a type annotation (except `self` and `cls` on methods), and every file that does not parse.

## Usage

From the repository root:

```sh
uv run python scripts/bots.py run python-contracts            # the whole repository
uv run python scripts/bots.py run python-contracts -- scripts # one folder
uv run python scripts/bots.py run python-contracts -- packages/utilities-kit/src
```

## Arguments

Every argument is passed unchanged to the checker. It takes one optional positional argument: the directory to scan. A relative path is resolved from the repository root, because bots start there. Without one, it scans the whole repository. A path that is not a directory is a usage error (exit 2).

## Output

- `stdout.log` lists one problem per line (`<path>:<line>: <name> has no docstring` or `... parameter 'x' has no type`) and ends with `Checked N Python files; M missing or invalid contracts.`
- The bot writes no other artifacts. `run.json` holds the status and exit code.
- Exit 0 when nothing is missing, 1 when any contract is missing or a file does not parse.

## Dependencies and side effects

- Python 3.11+ and the standard library only. It uses the runner's interpreter.
- It reads `.py` files and changes nothing. Folders named `.git`, `.venv`, `venv`, `build`, `dist`, `__pycache__`, `node_modules`, `.ruff_cache`, `.pytest_cache` and `.mypy_cache` are skipped at any depth.
- No network access or external services.

## Folder contents

- [bot.json](bot.json) - The manifest (`name`, `description`, `entrypoint`).
- [main.py](main.py) - Starts the checker with `sys.executable` from the repository root and returns its exit code.
