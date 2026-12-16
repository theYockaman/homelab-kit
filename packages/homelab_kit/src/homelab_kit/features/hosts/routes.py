"""REST routes for hosts under ``/api/hosts``. Anyone signed in can read; only admins add, change, trust or sign in
to hosts, since tasks run as root there."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.hosts import access
from homelab_kit.features.hosts.service import (
    ConfigEntry,
    Host,
    HostChange,
    HostIn,
    HostsService,
    parse_ssh_config,
)
from homelab_kit.features.users.auth import ADMIN, CURRENT_ACTOR, CURRENT_USER
from homelab_kit.remote import shell as ssh

router = APIRouter(prefix="/api/hosts", tags=["hosts"], dependencies=[CURRENT_USER])


def service(session: Session = DATABASE, actor: Actor = CURRENT_ACTOR,
            app: App = Depends(current_app)) -> HostsService:
    """A HostsService on this request's session, acting as the signed-in user."""
    return HostsService(session, access.secret_store(app), actor)


def found(host: Host | None) -> Host:
    if host is None:
        raise HTTPException(status_code=404, detail="No such host")
    return host


class KeyScan(BaseModel):
    """The key a host presents, for the user to compare before trusting it."""

    key: str
    fingerprint: str
    matches_trusted: bool | None


class TrustIn(BaseModel):
    """Trust the key with this fingerprint (it must still be the one the host presents)."""

    fingerprint: str


class InstallKeyIn(BaseModel):
    """Sign in once with this password to install the app's key."""

    password: str = Field(min_length=1, repr=False)
    keep_for_sudo: bool = True


class ImportIn(BaseModel):
    """Hosts to import: from pasted text, or the local ``~/.ssh/config`` when ``text`` is empty."""

    text: str = ""
    names: list[str] | None = None        # import only these (all when None)
    username: str = "root"                # for entries without a User line


class AppKey(BaseModel):
    """The app's public key, to add to a server's authorized_keys yourself."""

    public_key: str
    fingerprint: str


@router.get("")
def list_hosts(hosts: HostsService = Depends(service)) -> list[Host]:
    """Every host."""
    return hosts.list()


@router.post("", status_code=201, dependencies=[ADMIN])
def add_host(host: HostIn, hosts: HostsService = Depends(service)) -> Host:
    """Add a host. Its key isn't trusted yet: scan it, compare the fingerprint, then trust it."""
    try:
        return hosts.add(host)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/app-key")
def app_key(hosts: HostsService = Depends(service)) -> AppKey:
    """The app's SSH public key (made on first use)."""
    public = hosts.app_public_key()
    return AppKey(public_key=public, fingerprint=ssh.fingerprint(public))


@router.get("/ssh-config", dependencies=[ADMIN])
def local_ssh_config(app: App = Depends(current_app)) -> list[ConfigEntry]:
    """The hosts in this machine's ``~/.ssh/config`` (empty in Docker, where there is none)."""
    path = Path(os.path.expanduser(app.cfg.hosts.ssh_config))
    if not path.is_file():
        return []
    return parse_ssh_config(path.read_text(encoding="utf-8", errors="replace"))


@router.post("/import", dependencies=[ADMIN])
def import_hosts(body: ImportIn, hosts: HostsService = Depends(service),
                 app: App = Depends(current_app)) -> list[Host]:
    """Add hosts from an SSH config; names that already exist are skipped. Keys are not trusted yet."""
    text = body.text
    if not text.strip():
        path = Path(os.path.expanduser(app.cfg.hosts.ssh_config))
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    existing = {host.name for host in hosts.list()}
    added = []
    for entry in parse_ssh_config(text):
        if entry.name in existing or (body.names is not None and entry.name not in body.names):
            continue
        auth = "key-file" if entry.key_path else "app-key"
        try:
            added.append(hosts.add(HostIn(name=entry.name, address=entry.address, port=entry.port,
                                          username=entry.username or body.username, auth=auth,
                                          key_path=entry.key_path)))
        except ValueError:
            continue
        existing.add(entry.name)
    return added


@router.get("/{host_id}")
def get_host(host_id: int, hosts: HostsService = Depends(service)) -> Host:
    """One host."""
    return found(hosts.get(host_id))


@router.patch("/{host_id}", dependencies=[ADMIN])
def update_host(host_id: int, change: HostChange, hosts: HostsService = Depends(service)) -> Host:
    """Edit a host (send only what changes; an empty password clears it). A new address forgets its key."""
    try:
        return found(hosts.update(host_id, change))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/{host_id}", status_code=204, dependencies=[ADMIN])
def delete_host(host_id: int, hosts: HostsService = Depends(service)) -> None:
    """Remove a host from the app (nothing on the host changes)."""
    if not hosts.delete(host_id):
        raise HTTPException(status_code=404, detail="No such host")


@router.post("/{host_id}/scan", dependencies=[ADMIN])
async def scan_key(host_id: int, app: App = Depends(current_app),
                   hosts: HostsService = Depends(service)) -> KeyScan:
    """Fetch the host's key without signing in, to compare with ``ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub``
    on the host."""
    host = found(hosts.get(host_id))
    try:
        key = await access.scan(app, host_id)
    except ssh.ShellError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    fingerprint = ssh.fingerprint(key)
    return KeyScan(key=key, fingerprint=fingerprint,
                   matches_trusted=None if not host.trusted else fingerprint == host.fingerprint)


@router.post("/{host_id}/trust", dependencies=[ADMIN])
async def trust_key(host_id: int, body: TrustIn, app: App = Depends(current_app),
                    hosts: HostsService = Depends(service)) -> Host:
    """Trust the host's current key, if its fingerprint is the one the user checked."""
    found(hosts.get(host_id))
    try:
        key = await access.scan(app, host_id)
    except ssh.ShellError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if ssh.fingerprint(key) != body.fingerprint:
        raise HTTPException(status_code=409, detail="The host now shows a different key than the one you checked")
    return found(hosts.trust(host_id, key))


@router.post("/{host_id}/check")
async def check_host(host_id: int, app: App = Depends(current_app),
                     hosts: HostsService = Depends(service)) -> Host:
    """Sign in, read the OS and load, and keep the result (read-only on the host)."""
    found(hosts.get(host_id))
    try:
        await access.check(app, host_id)
    except ssh.ShellError:
        pass  # the error is stored on the host and shown with it
    hosts.session.expire_all()
    return found(hosts.get(host_id))


@router.post("/{host_id}/install-key", dependencies=[ADMIN])
async def install_key(host_id: int, body: InstallKeyIn, app: App = Depends(current_app),
                      hosts: HostsService = Depends(service)) -> Host:
    """Sign in once with a password, add the app's key to ``authorized_keys``, and switch to key sign-in."""
    found(hosts.get(host_id))
    try:
        await access.install_app_key(app, host_id, body.password, keep_for_sudo=body.keep_for_sudo)
    except ssh.ShellError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    hosts.session.expire_all()
    return found(hosts.get(host_id))


@router.get("/{host_id}/facts")
def host_facts(host_id: int, hosts: HostsService = Depends(service)) -> dict[str, Any]:
    """The last check's result."""
    return found(hosts.get(host_id)).check or {}
