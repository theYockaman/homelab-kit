"""Exercise the card-worker bot against disposable .kanbn boards."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOT = ROOT / ".claude" / "bots" / "card-worker" / "main.py"

INDEX = """---
startedColumns:
  - 'In Progress'
completedColumns:
  - Done
---

# Test

## Backlog

- [later-thing](tasks/later-thing.md)
- [m2-thing](tasks/m2-thing.md)

## Todo

- [needs-base](tasks/needs-base.md)
- [base](tasks/base.md)

## In Progress

## Done

- [shipped](tasks/shipped.md)"""


def card(title: str, tags: list[str], subtasks: list[str], accept: list[str],
         requires: list[str] = (), progress: str = "0", extra: str = "") -> str:
    """Render a card in the board's template, with LF endings."""
    tag_lines = "".join(f"  - {tag}\n" for tag in tags)
    subs = "".join(f"- [{'x' if s.startswith('!') else ' '}] {s.lstrip('!')}\n"
                   for s in subtasks)
    acc = "".join(f"- [{'x' if a.startswith('!') else ' '}] {a.lstrip('!')}\n" for a in accept)
    rel = "".join(f"- [requires {r}]({r}.md)\n" for r in requires)
    return (f"---\n{extra}created: 2026-11-18T23:00:00.000Z\nupdated: 2026-11-18T23:00:00.000Z\n"
            f"assigned: ''\nprogress: {progress}\ntags:\n{tag_lines}---\n\n# {title}\n\n"
            f"Goal.\n\n## Sub-tasks\n\n{subs}\n## Acceptance criteria\n\n{acc}\n"
            f"## Tests\n\n- `pytest tests/test_{title}.py`\n\n## Relations\n\n{rel}")


