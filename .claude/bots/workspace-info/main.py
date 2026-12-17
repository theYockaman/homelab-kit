"""Print a small workspace report without reading credentials or changing files."""

import json
import os
import sys
from pathlib import Path


def main() -> None:
    """Print and save a report in the current bot run directory."""
    root = Path(os.environ["HOMELAB_KIT_PROJECT_ROOT"])
    report = {
        "project_root": str(root),
        "python": sys.version.split()[0],
        "packages": sorted(
            path.name
            for path in (root / "packages").iterdir()
            if path.is_dir() and not path.name.startswith(".")
        ),
    }
    text = json.dumps(report, indent=2) + "\n"
    (Path(os.environ["HOMELAB_KIT_BOT_RUN_DIR"]) / "report.json").write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
