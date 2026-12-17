# todo-report

Inventory TODO, FIXME and HACK marker locations in source and documentation.

```sh
uv run python scripts/bots.py run todo-report
```

Arguments: optional directory (default `.`), and `--fail-on-findings`. Scope must remain in the project.

Writes `todos.json` with counts and file/line/marker locations. Scans Python, JS/TS/JSX/TSX, Markdown, shell, PowerShell and YAML. Matches uppercase markers followed by a colon, optionally with an owner in parentheses. This is a textual inventory: strings and example snippets can match too. It deliberately omits line contents. Generated directories and symbolic links are skipped. Default exit 0; `--fail-on-findings` returns 1 if any markers exist.

Requires Python 3.11+ standard library only. No external services, installations, or source changes. All output goes to the runner-provided directory under `var/bots/`. Invalid arguments or unreadable input fail the run.