class CardWorkerTests(unittest.TestCase):
    """Verify picking, claiming, ticking, completing and releasing cards."""

    def setUp(self) -> None:
        """Create a small board with a dependency chain and mixed line endings."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.output = self.root / "var" / "run"
        self.output.mkdir(parents=True)
        tasks = self.root / ".kanbn" / "tasks"
        tasks.mkdir(parents=True)
        (self.root / ".kanbn" / "index.md").write_bytes(INDEX.encode())
        cards = {
            "needs-base": card("needs-base", ["m1", "P1"], ["one"], ["works"],
                               requires=["base"]),
            "base": card("base", ["m1", "P1"], ["!done already", "write code"],
                         ["it passes"], progress="0.33"),
            "later-thing": card("later-thing", ["later", "P0"], ["x"], ["y"]),
            "m2-thing": card("m2-thing", ["m2", "P2"], ["x"], ["y"]),
            "shipped": card("shipped", ["m1"], ["!a"], ["!b"], progress="1",
                            extra="completed: 2026-11-19T00:00:00.000Z\n"),
        }
        for name, text in cards.items():
            data = text.replace("\n", "\r\n") if name == "base" else text
            (tasks / f"{name}.md").write_bytes(data.encode())

    def run_bot(self, *args: str) -> subprocess.CompletedProcess:
        """Execute the real bot with the runner's environment contract."""
        env = {**os.environ, "HOMELAB_KIT_PROJECT_ROOT": str(self.root),
               "HOMELAB_KIT_BOT_RUN_DIR": str(self.output)}
        env.pop("CARD_WORKER", None)
        return subprocess.run([sys.executable, str(BOT), *args], env=env, cwd=self.root,
                              capture_output=True, text=True, check=False)

    def result(self) -> dict:
        """Return the JSON artifact of the last run."""
        return json.loads((self.output / "card-worker.json").read_text(encoding="utf-8"))

    def card_text(self, name: str) -> str:
        """Read a card file as raw text, keeping line endings."""
        return (self.root / ".kanbn" / "tasks" / f"{name}.md").read_bytes().decode()

    def column_of(self, name: str) -> str:
        """Return which index column lists a card."""
        column = ""
        for line in (self.root / ".kanbn" / "index.md").read_text().splitlines():
            if line.startswith("## "):
                column = line[3:]
            elif f"[{name}]" in line:
                return column
        return ""

    def test_check_passes_and_read_only_commands_change_nothing(self) -> None:
        """A consistent board has no problems, and board/next/show leave files untouched."""
        before = {p: p.read_bytes() for p in (self.root / ".kanbn").rglob("*.md")}
        for command in (["check"], ["board"], ["next"], ["show", "base"]):
            result = self.run_bot(*command)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, {p: p.read_bytes() for p in (self.root / ".kanbn").rglob("*.md")})

    def test_next_offers_ready_prerequisite_of_blocked_card(self) -> None:
        """The first Todo card is blocked, so its unblocked prerequisite is picked."""
        self.run_bot("next")
        self.assertEqual(self.result()["next"], "base")
        self.assertIn("prerequisite of needs-base", self.result()["reason"])

    def test_start_enforces_dependencies_and_one_card_per_worker(self) -> None:
        """Blocked cards and a second claim are refused; another worker may claim."""
        refused = self.run_bot("start", "needs-base")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("requires unfinished cards: base", refused.stderr)
        self.assertEqual(self.run_bot("start", "base").returncode, 0)
        self.assertEqual(self.column_of("base"), "In Progress")
        text = self.card_text("base")
        self.assertIn("assigned: 'claude'\r\n", text)
        self.assertRegex(text, r"^---\r\nstarted: 2026-")
        self.assertIn("## Work log\r\n\r\n- ", text)
        self.assertNotIn("\n", text.replace("\r\n", ""))  # no bare LF in a CRLF card
        second = self.run_bot("start", "m2-thing")
        self.assertEqual(second.returncode, 1)
        self.assertIn("already holds base", second.stderr)
        stolen = self.run_bot("start", "base", "--as", "codex")
        self.assertEqual(stolen.returncode, 1)
        self.assertIn("claimed by 'claude'", stolen.stderr)
        self.assertEqual(self.run_bot("start", "m2-thing", "--as", "codex").returncode, 0)
        self.run_bot("next")
        self.assertEqual(self.result()["next"], "base")
        self.assertIn("resume", self.result()["reason"])
        self.run_bot("check")
        self.assertEqual(self.result()["problems"], [])

    def test_tick_requires_unique_match_and_updates_progress(self) -> None:
        """Ambiguous or missing items are refused; ticks recompute progress."""
        self.run_bot("start", "base")
        self.assertEqual(self.run_bot("tick", "base", "zzz").returncode, 1)
        self.assertEqual(self.run_bot("tick", "base", "write").returncode, 0)
        self.assertIn("progress: 0.67\r\n", self.card_text("base"))
        self.run_bot("tick", "base", "write", "--undo")
        self.assertIn("progress: 0.33\r\n", self.card_text("base"))

    def test_complete_requires_all_items_and_evidence_then_unblocks(self) -> None:
        """Done needs every box and a note; afterwards the dependent card is next."""
        self.run_bot("start", "base")
        self.run_bot("tick", "base", "write code")
        open_item = self.run_bot("complete", "base", "--note", "tests green")
        self.assertEqual(open_item.returncode, 1)
        self.assertIn("Acceptance criteria: it passes", open_item.stderr)
        self.run_bot("tick", "base", "it passes")
        self.assertEqual(self.run_bot("complete", "base").returncode, 1)  # no --note
        done = self.run_bot("complete", "base", "--note", "pytest: 3 passed")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.column_of("base"), "Done")
        text = self.card_text("base")
        self.assertIn("progress: 1\r\n", text)
        self.assertIn("assigned: ''\r\n", text)
        self.assertIn("completed: 2026-", text)
        self.assertIn("Done (claude): pytest: 3 passed", text)
        self.run_bot("next")
        self.assertEqual(self.result()["next"], "needs-base")
        self.run_bot("check")
        self.assertEqual(self.result()["problems"], [])

    def test_force_complete_records_open_items(self) -> None:
        """A forced completion says how many items were still open."""
        self.run_bot("start", "base")
        self.run_bot("complete", "base", "--force", "--note", "rest moved to m2-thing")
        self.assertEqual(self.result()["forced_open_items"],
                         ["Sub-tasks: write code", "Acceptance criteria: it passes"])
        self.assertIn("Forced with 2 open item(s).", self.card_text("base"))

    def test_release_and_needs_human_parking(self) -> None:
        """Release returns a card to Todo; a parked card is skipped until restarted."""
        self.run_bot("start", "base")
        self.assertEqual(self.run_bot("release", "base", "--reason", "blocked").returncode, 0)
        self.assertEqual(self.column_of("base"), "Todo")
        self.run_bot("start", "base")
        parked = self.run_bot("release", "base", "--needs-human", "--to", "In Progress",
                              "--reason", "needs the GPU box")
        self.assertEqual(parked.returncode, 0, parked.stderr)
        self.assertEqual(self.column_of("base"), "In Progress")
        self.assertIn("  - needs-human\r\n", self.card_text("base"))
        self.run_bot("next")
        self.assertEqual(self.result()["next"], "m2-thing")  # Todo blocked -> Backlog by milestone
        self.run_bot("board")
        self.assertEqual(self.result()["parked"], ["base"])
        self.run_bot("start", "base")
        self.assertNotIn("  - needs-human", self.card_text("base"))

    def test_backlog_ranked_by_milestone_before_priority(self) -> None:
        """m2 P2 outranks a later P0 when Todo has nothing ready."""
        self.run_bot("next", "--backlog")
        self.assertEqual(self.result()["next"], "base")
        shutil.rmtree(self.root / ".kanbn" / "tasks")
        (self.root / ".kanbn" / "tasks").mkdir()
        index = INDEX.replace("- [needs-base](tasks/needs-base.md)\n- [base](tasks/base.md)\n", "")
        (self.root / ".kanbn" / "index.md").write_text(index.replace("\n- [shipped]", "\n"))
        for name, tags in (("later-thing", ["later", "P0"]), ("m2-thing", ["m2", "P2"])):
            (self.root / ".kanbn" / "tasks" / f"{name}.md").write_text(
                card(name, tags, ["x"], ["y"]))
        self.run_bot("next")
        self.assertEqual(self.result()["next"], "m2-thing")

    def test_check_reports_inconsistencies(self) -> None:
        """Orphan files, missing cards, unknown requirements and bad Done progress fail."""
        tasks = self.root / ".kanbn" / "tasks"
        (tasks / "orphan.md").write_text(card("orphan", [], [], []))
        (tasks / "later-thing.md").unlink()
        (tasks / "m2-thing.md").write_text(card("m2-thing", [], ["x"], ["y"], requires=["ghost"]))
        (tasks / "shipped.md").write_text(card("shipped", [], ["a"], ["b"], progress="0.5"))
        result = self.run_bot("check")
        self.assertEqual(result.returncode, 1)
        problems = "\n".join(self.result()["problems"])
        for expected in ("orphan: card file is not on the board",
                         "later-thing: in index.md but tasks/later-thing.md is missing",
                         "m2-thing: requires unknown card ghost",
                         "shipped: Done but progress is 0.5"):
            self.assertIn(expected, problems)

    def test_unknown_card_suggests_matches(self) -> None:
        """A partial id is refused with close matches."""
        result = self.run_bot("show", "thing")
        self.assertEqual(result.returncode, 1)
        self.assertIn("later-thing", result.stderr)

    def test_real_board_round_trips_byte_for_byte(self) -> None:
        """Loading and saving the repository's board changes no bytes."""
        source = ROOT / ".kanbn"
        if not (source / "index.md").is_file():
            self.skipTest("no repository board")
        shutil.copytree(source, self.root / "copy" / ".kanbn")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import main; from pathlib import Path;"
                "b = main.Board.load(Path(sys.argv[2])); b.save();"
                "[c.save() for c in b.cards.values()]")
        subprocess.run([sys.executable, "-c", code, str(BOT.parent), str(self.root / "copy")],
                       check=True)
        for path in source.rglob("*.md"):
            copy = self.root / "copy" / ".kanbn" / path.relative_to(source)
            self.assertEqual(path.read_bytes(), copy.read_bytes(), path.name)


if __name__ == "__main__":
    unittest.main()
