"""Check local file destinations in Markdown inline links and reference definitions."""

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

EXCLUDED = {".git", ".venv", "venv", "node_modules", "var", "dist", "build",
            "__pycache__", ".pytest_cache", ".ruff_cache", ".next"}
LINK = re.compile(r'!?\[[^\]\n]*\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+"[^"\n]*")?\s*\)'
                  r'|^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*(<[^>\n]+>|\S+)', re.MULTILINE)


def destinations(text: str) -> list[tuple[int, str]]:
    """Extract common Markdown destinations outside fenced and inline code."""
    cleaned = []
    fence = None
    for line in text.splitlines(keepends=True):
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            cleaned.append("\n")
        elif fence:
            cleaned.append("\n")
        else:
            cleaned.append(re.sub(r"(`+).*?\1", "", line))
    content = "".join(cleaned)
    return [(content.count("\n", 0, match.start()) + 1,
             (match[1] or match[2]).strip("<>")) for match in LINK.finditer(content)]


def inspect(root: Path, scope: Path) -> dict:
    """Report missing or escaping local destinations without contacting the network."""
    findings = []
    checked = 0
    files = 0
    for directory, names, filenames in os.walk(scope, followlinks=False):
        names[:] = sorted(name for name in names if name not in EXCLUDED
                          and not (Path(directory) / name).is_symlink())
        for name in sorted(filenames):
            source = Path(directory) / name
            if source.suffix.lower() != ".md" or source.is_symlink():
                continue
            files += 1
            for line, link in destinations(source.read_text(encoding="utf-8-sig")):
                url = urlsplit(link)
                if url.scheme or url.netloc or not url.path:
                    continue
                checked += 1
                decoded = unquote(url.path)
                target = ((root / decoded.lstrip("/")) if decoded.startswith("/")
                          else (source.parent / decoded)).resolve()
                reason = ("outside_project" if not target.is_relative_to(root)
                          else "missing" if not target.exists() else None)
                if reason:
                    findings.append({"file": source.relative_to(root).as_posix(),
                                     "line": line, "destination": link, "reason": reason})
    return {"files_scanned": files, "local_links_checked": checked, "findings": findings}


def main() -> int:
    """Write a JSON report and fail when local link destinations are broken."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=".")
    args = parser.parse_args()
    root = Path(os.environ["HOMELAB_KIT_PROJECT_ROOT"]).resolve()
    scope = (root / args.path).resolve()
    if not scope.is_relative_to(root) or not scope.is_dir():
        parser.error("Scope must be an existing directory inside the project")
    report = inspect(root, scope)
    (Path(os.environ["HOMELAB_KIT_BOT_RUN_DIR"]) / "links.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Scanned {report['files_scanned']} Markdown files; "
          f"{len(report['findings'])} broken local destinations. See links.json.")
    return int(bool(report["findings"]))


if __name__ == "__main__":
    raise SystemExit(main())
