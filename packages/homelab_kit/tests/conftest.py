"""Fixtures: an isolated root (its own configs, content and var) so tests never touch the real database."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from homelab_kit.core.config import AppConfig, load_config
from homelab_kit.core.lifecycle import App, shutdown, startup


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppConfig:
    """A config rooted in a temporary folder, ignoring this machine's local settings."""
    for folder in ("content", "packages", "configs/base"):
        (tmp_path / folder).mkdir(parents=True)
    monkeypatch.delenv("HOMELAB_KIT_ENV", raising=False)
    return load_config(tmp_path, use_local=False)


@pytest.fixture
async def app(cfg: AppConfig) -> AsyncIterator[App]:
    """A started app on the temporary root."""
    started = await startup(cfg)
    yield started
    await shutdown(started)


@pytest.fixture
def session(app: App) -> Iterator[Session]:
    """A session of the test's own on the started app's database, as a request or job would get."""
    with app.session() as opened:
        yield opened
