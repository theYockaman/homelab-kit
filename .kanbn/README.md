# .kanbn

The board: one card per piece of work. Move cards only with the
[card-worker bot](../.claude/bots/card-worker/README.md), never by editing `index.md` by hand. Claude runs
`/work-card` or the `card-worker` subagent; Codex follows [AGENT.md](../.claude/bots/card-worker/AGENT.md).

## Folder contents

- [index.md](index.md) - The columns (`## Backlog`, `## Todo`, `## In Progress`, `## Done`), one
  `- [id](tasks/id.md)` line per card.
- [plan.md](plan.md) - Decisions and milestones. Binding for card workers.
- [tasks/](tasks/) - One Markdown file per card. [first-feature.md](tasks/first-feature.md) is the starter card.

## Add a card

Copy [tasks/first-feature.md](tasks/first-feature.md) to `tasks/<id>.md` (lowercase, hyphens), rewrite it, and add
`- [<id>](tasks/<id>.md)` under `## Backlog` or `## Todo` in `index.md`. Keep the sections the bot reads:

- Frontmatter: `created`, `updated`, `assigned: ''`, `progress: 0`, and `tags` with one milestone from `plan.md`
  and a priority `P0`-`P3`.
- `## Sub-tasks` and `## Acceptance criteria` as checkboxes. `complete` refuses until every box is ticked.
- `## Relations` with `- [requires <id>](<id>.md)` lines for cards that must be Done first.

Then run `uv run python scripts/bots.py run card-worker check`. It should report 0 problems.
