"""Pick, claim, track and finish .kanbn board cards one at a time.

The board is `.kanbn/index.md` (columns as `## ` headings, one `- [id](tasks/id.md)`
line per card) plus one Markdown card per task in `.kanbn/tasks/`. This bot is the
only thing that moves cards between columns, so the WIP limit of one card per worker,
the dependency check and the "every box ticked before Done" rule hold for both
Codex and Claude. It edits the board in place and changes nothing else.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

BACKLOG, TODO, DOING, DONE = "Backlog", "Todo", "In Progress", "Done"
TRACKED = ("Sub-tasks", "Acceptance criteria")
WORK_LOG = "Work log"
PARKED = "needs-human"
# Backlog rank, first to last. Tag each card with one; rename these to match .kanbn/plan.md.
MILESTONES = ("m1", "m2", "m3", "hardening", "later")
DEFAULT_WORKER = "claude"
CARD_LINE = re.compile(r"^- \[(?P<id>[^\]]+)\]\(tasks/(?P=id)\.md\)\s*$")
REQUIRES = re.compile(r"\[requires (?P<id>[a-z0-9-]+)\]")
CHECKBOX = re.compile(r"^(?P<lead>\s*[-*] \[)(?P<mark>[ xX])(?P<rest>\]\s+(?P<text>.*))$")


class BoardError(Exception):
    """A refused board operation, reported to the caller with exit code 1."""


def read_lines(path: Path) -> tuple[list[str], str, bool]:
    """Read a file as lines plus its newline style and whether it ends with one."""
    text = path.read_bytes().decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.splitlines(), newline, text.endswith(("\n", "\r"))


def write_lines(path: Path, lines: list[str], newline: str, final: bool) -> None:
    """Write lines back with the file's original newline style and ending."""
    path.write_bytes((newline.join(lines) + (newline if final else "")).encode("utf-8"))


def now() -> str:
    """Return the current UTC time in the board's timestamp format."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def today() -> str:
    """Return today's local date for work-log entries."""
    return datetime.now().astimezone().strftime("%Y-%m-%d")


