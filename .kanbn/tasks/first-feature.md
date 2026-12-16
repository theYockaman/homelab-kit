---
created: 2026-11-25T00:00:00.000Z
updated: 2026-11-25T00:00:00.000Z
assigned: ''
progress: 0
tags:
  - m1
  - P1
---

# Build the first feature

Replace the `notes` example with the app's first real feature, end to end.

## Current state

The template ships `notes` as the worked example: a table, a service, REST routes, a job, two web pages and their
Vitest and Playwright tests.

## Scope

- In: one feature in `packages/homelab_kit/src/homelab_kit/features/`, its routes, its web pages and their tests.
- Out: authentication beyond the API key, deployment.

## Open questions

- What is the feature? Record the answer in [plan.md](../plan.md) under Decisions before starting.
- Keep `notes` as a second example, or delete it?

## Sub-tasks

- [ ] Copy `features/notes` to the new feature and rename inside it (`packages/homelab_kit/src/homelab_kit/features/README.md`)
- [ ] Service and route tests in `packages/homelab_kit/tests/test_<feature>.py`
- [ ] Web pages in `apps/web/src/views/`, routes in `src/shell/router.ts` and `src/main.ts`
- [ ] A Playwright spec in `apps/web/e2e/<feature>.spec.ts`
- [ ] Remove or keep `notes`, as decided

## Acceptance criteria

- [ ] `uv run python scripts/ci/check.py --e2e` passes
- [ ] The root README's Status section says what the feature does

## Tests

- `uv run pytest packages/homelab_kit`
- `npm --prefix apps/web run check`
- `npm --prefix apps/web run e2e`

## Relations
