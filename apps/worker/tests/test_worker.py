"""Schedules and the tick loop."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from homelab_kit.core.config import load_config
from homelab_kit.core.lifecycle import shutdown, startup

SPEC = importlib.util.spec_from_file_location("worker_main", Path(__file__).parents[1] / "main.py")
assert SPEC is not None and SPEC.loader is not None
worker = importlib.util.module_from_spec(SPEC)
# Register before running it: @dataclass looks its module up in sys.modules.
sys.modules[SPEC.name] = worker
SPEC.loader.exec_module(worker)


def test_load_schedules(tmp_path: Path) -> None:
    """Entries parse; a missing file is no schedules."""
    path = tmp_path / "schedules.toml"
    assert worker.load_schedules(path) == []
    path.write_text('[[schedules]]\nname = "a"\njob = "notes.count"\nevery_minutes = 5\n')
    assert [(s.name, s.every_minutes) for s in worker.load_schedules(path)] == [("a", 5)]


async def test_tick_runs_due_jobs_once(tmp_path: Path) -> None:
    """A due schedule runs, then waits for its interval; a failing job doesn't stop others."""
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir()
    app = await startup(load_config(tmp_path, use_local=False))
    try:
        @app.jobs.handler("boom")
        async def boom(_payload: dict) -> None:
            """Always fail."""
            raise RuntimeError("boom")

        schedules = [worker.Schedule("bad", "boom", 1), worker.Schedule("count", "notes.count", 1)]
        assert await worker.tick(app, schedules, now=1000.0) == ["count"]
        assert await worker.tick(app, schedules, now=1030.0) == []
        assert await worker.tick(app, schedules, now=1061.0) == ["count"]
    finally:
        await shutdown(app)