@dataclass
class Card:
    """One task file: frontmatter lines, body lines and derived checklist state."""

    id: str
    path: Path
    front: list[str]
    body: list[str]
    column: str = ""
    newline: str = "\n"
    final: bool = True

    @classmethod
    def load(cls, path: Path) -> Card:
        """Split a card into frontmatter and body without reformatting either."""
        lines, newline, final = read_lines(path)
        if not lines or lines[0].strip() != "---" or "---" not in [x.strip() for x in lines[1:]]:
            raise BoardError(f"{path.name}: missing YAML frontmatter")
        end = 1 + [x.strip() for x in lines[1:]].index("---")
        return cls(path.stem, path, lines[1:end], lines[end + 1:], newline=newline, final=final)

    def save(self) -> None:
        """Write the card back with its original structure and line endings."""
        write_lines(self.path, ["---", *self.front, "---", *self.body], self.newline, self.final)

    def get(self, key: str) -> str:
        """Read a scalar frontmatter value, unquoted; empty when absent."""
        for line in self.front:
            if line.startswith(f"{key}:"):
                return line.split(":", 1)[1].strip().strip("'\"")
        return ""

    def set(self, key: str, value: str | float) -> None:
        """Replace or insert a scalar frontmatter value, keeping key order stable."""
        rendered = f"'{value}'" if key == "assigned" else str(value)
        for index, line in enumerate(self.front):
            if line.startswith(f"{key}:"):
                self.front[index] = f"{key}: {rendered}"
                return
        self.front.insert(0, f"{key}: {rendered}")

    @property
    def tags(self) -> list[str]:
        """Return the tag list from frontmatter."""
        tags, inside = [], False
        for line in self.front:
            if line.startswith("tags:"):
                inside = True
            elif inside and line.lstrip().startswith("- "):
                tags.append(line.strip()[2:].strip())
            elif inside:
                break
        return tags

    def add_tag(self, tag: str) -> None:
        """Append a tag to the frontmatter tag list if it is missing."""
        if tag in self.tags:
            return
        if not any(line.startswith("tags:") for line in self.front):
            self.front.append("tags:")
        at = next(i for i, line in enumerate(self.front) if line.startswith("tags:")) + 1
        while at < len(self.front) and self.front[at].lstrip().startswith("- "):
            at += 1
        self.front.insert(at, f"  - {tag}")

    def remove_tag(self, tag: str) -> None:
        """Remove a tag from the frontmatter tag list."""
        self.front = [line for line in self.front if line.strip() != f"- {tag}"]

    @property
    def title(self) -> str:
        """Return the first H1 heading, or the id."""
        return next((line[2:].strip() for line in self.body if line.startswith("# ")), self.id)

    def section_spans(self) -> dict[str, tuple[int, int]]:
        """Map each `## ` heading to its [start, end) body line range."""
        heads = [(i, line[3:].strip()) for i, line in enumerate(self.body)
                 if line.startswith("## ")]
        spans = {}
        for n, (start, name) in enumerate(heads):
            end = heads[n + 1][0] if n + 1 < len(heads) else len(self.body)
            spans.setdefault(name, (start, end))
        return spans

    def section(self, name: str) -> list[str]:
        """Return the lines under one heading, without the heading."""
        span = self.section_spans().get(name)
        return self.body[span[0] + 1:span[1]] if span else []

    def checklist(self) -> dict[str, list[tuple[bool, str]]]:
        """Return (done, text) checkbox items for each tracked section."""
        result = {}
        for name in TRACKED:
            items = []
            for line in self.section(name):
                match = CHECKBOX.match(line)
                if match:
                    items.append((match["mark"] in "xX", match["text"].strip()))
            result[name] = items
        return result

    def progress(self) -> float:
        """Return the ticked share of tracked checkboxes, as the board's 0-1 progress."""
        items = [done for section in self.checklist().values() for done, _ in section]
        return round(sum(items) / len(items), 2) if items else 0.0

    def requires(self) -> list[str]:
        """Return card ids this card lists as `requires` under Relations."""
        return REQUIRES.findall("\n".join(self.section("Relations")))

    def tick(self, needle: str, undo: bool = False) -> str:
        """Tick (or untick) the single tracked checkbox whose text contains needle."""
        spans = self.section_spans()
        hits = []
        for name in TRACKED:
            if name not in spans:
                continue
            start, end = spans[name]
            for index in range(start + 1, end):
                match = CHECKBOX.match(self.body[index])
                if match and needle.lower() in match["text"].lower():
                    hits.append(index)
        if len(hits) != 1:
            found = "no" if not hits else f"{len(hits)}"
            raise BoardError(f"{self.id}: {found} tracked checkboxes match {needle!r}; "
                             "use a longer, unique piece of the item text")
        match = CHECKBOX.match(self.body[hits[0]])
        self.body[hits[0]] = f"{match['lead']}{' ' if undo else 'x'}{match['rest']}"
        return match["text"].strip()

    def log(self, message: str) -> None:
        """Append a dated entry to the Work log section, creating it before Relations."""
        entry = f"- {today()}: {message.strip()}"
        spans = self.section_spans()
        if WORK_LOG in spans:
            start, end = spans[WORK_LOG]
            while end > start + 1 and not self.body[end - 1].strip():
                end -= 1
            self.body.insert(end, entry)
            return
        block = [f"## {WORK_LOG}", "", entry, ""]
        if "Relations" in spans:
            at = spans["Relations"][0]
            self.body[at:at] = block
        else:
            while self.body and not self.body[-1].strip():
                self.body.pop()
            self.body += ["", *block[:-1]]


