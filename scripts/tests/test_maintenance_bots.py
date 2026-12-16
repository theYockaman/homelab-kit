"""Test maintenance bots against disposable repositories and runner environments."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class MaintenanceBotTests(unittest.TestCase):
    """Verify actual CLI reports, isolation and failure statuses."""

    def setUp(self) -> None:
        """Create a workspace and independent output directory."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "var" / "run"
        self.output.mkdir(parents=True)

    def run_bot(self, name: str, *args: str) -> subprocess.CompletedProcess:
        """Execute the real bot with the runner's environment contract."""
        return subprocess.run(
            [sys.executable, str(ROOT / ".claude" / "bots" / name / "main.py"), *args],
            env={**os.environ, "HOMELAB_KIT_PROJECT_ROOT": str(self.root),
                 "HOMELAB_KIT_BOT_RUN_DIR": str(self.output)},
            cwd=self.root, capture_output=True, text=True, check=False,
        )

    def test_markdown_links_and_exclusions(self) -> None:
        """Resolve encoded paths and references while ignoring code and generated files."""
        (self.root / "file name.md").write_text("# Heading\n")
        (self.root / "README.md").write_text(
            '[valid](file%20name.md#heading)\n[root](/file%20name.md)\n'
            '[remote](https://example.com)\n`[example](absent)`\n'
            '```md\n[example](absent)\n```\n'
            '[ref]: missing.md\n[escape](../outside.md)\n'
        )
        (self.output / "ignored.md").write_text("[bad](missing)\n")
        result = self.run_bot("docs-links")
        self.assertEqual(result.returncode, 1, result.stderr)
        report = json.loads((self.output / "links.json").read_text())
        self.assertEqual(report["local_links_checked"], 4)
        self.assertEqual([item["reason"] for item in report["findings"]],
                         ["missing", "outside_project"])
        self.assertEqual([item["line"] for item in report["findings"]], [8, 9])

    def test_marker_policy_and_scope(self) -> None:
        """Count owner-tagged markers, skip generated files and reject escaping scopes."""
        (self.root / "source.py").write_text("# TODO(owner): secret123\n# FIXME: bug\n")
        (self.output / "ignored.py").write_text("# HACK: generated\n")
        self.assertEqual(self.run_bot("todo-report").returncode, 0)
        text = (self.output / "todos.json").read_text()
        self.assertEqual(json.loads(text)["counts"], {"TODO": 1, "FIXME": 1})
        self.assertNotIn("secret123", text)
        self.assertEqual(self.run_bot("todo-report", "--fail-on-findings").returncode, 1)
        self.assertEqual(self.run_bot("todo-report", "..").returncode, 2)


if __name__ == "__main__":
    unittest.main()
