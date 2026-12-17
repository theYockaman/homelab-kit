# setup

The first-run setup wizard: a new install makes its first admin in the browser, not at a terminal prompt.

While no active admin exists (and setup was never finished), the API prints a one-time **setup code** at startup,
the web UI sends every page to `#/setup`, and `/setup` (what the install scripts print) opens it. The wizard asks
for the code, then makes the admin, sets the app's basics and any integration steps features add, and signs the
admin in. After that setup is locked for good.

## Folder contents

- [code.py](code.py) - The setup code: made at startup, printed to the console (`docker compose logs api` shows it)
  and written to `var/data/setup-code.txt` (owner-only); deleted once the admin exists. Never in an HTTP response or
  the JSON log file. 12 characters without look-alikes (about 60 bits), typed in any case, with or without dashes.
- [models.py](models.py) - The `setup_state` table: one row (`id` is always 1) written when setup finishes. Its
  primary key is the lock (migration `0005`; an install that already has an admin gets the row on upgrade).
- [service.py](service.py) - `SetupService`: `needed()`, `claim(...)` (admin, basics and steps in one transaction,
  at most once ever, even with two claims at the same moment), `finish(via)` for `homelab_kit users create-admin`; and
  `prepare`, which the API runs at startup. No FastAPI.
- [steps.py](steps.py) - The step registry: `SetupStep`, `StepField`, `StepError`, and `discover()`, which finds every
  feature's `setup_steps.py`.
- [routes.py](routes.py) - `/api/setup` (open, guarded as below) and `/setup` (a redirect to the web UI's `#/setup`).

## The API

| Call | Does |
| --- | --- |
| `GET /api/setup` | While needed: `{needed: true, min_password, defaults, signup_modes, steps}`. After: `{needed: false}` |
| `POST /api/setup/code` `{code}` | When the code is right: `{takeover: [{id, username, role}]}`, the old accounts a reset left (empty on a new install) |
| `POST /api/setup/steps/<id>` `{code, values}` | Checks one step (`admin`, `basics` or a feature's): `{ok, message, field}` |
| `POST /api/setup` `{code, admin, basics, steps}` | Finishes setup: 201, the admin, and the session cookie. `admin.takeover` (an id from the list above) makes that old account the admin instead of a new one |

Every `POST` checks, in order: 60 writes per client address per 15 minutes (429), `X-Requested-With: homelab_kit` (403),
the lock (409 once setup is done), 10 wrong codes per address and 50 from everywhere per 15 minutes (429), then the
code (403). Nothing is stored until the final `POST`, which checks every value again; a wrong one stores nothing.

## Add a step for your app

A feature adds wizard steps with a `setup_steps.py` holding `STEPS`. Nothing central changes.

```python
# features/movies/setup_steps.py
from homelab_kit.features.setup.steps import SetupStep, StepError, StepField

def check(values: dict) -> dict:
    if not tmdb_key_works(values["api_key"]):            # your own check; may call the service
        raise StepError("TMDB didn't accept that key", field="api_key")
    return values

STEPS = [SetupStep(
    id="tmdb", title="TMDB", description="Film data and posters come from TMDB.",
    fields=(StepField(name="api_key", label="TMDB API key", kind="password", required=True,
                      help="Free at themoviedb.org > Settings > API."),),
    validate=check)]
```

- **Schema**: `fields` (kinds `text`, `password`, `url`, `email`, `number`, `select`, `checkbox`, `textarea`). The web
  UI draws them as a form. For more than a form, set `component="tmdb-key"` and register a renderer under that name
  in `apps/web/src/setup/steps.ts`.
- **Validator**: built-in checks first (required, kind, options, length), then `validate(values)`, which returns the
  cleaned values or raises `StepError`.
- **Apply**: by default each value is stored as instance setting `<step id>.<field>`; read them with
  `InstanceSettings(session, cfg).values("tmdb")`. Pass `apply=` to do something else, inside the same transaction.
- Steps are optional (Skip) unless `optional=False`; `order` sorts them (default 100). Secret values are never sent
  back to the browser.

[../notifications/setup_steps.py](../notifications/setup_steps.py) is the template's own example: the address that
links in email and push open.

## Without a browser

`homelab_kit users create-admin <you>` (or `--password-stdin` for scripts) still works and locks the wizard. `homelab_kit setup
code` prints the code; `homelab_kit setup status` says whether setup is needed. `homelab_kit users reset-password <you>` is the
way back in for a locked-out admin.

## Set up a running install again, keeping its data

`homelab_kit setup reset --keep-data` (in Docker: `docker compose -f infra/compose.yaml exec api python -m
homelab_kit.core.cli setup reset --keep-data`) opens the wizard again on an install that already has users and content.
It changes accounts only, never content:

- every active account is **disabled, not deleted**, so nothing that points at a user (what they made, the audit
  log) goes with it;
- every session ends and every API token is revoked;
- the setup lock is deleted and a new code is printed (restart the API, `docker compose ... restart api`, so its
  log shows the code too).

The wizard's admin step then says **Existing data found** and offers to take over one of those accounts, the old
admin first: that account becomes the new admin, with the name and password typed in the wizard, so everything it
owned is theirs and its id never changes. "Start fresh" makes a new admin instead. The other old accounts stay
disabled until an admin turns them back on in **Users**.

Back up first (`homelab_kit backup now`), and try it on a copy of the database before a live one. `--keep-data` is
required: there is no reset that deletes data.