@dataclass
class Board:
    """The index file plus every card it links to."""

    root: Path
    preamble: list[str] = field(default_factory=list)
    columns: dict[str, list[str]] = field(default_factory=dict)
    extra: dict[str, list[str]] = field(default_factory=dict)
    cards: dict[str, Card] = field(default_factory=dict)
    newline: str = "\n"
    final: bool = True

    @property
    def index_path(self) -> Path:
        """Return the board index location."""
        return self.root / ".kanbn" / "index.md"

    @classmethod
    def load(cls, root: Path) -> Board:
        """Parse the index into ordered columns and load each linked card."""
        board = cls(root)
        if not board.index_path.is_file():
            raise BoardError(f"no board at {board.index_path}")
        current = None
        lines, board.newline, board.final = read_lines(board.index_path)
        for line in lines:
            if line.startswith("## "):
                current = line[3:].strip()
                board.columns.setdefault(current, [])
                board.extra.setdefault(current, [])
            elif current is None:
                board.preamble.append(line)
            elif match := CARD_LINE.match(line.strip()):
                board.columns[current].append(match["id"])
            elif line.strip():
                board.extra[current].append(line)
        for column, ids in board.columns.items():
            for card_id in ids:
                path = root / ".kanbn" / "tasks" / f"{card_id}.md"
                if path.is_file() and card_id not in board.cards:
                    card = Card.load(path)
                    card.column = column
                    board.cards[card_id] = card
        return board

    def save(self) -> None:
        """Write the index back, one card link per line, columns in their original order."""
        lines = list(self.preamble)
        while lines and not lines[-1].strip():
            lines.pop()
        for column, ids in self.columns.items():
            lines += ["", f"## {column}"]
            body = [f"- [{card_id}](tasks/{card_id}.md)" for card_id in ids] + self.extra.get(column, [])
            if body:  # an empty column is just its heading, so a hand-written board round-trips unchanged
                lines += ["", *body]
        write_lines(self.index_path, lines, self.newline, self.final)

    def card(self, card_id: str) -> Card:
        """Return a card by id or refuse with the closest matches."""
        if card_id in self.cards:
            return self.cards[card_id]
        close = [known for known in self.cards if card_id in known]
        hint = f"; did you mean {', '.join(close[:5])}?" if close else ""
        raise BoardError(f"unknown card {card_id!r}{hint}")

    def move(self, card: Card, column: str, top: bool = False) -> None:
        """Move a card's index line to another column."""
        if column not in self.columns:
            raise BoardError(f"board has no {column!r} column")
        self.columns[card.column].remove(card.id)
        if top:
            self.columns[column].insert(0, card.id)
        else:
            self.columns[column].append(card.id)
        card.column = column

    def blockers(self, card: Card) -> list[str]:
        """Return required card ids that are not Done yet (unknown ids count as blockers)."""
        return [dep for dep in card.requires()
                if dep not in self.cards or self.cards[dep].column != DONE]

    def mine(self, worker: str) -> list[Card]:
        """Return In Progress cards claimed by this worker."""
        return [self.cards[c] for c in self.columns.get(DOING, [])
                if c in self.cards and self.cards[c].get("assigned") == worker]

    def rank(self, card: Card) -> tuple[int, int]:
        """Order Backlog cards by milestone, then priority tag."""
        tags = card.tags
        milestone = next((i for i, m in enumerate(MILESTONES) if m in tags), len(MILESTONES))
        priority = next((int(t[1]) for t in tags if re.fullmatch(r"P\d", t)), 9)
        return milestone, priority

    def pick(self, worker: str, backlog: bool) -> tuple[Card | None, str]:
        """Choose exactly one card to work on next and say why."""
        claimed = self.mine(worker)
        if claimed:
            return claimed[0], f"resume: you already hold {claimed[0].id} (one card at a time)"
        for card_id in self.columns.get(DOING, []):
            card = self.cards.get(card_id)
            if card and not card.get("assigned") and PARKED not in card.tags:
                return card, "finish first: In Progress with no owner"
        candidates = [self.cards[c] for c in self.columns.get(TODO, [])
                      if c in self.cards and PARKED not in self.cards[c].tags]
        if backlog or not any(not self.blockers(c) for c in candidates):
            ranked = sorted((self.cards[c] for c in self.columns.get(BACKLOG, [])
                             if c in self.cards and PARKED not in self.cards[c].tags),
                            key=self.rank)
            candidates += ranked
        for card in candidates:
            if not self.blockers(card):
                return card, f"next ready card in {card.column}"
            prerequisite = self.ready_prerequisite(card, set())
            if prerequisite:
                return prerequisite, f"prerequisite of {card.id}, which is blocked"
        return None, "no unblocked card: every candidate waits on unfinished work"

    def ready_prerequisite(self, card: Card, seen: set[str]) -> Card | None:
        """Walk `requires` links depth-first to an unclaimed, unblocked unfinished card."""
        for dep in self.blockers(card):
            target = self.cards.get(dep)
            if target is None or dep in seen:
                continue
            seen.add(dep)
            if (target.column == DOING and target.get("assigned")) or PARKED in target.tags:
                continue
            if not self.blockers(target):
                return target
            deeper = self.ready_prerequisite(target, seen)
            if deeper:
                return deeper
        return None

    def problems(self) -> list[str]:
        """Return consistency problems between the index and the card files."""
        issues = []
        listed = [c for ids in self.columns.values() for c in ids]
        for card_id in sorted({c for c in listed if listed.count(c) > 1}):
            issues.append(f"{card_id}: listed more than once in index.md")
        for card_id in listed:
            if card_id not in self.cards:
                issues.append(f"{card_id}: in index.md but tasks/{card_id}.md is missing")
        tasks = self.root / ".kanbn" / "tasks"
        for path in sorted(tasks.glob("*.md")):
            if path.stem not in listed:
                issues.append(f"{path.stem}: card file is not on the board")
        for card in self.cards.values():
            for dep in card.requires():
                if dep not in self.cards:
                    issues.append(f"{card.id}: requires unknown card {dep}")
            if card.column == DONE and card.get("progress") not in ("1", "1.0"):
                issues.append(f"{card.id}: Done but progress is {card.get('progress') or '-'}")
            if card.column == DOING and not card.get("started"):
                issues.append(f"{card.id}: In Progress without a started date")
            if card.column != DOING and card.get("assigned"):
                issues.append(f"{card.id}: claimed by {card.get('assigned')} but in {card.column}")
        owners: dict[str, list[str]] = {}
        for card_id in self.columns.get(DOING, []):
            owner = self.cards[card_id].get("assigned") if card_id in self.cards else ""
            if owner:
                owners.setdefault(owner, []).append(card_id)
        for owner, ids in owners.items():
            if len(ids) > 1:
                issues.append(f"{owner}: holds {len(ids)} In Progress cards ({', '.join(ids)})")
        return issues


