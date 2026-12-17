"""Check parameter annotations and class/function docstrings across the workspace.

Run ``python scripts/check_python_contracts.py`` from the repository root.
Generated build/cache directories are excluded. Implicit ``self``/``cls``
parameters are exempt; lambdas cannot carry annotations or docstrings in Python.
"""

from __future__ import annotations

import argparse
import ast
from collections.abc import Iterator, Sequence
from pathlib import Path

EXCLUDED = {
    ".git",
    ".venv",
    "venv",
    "build",
    "dist",
    "__pycache__",
    "node_modules",
    ".ruff_cache",
    ".pytest_cache",
    ".mypy_cache",
}


def python_files(root: Path) -> Iterator[Path]:
    """Yield authored Python files under root, skipping generated directories."""
    for path in sorted(root.rglob("*.py")):
        if not EXCLUDED.intersection(path.relative_to(root).parts):
            yield path


def check_file(path: Path) -> list[str]:
    """Report syntax, missing parameter types, and missing definition docstrings."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    except (SyntaxError, UnicodeError) as exc:
        return [f"{path}: {exc}"]
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    problems: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        location = f"{path}:{node.lineno}: {node.name}"
        if not ast.get_docstring(node):
            problems.append(f"{location} has no docstring")
        if isinstance(node, ast.ClassDef):
            continue
        args = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        if node.args.vararg:
            args.append(node.args.vararg)
        if node.args.kwarg:
            args.append(node.args.kwarg)
        is_method = isinstance(parents.get(node), ast.ClassDef)
        for index, argument in enumerate(args):
            if is_method and index == 0 and argument.arg in {"self", "cls"}:
                continue
            if argument.annotation is None:
                problems.append(f"{location} parameter {argument.arg!r} has no type")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Check a workspace directory and return a nonzero status for missing contracts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root", nargs="?", type=Path, default=Path(__file__).resolve().parents[1]
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"Not a directory: {root}")
    files = list(python_files(root))
    problems = [problem for path in files for problem in check_file(path)]
    for problem in problems:
        print(problem)
    print(
        f"Checked {len(files)} Python files; {len(problems)} missing or invalid contracts."
    )
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
