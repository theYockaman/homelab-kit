"""Worker entry point: runs the schedules in ``content/schedules.toml`` against the features' job handlers.

Run from the repository root::

    python apps/worker/main.py            # loop until Ctrl+C
    python apps/worker/main.py --once     # run every due-at-start job once, then exit

The API migrates the database; the worker does not, so start the API first on a fresh machine.
Schedules whose job kind has no handler are skipped with a warning instead of failing.
"""

from __future__ import annotations

import argparse
import asyncio
import signal
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path

from homelab_kit.core.lifecycle import App, shutdown, startup
from homelab_kit.core.logging import get_logger

log = get_logger("worker")


@dataclass
class Schedule:
    """Run ``job`` every ``every_minutes``."""

    name: str
    job: str
    every_minutes: int
    last_run: float = 0.0

    def due(self, now: float) -> bool:
        """Whether it is time to run again."""
        return now - self.last_run >= self.every_minutes * 60


def load_schedules(path: Path) -> list[Schedule]:
    """Read ``[[schedules]]`` entries; a missing file means no schedules."""
    if not path.is_file():
        return []
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Schedule(s["name"], s["job"], int(s["every_minutes"])) for s in data.get("schedules", [])]


async def tick(app: App, schedules: list[Schedule], now: float) -> list[str]:
    """Run every due schedule once; returns the names that ran. A failed job does not stop the rest."""
    ran = []
    for schedule in schedules:
        if not schedule.due(now):
            continue
        schedule.last_run = now
        try:
            await app.jobs.run(schedule.job)
        except Exception:  # noqa: BLE001 - Jobs.run logs the traceback; keep the worker alive
            log.warning("worker.schedule_failed", name=schedule.name, job=schedule.job)
            continue
        ran.append(schedule.name)
    return ran


async def run(once: bool = False) -> None:
    """Start the app, then tick the schedules every 30 seconds until stopped."""
    app = await startup(migrate=False)
    schedules = load_schedules(app.cfg.paths.schedules)
    known = set(app.jobs.kinds())
    for schedule in [s for s in schedules if s.job not in known]:
        log.warning("worker.unhandled_schedule", name=schedule.name, job=schedule.job)
    schedules = [s for s in schedules if s.job in known]
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            asyncio.get_running_loop().add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C raises KeyboardInterrupt
            pass
    log.info("worker.started", schedules=len(schedules))
    try:
        while not stop.is_set():
            await tick(app, schedules, time.monotonic())
            if once:
                break
            try:
                await asyncio.wait_for(stop.wait(), timeout=30)
            except TimeoutError:
                pass
    finally:
        await shutdown(app)


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run the worker."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run due jobs once and exit")
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(once=args.once))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