def describe(board: Board, card: Card) -> dict:
    """Return a JSON-ready summary of one card's state and remaining work."""
    lists = card.checklist()
    return {
        "id": card.id,
        "title": card.title,
        "column": card.column,
        "path": card.path.relative_to(board.root).as_posix(),
        "assigned": card.get("assigned"),
        "progress": card.progress(),
        "tags": card.tags,
        "requires": {dep: board.cards[dep].column if dep in board.cards else "missing"
                     for dep in card.requires()},
        "blocked_by": board.blockers(card),
        "open": {name: [text for done, text in items if not done]
                 for name, items in lists.items()},
        "counts": {name: [sum(d for d, _ in items), len(items)] for name, items in lists.items()},
    }


def print_card(info: dict, card: Card | None = None) -> None:
    """Print a card summary for a human or an assistant to act on."""
    print(f"{info['id']}  [{info['column']}]  {info['title']}")
    print(f"  file: {info['path']}")
    print(f"  tags: {', '.join(info['tags']) or '-'}   owner: {info['assigned'] or '-'}   "
          f"progress: {info['progress']:.0%}")
    for name, (done, total) in info["counts"].items():
        print(f"  {name}: {done}/{total} ticked")
        for text in info["open"][name]:
            print(f"    [ ] {text}")
    if info["requires"]:
        print("  requires: " + ", ".join(f"{k} ({v})" for k, v in info["requires"].items()))
    if card is not None:
        tests = [line for line in card.section("Tests") if line.strip()]
        if tests:
            print("  tests named on the card:")
            for line in tests:
                print(f"    {line.strip()}")


def touch(card: Card) -> None:
    """Refresh a card's progress and updated timestamp."""
    value = 1.0 if card.column == DONE else card.progress()
    card.set("progress", int(value) if value in (0, 1) else value)
    card.set("updated", now())


def command_board(board: Board, args: argparse.Namespace) -> dict:
    """Summarize the columns, current claims and the next pick."""
    for column, ids in board.columns.items():
        print(f"{column}: {len(ids)}")
    doing = [describe(board, board.cards[c]) for c in board.columns.get(DOING, [])
             if c in board.cards]
    for info in doing:
        print(f"  in progress: {info['id']} (owner: {info['assigned'] or '-'}, "
              f"{info['progress']:.0%})")
    parked = [c.id for c in board.cards.values() if PARKED in c.tags]
    for card_id in parked:
        print(f"  parked ({PARKED}): {card_id}")
    card, reason = board.pick(args.worker, args.backlog)
    print(f"next for {args.worker}: {card.id if card else '-'} ({reason})")
    return {"columns": {k: len(v) for k, v in board.columns.items()}, "in_progress": doing,
            "parked": parked, "next": card.id if card else None, "reason": reason}


