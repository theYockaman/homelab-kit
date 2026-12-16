"""Inventory TODO, FIXME and HACK markers in authored source and documentation."""

import argparse
import json
import os
import re
from collections import Counter
from pathlib import Path

EXCLUDED = {".git", ".venv", "venv", "node_modules", "var", "dist", "build",
            "__pycache__", ".pytest_cache", ".ruff_cache", ".next"}
EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".md", ".sh", ".ps1", ".yaml", ".yml"}
MARKER = re.compile(r"\b(TODO|FIXME|HACK)\b(?:\([^\n)]*\))?\s*:")


def collect(scope: Path, root: Path) -> dict:
    """Collect marker locations only, avoiding copying potentially sensitive line text."""
    findings = []
    scanned = 0
    for directory, names, filenames in os.walk(scope, followlinks=False):
        names[:] = sorted(name for name in names if name not in EXCLUDED
                          and not (Path(directory) / name).is_symlink())
        for name in sorted(filenames):
            path = Path(directory) / name
            if path.suffix.lower() not in EXTENSIONS or path.is_symlink():
                continue
            scanned += 1
            for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                for match in MARKER.finditer(line):
                    findings.append({"file": path.relative_to(root).as_posix(),
                                     "line": number, "marker": match[1]})
    return {"files_scanned": scanned,
            "counts": dict(sorted(Counter(item["marker"] for item in findings).items())),
            "findings": findings}


def main() -> int:
    """Save an inventory and optionally enforce a zero-marker policy."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=".")
    parser.add_argument("--fail-on-findings", action="store_true")
    args = parser.parse_args()
    root = Path(os.environ["HOMELAB_KIT_PROJECT_ROOT"]).resolve()
    scope = (root / args.path).resolve()
    if not scope.is_relative_to(root) or not scope.is_dir():
        parser.error("Scope must be an existing directory inside the project")
    report = collect(scope, root)
    (Path(os.environ["HOMELAB_KIT_BOT_RUN_DIR"]) / "todos.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Scanned {report['files_scanned']} files; {len(report['findings'])} markers. "
          "See todos.json for locations.")
    return int(args.fail_on_findings and bool(report["findings"]))


if __name__ == "__main__":
    raise SystemExit(main())
