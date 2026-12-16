---
name: work-card
description: Work the .kanbn board one card at a time - pick the next card (or the one named), claim it, do its sub-tasks with tests, tick its checklist and move it to Done. Use when asked to "work the board", "do the next card", "finish <card>", or "/work-card".
argument-hint: "[card-id] [keep going]"
---

# Work one board card

Follow [.claude/bots/card-worker/AGENT.md](../../../.claude/bots/card-worker/AGENT.md) exactly. It is
shared with Codex. Run the bot from the repository root:

```sh
uv run python scripts/bots.py run card-worker <command> [args]
```

How to read the arguments: `$ARGUMENTS`

- If they name a card id, work that card: `show` it, then `start` it.
- If they're empty, run `board`, then `check`, then `next`, and work the card
  `next` gives you.
- If they say to keep going (for example "keep going", "until M1 is done" or
  "all ready cards"), go back to `next` after each `complete` or `release`. Still
  hold only one card at a time. Stop as soon as `next` returns nothing, a card
  needs an owner decision, or the stated goal is reached.

Specific to Claude Code:

- Use `--as claude` (the default). If another Claude session is clearly sharing the
  board, use `--as "claude <short session label>"` so the claims stay distinct.
- Track the card's sub-tasks in your todo list while you work. The card's
  checkboxes are still the record, updated through `tick`.
- Ask the user (AskUserQuestion) when the card's open questions or a
  `--ignore-deps` or `--force` decision isn't settled by `.kanbn/plan.md`.
- A large card with independent sub-tasks can be fanned out to subagents. The
  claim, the ticks and `complete` stay in this session.
- Finish with the report from step 9 of AGENT.md: the card, files changed, tests
  and results, and anything released, parked or left as a follow-up.
