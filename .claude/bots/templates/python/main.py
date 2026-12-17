"""Starting point for a shared Homelab Kit bot."""

import os
from pathlib import Path


def main() -> int:
    """Write run artifacts to the runner-provided directory."""
    root = Path(os.environ["HOMELAB_KIT_PROJECT_ROOT"])
    output = Path(os.environ["HOMELAB_KIT_BOT_RUN_DIR"])
    print(f"Project: {root}")
    (output / "result.txt").write_text("Bot completed.\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