def command_next(board: Board, args: argparse.Namespace) -> dict:
    """Show the single card this worker should work on now."""
    card, reason = board.pick(args.worker, args.backlog)
    if card is None:
        print(reason)
        return {"next": None, "reason": reason}
    print(f"Work on: {card.id} ({reason})")
    info = describe(board, card)
    print_card(info, card)
    if card.column != DOING:
        print(f"\nClaim it: uv run python scripts/bots.py run card-worker start {card.id}")
    return {"next": card.id, "reason": reason, "card": info}


def command_show(board: Board, args: argparse.Namespace) -> dict:
    """Print one card's state, open items and named tests."""
    card = board.card(args.card)
    info = describe(board, card)
    print_card(info, card)
    return {"card": info}


def command_start(board: Board, args: argparse.Namespace) -> dict:
    """Claim a card and move it to In Progress, enforcing one card per worker."""
    card = board.card(args.card)
    held = [c.id for c in board.mine(args.worker) if c.id != card.id]
    if held and not args.force:
        raise BoardError(f"{args.worker} already holds {held[0]}; finish or release it first")
    owner = card.get("assigned")
    if owner and owner != args.worker and not args.force:
        raise BoardError(f"{card.id} is claimed by {owner!r}; pass --force only if they agreed")
    if card.column == DONE:
        raise BoardError(f"{card.id} is already Done")
    blockers = board.blockers(card)
    if blockers and not args.ignore_deps:
        raise BoardError(f"{card.id} requires unfinished cards: {', '.join(blockers)}. "
                         "Start one of those, or pass --ignore-deps if the card says the "
                         "relation is soft")
    if card.column != DOING:
        board.move(card, DOING)
    if not card.get("started"):
        card.set("started", now())
    card.set("assigned", args.worker)
    card.remove_tag(PARKED)
    touch(card)
    card.log(f"Started by {args.worker}." + (f" {args.note}" if args.note else ""))
    card.save()
    board.save()
    print(f"{card.id}: In Progress, claimed by {args.worker}")
    print_card(describe(board, card), card)
    return {"started": card.id, "card": describe(board, card)}


def command_tick(board: Board, args: argparse.Namespace) -> dict:
    """Tick one Sub-task or Acceptance criterion and refresh progress."""
    card = board.card(args.card)
    text = card.tick(args.item, undo=args.undo)
    touch(card)
    card.save()
    print(f"{card.id}: {'unticked' if args.undo else 'ticked'} {text!r} "
          f"-> {card.progress():.0%}")
    return {"card": card.id, "item": text, "ticked": not args.undo, "progress": card.progress()}


def command_sync(board: Board, args: argparse.Namespace) -> dict:
    """Recompute progress from checkboxes after editing a card by hand."""
    card = board.card(args.card)
    touch(card)
    card.save()
    print(f"{card.id}: progress {card.progress():.0%}")
    return {"card": card.id, "progress": card.progress()}


def command_log(board: Board, args: argparse.Namespace) -> dict:
    """Append a dated note to the card's Work log."""
    card = board.card(args.card)
    card.log(args.message)
    card.set("updated", now())
    card.save()
    print(f"{card.id}: logged")
    return {"card": card.id, "logged": args.message}


def command_complete(board: Board, args: argparse.Namespace) -> dict:
    """Move a card to Done once every tracked checkbox is ticked."""
    card = board.card(args.card)
    if card.column == DONE:
        raise BoardError(f"{card.id} is already Done")
    owner = card.get("assigned")
    if owner and owner != args.worker and not args.force:
        raise BoardError(f"{card.id} is claimed by {owner!r}, not {args.worker!r}")
    info = describe(board, card)
    remaining = [f"{name}: {text}" for name, items in info["open"].items() for text in items]
    if remaining and not args.force:
        lines = "\n  ".join(remaining)
        raise BoardError(f"{card.id} still has {len(remaining)} unticked item(s):\n  {lines}\n"
                         "Finish them, move them to a follow-up card, or pass --force with "
                         "--note explaining why")
    if not args.note:
        raise BoardError("complete needs --note with the evidence (tests run, results)")
    board.move(card, DONE, top=True)
    card.set("completed", now())
    card.set("assigned", "")
    touch(card)
    forced = f" Forced with {len(remaining)} open item(s)." if remaining else ""
    card.log(f"Done ({args.worker}): {args.note}{forced}")
    card.save()
    board.save()
    print(f"{card.id}: Done")
    return {"completed": card.id, "forced_open_items": remaining}


