"""Pytest plugin, loaded automatically wherever homelab_kit is installed: run any test suite on Postgres.

By default tests use SQLite files under each test's temporary root. With ``pytest --postgres`` every test gets its
own throwaway Postgres database on the server in ``HOMELAB_KIT_TEST_DATABASE_URL`` (created before the test, dropped
after), passed to the app as ``HOMELAB_KIT_DATABASE_URL``. ``scripts/ci/check.py --postgres`` runs the suites this way.

A server for it, from the repository root::

    docker run -d --rm --name homelab-kit-test-postgres -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17
    export HOMELAB_KIT_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@127.0.0.1:55432/postgres

It also lowers the password-hashing cost for every test (``fast_passwords``), so suites that create users stay fast,
and swaps the notification senders for fakes (``outbox``), so no test ever sends an email or a push.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

SERVER_VARIABLE = "HOMELAB_KIT_TEST_DATABASE_URL"
APP_VARIABLE = "HOMELAB_KIT_DATABASE_URL"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--postgres``."""
    parser.addoption("--postgres", action="store_true",
                     help=f"run on a throwaway Postgres database per test, on the server in ${SERVER_VARIABLE}")


def pytest_configure(config: pytest.Config) -> None:
    """Refuse ``--postgres`` without a server to run on."""
    if config.getoption("--postgres") and not os.environ.get(SERVER_VARIABLE):
        raise pytest.UsageError(f"--postgres needs {SERVER_VARIABLE}; see homelab_kit/testing.py to start a server")


@contextmanager
def scratch_database(server_url: str) -> Iterator[str]:
    """Create an empty database on the Postgres server at ``server_url``; yield its URL; drop it afterwards."""
    server = make_url(server_url)
    name = f"homelab_kit_test_{uuid4().hex[:12]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(autouse=True)
def isolated_database(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a test reach a real database: SQLite by default, a scratch Postgres one with ``--postgres``."""
    monkeypatch.delenv(APP_VARIABLE, raising=False)
    if not request.config.getoption("--postgres"):
        yield
        return
    with scratch_database(os.environ[SERVER_VARIABLE]) as url:
        monkeypatch.setenv(APP_VARIABLE, url)
        yield


@pytest.fixture(autouse=True)
def memory_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep test secrets in memory: never this machine's keychain or a real secrets file."""
    monkeypatch.setenv("HOMELAB_KIT_KEYSTORE__BACKEND", "memory")


@pytest.fixture(autouse=True)
def fast_passwords(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hash passwords at a low scrypt cost in tests; production keeps ``passwords.COST``."""
    from homelab_kit.features.users import passwords

    monkeypatch.setattr(passwords, "COST", (10, 8, 1))


@dataclass
class Outbox:
    """What the fake senders were asked to send, and failures to fake: ``outbox.fail("email", times=2)``."""

    sent: list = field(default_factory=list)
    failures: dict[str, int] = field(default_factory=dict)

    def fail(self, channel: str, times: int = 1) -> None:
        """Make the next ``times`` sends on ``channel`` raise."""
        self.failures[channel] = times

    def send(self, settings: object, out: object) -> None:
        """Record ``out``, or raise when a failure is queued for its channel."""
        channel = out.channel  # type: ignore[attr-defined]
        if self.failures.get(channel, 0) > 0:
            self.failures[channel] -= 1
            raise ConnectionError(f"fake {channel} failure")
        self.sent.append(out)


@pytest.fixture(autouse=True)
def outbox(monkeypatch: pytest.MonkeyPatch) -> Outbox:
    """Fake email and push senders for every test; nothing leaves the machine."""
    from homelab_kit.features.notifications import channels

    fake = Outbox()
    monkeypatch.setattr(channels, "SENDERS", {name: fake.send for name in channels.CHANNELS})
    return fake


def on_postgres(request: pytest.FixtureRequest) -> bool:
    """Whether this run uses Postgres (for the few tests that only make sense on one database)."""
    return bool(request.config.getoption("--postgres"))
