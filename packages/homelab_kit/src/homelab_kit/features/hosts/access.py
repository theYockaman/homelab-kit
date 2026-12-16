"""Reaching hosts from a running app: the secret store, connecting, checking, scanning keys, installing the app key.

``CONNECT`` and ``SCAN`` are the only places that open network connections; tests replace them with fakes.
"""

from __future__ import annotations

import shlex
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from homelab_kit.features.hosts.service import HostChange, HostsService
from homelab_kit.features.secrets.store import SecretStore, open_store
from homelab_kit.remote import shell as ssh
from homelab_kit.remote.facts import Facts, gather

if TYPE_CHECKING:
    from homelab_kit.core.lifecycle import App

Connector = Callable[[ssh.Target], Awaitable[ssh.Shell]]
Scanner = Callable[[str, int], Awaitable[str]]


async def _connect(target: ssh.Target) -> ssh.Shell:
    return await ssh.connect(target)


async def _scan(address: str, port: int) -> str:
    return await ssh.scan_host_key(address, port)


CONNECT: dict[str, Connector] = {"fn": _connect}
SCAN: dict[str, Scanner] = {"fn": _scan}


def secret_store(app: App) -> SecretStore:
    """The app's secret store (``[secrets] backend``), one per process."""
    return open_store(app.cfg.keystore.backend, app.cfg.paths.data)


def hosts(app: App, session) -> HostsService:  # noqa: ANN001 - a SQLAlchemy Session
    """A HostsService for background work (the system as the actor)."""
    return HostsService(session, secret_store(app))


async def open_shell(app: App, host_id: int, *, address: str | None = None) -> ssh.Shell:
    """Connect to a trusted host."""
    with app.session() as session:
        target = hosts(app, session).target(host_id, address=address)
    return await CONNECT["fn"](target)


async def check(app: App, host_id: int) -> Facts:
    """Connect, gather facts, and record the result (or the error) on the host."""
    try:
        shell = await open_shell(app, host_id)
        try:
            facts = await gather(shell)
        finally:
            await shell.close()
    except (ssh.ShellError, LookupError) as exc:
        with app.session() as session:
            hosts(app, session).record_check(host_id, error=str(exc))
        raise
    with app.session() as session:
        hosts(app, session).record_check(host_id, facts=facts)
    return facts


async def scan(app: App, host_id: int) -> str:
    """The key the host presents now (OpenSSH public-key line)."""
    with app.session() as session:
        row = hosts(app, session).row(host_id)
        if row is None:
            raise LookupError("No such host")
        address, port = row.address, row.port
    return await SCAN["fn"](address, port)


async def install_app_key(app: App, host_id: int, password: str, *, keep_for_sudo: bool) -> None:
    """Sign in once with ``password``, add the app's public key to the account's ``authorized_keys``, test that the
    key works, then switch the host to key sign-in. The password is kept only if ``keep_for_sudo``."""
    with app.session() as session:
        service = hosts(app, session)
        public = service.app_public_key()
        target = service.target(host_id)
    with_password = ssh.Target(address=target.address, port=target.port, username=target.username,
                               host_key=target.host_key, password=password)
    shell = await CONNECT["fn"](with_password)
    line = shlex.quote(public)
    try:
        result = await shell.run(
            "umask 077; mkdir -p ~/.ssh && touch ~/.ssh/authorized_keys && "
            f"(grep -qxF {line} ~/.ssh/authorized_keys || printf '%s\\n' {line} >> ~/.ssh/authorized_keys)")
        if not result.ok:
            raise ssh.ShellError(f"Couldn't add the key: {result.output}")
    finally:
        await shell.close()
    with app.session() as session:
        service = hosts(app, session)
        if service.update(host_id, HostChange(auth="app-key")) is None:
            raise LookupError("No such host")
        if keep_for_sudo:
            service.secrets.set(f"host:{host_id}:sudo-password", password)
        target = service.target(host_id)
    shell = await CONNECT["fn"](target)       # proves the key works
    await shell.close()