def command_release(board: Board, args: argparse.Namespace) -> dict:
    """Give a card back with the reason, clearing the claim; optionally park it for a human."""
    card = board.card(args.card)
    if card.column == DONE:
        raise BoardError(f"{card.id} is Done; nothing to release")
    owner = card.get("assigned")
    if owner and owner != args.worker and not args.force:
        raise BoardError(f"{card.id} is claimed by {owner!r}, not {args.worker!r}")
    if card.column != DOING and not args.needs_human:
        raise BoardError(f"{card.id} is in {card.column}, not In Progress")
    target = args.to or (card.column if args.needs_human else TODO)
    if target != card.column:
        board.move(card, target, top=True)
    card.set("assigned", "")
    if args.needs_human:
        card.add_tag(PARKED)
    touch(card)
    where = card.column + (f", parked ({PARKED})" if args.needs_human else "")
    card.log(f"Released to {where} by {args.worker}: {args.reason}")
    card.save()
    board.save()
    print(f"{card.id}: now in {where}")
    return {"released": card.id, "to": card.column, "parked": args.needs_human,
            "reason": args.reason}


def command_check(board: Board, args: argparse.Namespace) -> dict:
    """Report index/card inconsistencies; exit 1 when any exist."""
    issues = board.problems()
    for issue in issues:
        print(f"- {issue}")
    print(f"{len(issues)} board problem(s) across {len(board.cards)} cards")
    return {"problems": issues, "exit": 1 if issues else 0}


COMMANDS = {
    "board": command_board, "next": command_next, "show": command_show,
    "start": command_start, "tick": command_tick, "sync": command_sync, "log": command_log,
    "complete": command_complete, "release": command_release, "check": command_check,
}


def parser() -> argparse.ArgumentParser:
    """Build the command-line interface."""
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--as", dest="worker",
                        default=os.environ.get("CARD_WORKER") or DEFAULT_WORKER,
                        help="worker name stored in `assigned` (default: $CARD_WORKER or claude)")
    root = argparse.ArgumentParser(prog="card-worker", description=__doc__.splitlines()[0])
    sub = root.add_subparsers(dest="command", required=True)

    def add(name: str) -> argparse.ArgumentParser:
        """Register a subcommand that accepts the shared --as option."""
        return sub.add_parser(name, parents=[common], help=COMMANDS[name].__doc__)

    for name in ("board", "next"):
        add(name).add_argument("--backlog", action="store_true",
                               help="also consider Backlog cards")
    for name in ("show", "sync"):
        add(name).add_argument("card")
    add("check")
    p = add("start")
    p.add_argument("card")
    p.add_argument("--note", default="")
    p.add_argument("--ignore-deps", action="store_true",
                   help="start although `requires` cards are unfinished (soft relation)")
    p.add_argument("--force", action="store_true", help="override another worker's claim")
    p = add("tick")
    p.add_argument("card")
    p.add_argument("item", help="unique piece of the checkbox text")
    p.add_argument("--undo", action="store_true")
    p = add("log")
    p.add_argument("card")
    p.add_argument("message")
    p = add("complete")
    p.add_argument("card")
    p.add_argument("--note", default="", help="evidence: commands run and their results")
    p.add_argument("--force", action="store_true", help="complete with unticked items")
    p = add("release")
    p.add_argument("card")
    p.add_argument("--reason", required=True)
    p.add_argument("--to", choices=(BACKLOG, TODO, DOING),
                   help="target column (default: Todo, or stay put with --needs-human)")
    p.add_argument("--needs-human", action="store_true",
                   help=f"tag `{PARKED}` so `next` skips it until someone starts it again")
    p.add_argument("--force", action="store_true", help="override another worker's claim")
    return root


def main(argv: list[str] | None = None) -> int:
    """Run one board command and save its result beside the run logs."""
    args = parser().parse_args(argv)
    root = Path(os.environ.get("HOMELAB_KIT_PROJECT_ROOT") or Path(__file__).resolve().parents[3])
    output = os.environ.get("HOMELAB_KIT_BOT_RUN_DIR")
    try:
        result = COMMANDS[args.command](Board.load(root), args)
        code = result.pop("exit", 0)
    except BoardError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        result, code = {"error": str(exc)}, 1
    if output:
        payload = {"command": args.command, "worker": args.worker, **result}
        (Path(output) / "card-worker.json").write_text(json.dumps(payload, indent=2) + "\n",
                                                       encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
