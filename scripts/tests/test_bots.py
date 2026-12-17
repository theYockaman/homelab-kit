"""Exercise shared bot validation and execution using isolated workspaces."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("shared_bots", Path(__file__).parents[1] / "bots.py")
assert SPEC is not None and SPEC.loader is not None
bots = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bots)


class BotTests(unittest.TestCase):
    """Verify runner behavior without executing application services."""

    def setUp(self) -> None:
        """Create an isolated bot registry."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / ".claude" / "bots" / "example"
        self.directory.mkdir(parents=True)
        self.manifest = {
            "version": 1,
            "name": "example",
            "description": "Test bot",
            "entrypoint": "main.py",
        }
        self.write_manifest()
        (self.directory / "main.py").write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "assert Path.cwd() == Path(os.environ['HOMELAB_KIT_PROJECT_ROOT'])\n"
            "assert Path(os.environ['HOMELAB_KIT_BOT_RUN_DIR']).is_dir()\n"
            "print(sys.argv[1])\n"
            "print('diagnostic', file=sys.stderr)\n"
            "sys.exit(int(sys.argv[2]))\n",
            encoding="utf-8",
        )

    def write_manifest(self) -> None:
        """Save the current test manifest."""
        (self.directory / "bot.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_execution_and_logs(self) -> None:
        """Preserve literal arguments, successful/failed statuses and distinct run directories."""
        bot = bots.discover(self.root)["example"]
        for code in (0, 7):
            self.assertEqual(bots.run_bot(self.root, bot, ["hello & world", str(code)]), code)
        runs = list((self.root / "var" / "bots" / "example").iterdir())
        self.assertEqual(len(runs), 2)
        statuses = set()
        for run in runs:
            metadata = json.loads((run / "run.json").read_text())
            statuses.add(metadata["status"])
            self.assertIn(metadata["exit_code"], (0, 7))
            self.assertIn("finished_at", metadata)
            self.assertEqual((run / "stdout.log").read_text().strip(), "hello & world")
            self.assertIn("diagnostic", (run / "stderr.log").read_text())
        self.assertEqual(statuses, {"succeeded", "failed"})

    def test_reject_invalid_manifests(self) -> None:
        """Reject invalid names, unsupported versions, absent files and escaped paths."""
        for field, value in (
            ("name", "other"),
            ("version", True),
            ("version", 2),
            ("entrypoint", "../outside.py"),
            ("entrypoint", "missing.py"),
            ("description", ""),
        ):
            with self.subTest(field=field, value=value):
                original = self.manifest[field]
                self.manifest[field] = value
                self.write_manifest()
                with self.assertRaises(ValueError):
                    bots.discover(self.root)
                self.manifest[field] = original

    def test_nested_template_is_not_discovered(self) -> None:
        """Leave templates out of the runnable registry."""
        template = self.root / ".claude" / "bots" / "templates" / "python"
        template.mkdir(parents=True)
        (template / "bot.json").write_text("invalid template", encoding="utf-8")
        self.assertEqual(list(bots.discover(self.root)), ["example"])


if __name__ == "__main__":
    unittest.main()
