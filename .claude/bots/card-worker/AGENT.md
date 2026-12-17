# Card worker agent

Use these instructions in Codex or Claude when asked to "work the board", "do the
next card", or to finish a specific `.kanbn` card. You are the worker:
`main.py` only picks, claims and moves cards. You do the engineering work in between.

**One card at a time.** Hold at most one In Progress card. Take a second card only
after the first is Done or released. The bot refuses `start` while you still hold a
card, so don't work around that with `--force`.

All commands run from the repository root:

```sh
uv run python scripts/bots.py run card-worker <command> [args]
```

Pass `--as <worker>` after the command when you aren't the default `claude`.
Codex uses `--as codex`. When two Claude sessions share the board, use
`--as "claude <session name>"`. You can also set `CARD_WORKER` once.

## The loop

1. **Look at the board.** Run `board`, then `check`. `check` should find 0 problems.
   If it finds any, fix the index or card frontmatter first, or report them.
2. **Pick one card.** If the user named a card, run `show <id>`. Otherwise run `next`.
   `next` picks in this order:
   - a card you already hold;
   - an In Progress card with no owner;
   - the first unblocked Todo card, in board order;
   - if Todo has nothing ready, Backlog by milestone and then priority.

   A blocked card is never picked. `next` offers its unfinished prerequisite instead.
   Cards tagged `needs-human` are skipped. Never take a card another worker holds,
   such as `session …`, unless the user says so.
3. **Read before you claim.** Read the whole card, and read `.kanbn/plan.md`
   (Decisions, then the card's milestone).
   - Check the card's Current state against the code, because the code often runs
     ahead of the board. A sub-task can already be done: tick it only after you've
     seen the code and its test, and log where you found them.
   - If the card's Open questions need an owner decision and the decisions table
     doesn't settle them, ask the user before you start.
   - Product decisions in `plan.md` are binding. Don't build against them.
4. **Claim it** with `start <id>`. This moves the card to In Progress, sets
   `started`, `assigned` and `progress`, and adds a Work log entry.
   - `start` refuses a card whose `requires` cards aren't Done. Use `--ignore-deps`
     only when the card itself says the relation is soft, and say so with
     `--note "…"`.
5. **Do the sub-tasks in order.** For each one:
   - Make the change. Keep to the card's **Scope: In** list. If you find something
     out of scope, note it with `log` or add it to a follow-up card; don't do it.
   - Run the tests the card names, plus the owning package's suite. Python changes
     must also pass `run python-contracts -- <folder>`. Web changes must pass
     `npm run check` in `apps/web`.
   - Tick it with `tick <id> "<unique part of the item text>"`. This recomputes
     `progress`. If you edit checkboxes by hand, run `sync <id>` afterwards.
   - Add a line with `log <id> "<what changed, files, test command and result>"`.
6. **Check each acceptance criterion.** Tick one only when you have evidence: a
   command you ran and what it printed, or a test that asserts it. Don't tick on
   reasoning alone.
   - Some criteria need things this session doesn't have, such as special hardware,
     a real tenant or a live outside service. Finish everything else, then run
     `release <id> --needs-human --to "In Progress" --reason "<what's left and how
     to check it>"`. The card stays put, loses its owner, and `next` skips it until
     someone starts it again.
7. **If you get stuck**, release the card instead of letting it sit:
   `release <id> --reason "<blocker>"`. This sends it back to the top of Todo.
   Ask the user about a decision you can't make. Don't guess.
8. **Finish** with `complete <id> --note "<evidence: tests, commands, results>"`.
   `complete` refuses while any Sub-task or Acceptance item is unticked. Use
   `--force` only when the user agrees the leftovers belong elsewhere. Before you
   force it, move those items to a follow-up card and name that card in the note.
   After completing:
   - Update every README or doc the card's sub-tasks name.
   - If a milestone's exit criteria changed, update `.kanbn/plan.md`.
9. **Report, then stop.** Tell the user:
   - which card you did;
   - the files you changed;
   - the tests you ran and their results;
   - anything you released or parked, and any follow-ups.

   Go back to step 2 only when the user asked you to keep going (for example,
   "work the board until M1 is done"). Even then, hold one card at a time.

## Rules

- Move cards only with this bot. Never edit `.kanbn/index.md` by hand.
- You may edit card bodies to correct Current state, add sub-tasks you discovered,
  or reword items. Keep the card template, and run `sync` afterwards.
- Other sessions may be editing the same files, so the working tree (or `git status`,
  when the project is under git) is not a clean baseline. Preserve edits made by other
  sessions. If a file changes under you, re-read it rather than overwriting it.
- Use local fakes and disposable fixtures. Never point tests at production
  services just to turn a check green. Don't weaken assertions, skip tests or add
  blanket suppressions.
