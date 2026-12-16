"""Run the existing repository contract checker through the shared bot runner."""

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    """Forward arguments and preserve the checker's exit code."""
    root = Path(os.environ["HOMELAB_KIT_PROJECT_ROOT"])
    return subprocess.call(
        [sys.executable, str(root / "scripts" / "check_python_contracts.py"), *sys.argv[1:]],
        cwd=root,
    )


if __name__ == "__main__":
    raise SystemExit(main())
