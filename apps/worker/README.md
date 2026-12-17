# worker

`main.py` runs background jobs: each `[[schedules]]` entry in `content/schedules.toml` names a job kind and an
interval, and the features' `jobs.py` files register the handlers. It is a script, not a package.

```sh
uv run python apps/worker/main.py          # loop until Ctrl+C
uv run python apps/worker/main.py --once   # run once and exit (handy for testing a job)
cd apps/worker && uv run pytest
```

The API migrates the database; start it once on a fresh machine before the worker. Run one worker: two would run
every job twice (and send each email and push twice). In Docker it is the `worker` service in `infra/compose.yaml`.

## Folder contents

- [main.py](main.py) - Schedules, the tick loop and signal handling.
- [tests/](tests/) - The tick logic against a started app on a temporary root.
