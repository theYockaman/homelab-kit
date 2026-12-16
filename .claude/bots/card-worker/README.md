# card-worker

Picks the next `.kanbn` card, claims it, and moves it through the board one card at
a time. It is the bookkeeping half of the shared [card worker agent](AGENT.md). The
assistant does the engineering, and this bot keeps the board honest.

```sh
uv run python scripts/bots.py run card-worker board              # columns, claims, parked cards, next pick
uv run python scripts/bots.py run card-worker check              # index/card consistency; exit 1 on problems
uv run python scripts/bots.py run card-worker next [--backlog]   # the one card to work on now
uv run python scripts/bots.py run card-worker show <id>          # state, unticked items, named tests
uv run python scripts/bots.py run card-worker start <id> [--note ..] [--ignore-deps]
uv run python scripts/bots.py run card-worker tick <id> "<item text>" [--undo]
uv run python scripts/bots.py run card-worker sync <id>          # recompute progress after hand edits
uv run python scripts/bots.py run card-worker log <id> "<message>"
uv run python scripts/bots.py run card-worker complete <id> --note "<evidence>" [--force]
uv run python scripts/bots.py run card-worker release <id> --reason "<why>" [--needs-human] [--to Todo|Backlog|"In Progress"]
```

Every command takes `--as <worker>`, which defaults to `$CARD_WORKER` or `claude`.
That name is written to the card's `assigned` field.

## Rules it enforces

- **One card per worker.** `start` refuses while that worker holds another In
  Progress card. It also refuses a card claimed by a different worker unless you
  pass `--force`.
- **Dependencies.** `start` refuses a card when any `[requires <id>]` card under
  `## Relations` isn't Done. `--ignore-deps` overrides this for soft relations.
- **Done means done.** `complete` refuses while any checkbox under `## Sub-tasks` or
  `## Acceptance criteria` is unticked, and it always needs `--note` with the
  evidence. `--force` completes anyway and records how many items were still open.
- **Pick order.** `next` and `board` pick in this order:
  1. the worker's own card;
  2. an unowned In Progress card;
  3. the first unblocked Todo card;
  4. Backlog, ranked by milestone (`MILESTONES` in `main.py`: `m1`, `m2`, `m3`,
     `hardening`, then `later`) and then `P0`–`P3`.

  A blocked card yields its first ready prerequisite. Cards tagged `needs-human`
  are skipped until someone `start`s them again, which removes the tag.

## Files it changes

- `.kanbn/index.md`: moves a card's link between columns. Cards entering Done and
  cards released back to a column go to the top; cards entering In Progress go to
  the bottom.
- `.kanbn/tasks/<id>.md`, frontmatter: sets `started`, `completed`, `updated`,
  `assigned` and `progress`, and adds or removes the `needs-human` tag.
- `.kanbn/tasks/<id>.md`, body: ticks checkboxes and appends dated entries to a
  `## Work log` section, which it creates just before `## Relations`.

Edits keep each file's line endings and final newline, and lines the bot doesn't
touch stay byte-for-byte the same. `progress` is the share of ticked Sub-task and
Acceptance checkboxes, rounded to two decimals.

## Output

Each run writes `card-worker.json` (the command, the worker and the result) to the
run directory. Refusals print `Refused: …` to stderr and exit 1.

## Requirements

Python 3.11+, standard library only. No network, no external services, and the
`kanbn` CLI isn't needed. The bot runs only when someone invokes it.
