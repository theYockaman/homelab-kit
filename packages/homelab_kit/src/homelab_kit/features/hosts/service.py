"""Hosts: add, edit and remove them, keep their secrets in the secret store, trust host keys, and connect.

Routes and jobs both use this. Every add, edit, delete and trust is audited (never the secrets themselves).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.db import utc_now
from homelab_kit.features.audit.service import diff, record, snapshot
from homelab_kit.features.hosts.models import HostRow
from homelab_kit.features.secrets.store import SecretStore
from homelab_kit.remote import shell as ssh
from homelab_kit.remote.facts import Facts

Auth = Literal["app-key", "key-file", "password", "agent"]
# key_path is audited as "identity_file": the audit log refuses field names that look like secrets ("key").
AUDITED = ("name", "address", "port", "username", "auth", "notes")
APP_KEY = "app:ssh-key"
HOSTNAME = r"^[A-Za-z0-9]([A-Za-z0-9._:-]*[A-Za-z0-9])?$"


class HostIn(BaseModel):
    """What a caller sends to add a host. Passwords go to the secret store, not the database."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    address: str = Field(min_length=1, max_length=253, pattern=HOSTNAME)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(min_length=1, max_length=32, pattern=r"^[a-z_][a-z0-9_.-]*\$?$")
    auth: Auth = "app-key"
    key_path: str | None = None
    notes: str = ""
    password: str | None = Field(default=None, repr=False)        # sign-in password (auth "password")
    sudo_password: str | None = Field(default=None, repr=False)   # when sudo needs one and it differs


class HostChange(BaseModel):
    """What a caller sends to edit a host: only the fields to change. An empty password clears it."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    address: str | None = Field(default=None, min_length=1, max_length=253, pattern=HOSTNAME)
    port: int | None = Field(default=None, ge=1, le=65535)
    username: str | None = Field(default=None, min_length=1, max_length=32, pattern=r"^[a-z_][a-z0-9_.-]*\$?$")
    auth: Auth | None = None
    key_path: str | None = None
    notes: str | None = None
    password: str | None = Field(default=None, repr=False)
    sudo_password: str | None = Field(default=None, repr=False)


class Host(BaseModel):
    """A stored host, as the API shows it (no secrets)."""

    id: int
    name: str
    address: str
    port: int
    username: str
    auth: Auth
    key_path: str | None
    notes: str
    created_at: str
    has_password: bool
    has_sudo_password: bool
    trusted: bool
    fingerprint: str | None
    checked_at: str | None
    check: dict[str, Any] | None


class HostsService:
    """Hosts on the caller's session, with secrets in ``secrets``."""

    def __init__(self, session: Session, secrets: SecretStore, actor: Actor | None = None):
        """Use this session and secret store; changes are audited as ``actor``."""
        self.session = session
        self.secrets = secrets
        self.actor = actor or Actor.system("app")

    # -- reading

    def to_host(self, row: HostRow) -> Host:
        """The API's view of a row."""
        return Host(
            id=row.id, name=row.name, address=row.address, port=row.port, username=row.username,
            auth=row.auth, key_path=row.key_path, notes=row.notes, created_at=row.created_at,  # type: ignore[arg-type]
            has_password=self.secrets.get(f"host:{row.id}:password") is not None,
            has_sudo_password=self.secrets.get(f"host:{row.id}:sudo-password") is not None,
            trusted=bool(row.host_key), fingerprint=ssh.fingerprint(row.host_key) if row.host_key else None,
            checked_at=row.checked_at, check=json.loads(row.check_json) if row.check_json else None,
        )

    def list(self) -> list[Host]:
        """Every host, by name."""
        return [self.to_host(row) for row in self.session.scalars(select(HostRow).order_by(HostRow.name))]

    def row(self, host_id: int) -> HostRow | None:
        """The stored row."""
        return self.session.get(HostRow, host_id)

    def get(self, host_id: int) -> Host | None:
        """One host, or None."""
        row = self.row(host_id)
        return self.to_host(row) if row else None

    # -- changing

    def _check_unique(self, name: str, host_id: int | None = None) -> None:
        clash = self.session.scalar(select(HostRow).where(HostRow.name == name))
        if clash is not None and clash.id != host_id:
            raise ValueError(f"There's already a host called {name}")

    def _validate(self, auth: str, key_path: str | None, has_password: bool) -> None:
        if auth == "key-file" and not key_path:
            raise ValueError("Give the path of the private key file")
        if auth == "password" and not has_password:
            raise ValueError("Give the password")

    def _set_secret(self, host_id: int, kind: str, value: str | None) -> None:
        if value is None:
            return
        if value == "":
            self.secrets.delete(f"host:{host_id}:{kind}")
        else:
            self.secrets.set(f"host:{host_id}:{kind}", value)

    def add(self, host: HostIn) -> Host:
        """Store a new host (not trusted yet: check its key fingerprint, then trust it)."""
        self._check_unique(host.name.strip())
        self._validate(host.auth, host.key_path, bool(host.password))
        row = HostRow(name=host.name.strip(), address=host.address.strip(), port=host.port,
                      username=host.username, auth=host.auth, key_path=host.key_path or None, notes=host.notes)
        self.session.add(row)
        self.session.flush()
        self._set_secret(row.id, "password", host.password or None)
        self._set_secret(row.id, "sudo-password", host.sudo_password or None)
        changes = diff({}, snapshot(row, AUDITED))
        if row.key_path:
            changes["identity_file"] = {"old": None, "new": row.key_path}
        record(self.session, self.actor, "host", row.id, "added", row.name, changes)
        self.session.commit()
        return self.to_host(row)

    def update(self, host_id: int, change: HostChange) -> Host | None:
        """Edit a host. A new address or port forgets the trusted key, since it may be another machine."""
        row = self.row(host_id)
        if row is None:
            return None
        auth = change.auth or row.auth
        key_path = (change.key_path or None) if change.key_path is not None else row.key_path
        has_password = bool(change.password) if change.password is not None else             self.secrets.get(f"host:{row.id}:password") is not None
        self._validate(auth, key_path, has_password)          # before anything changes
        if change.name is not None:
            self._check_unique(change.name.strip(), host_id)
        before = snapshot(row, AUDITED)
        old_key_path = row.key_path
        if change.name is not None:
            row.name = change.name.strip()
        if change.address is not None:
            row.address = change.address.strip()
        for field in ("port", "username", "auth", "notes"):
            value = getattr(change, field)
            if value is not None:
                setattr(row, field, value)
        row.key_path = key_path
        if row.address != before["address"] or row.port != before["port"]:
            row.host_key = None
        self._set_secret(row.id, "password", change.password)
        self._set_secret(row.id, "sudo-password", change.sudo_password)
        changes = diff(before, snapshot(row, AUDITED))
        if row.key_path != old_key_path:
            changes["identity_file"] = {"old": old_key_path, "new": row.key_path}
        for kind in ("password", "sudo_password"):
            value = getattr(change, kind)
            if value is not None:
                changes[kind.replace("password", "pw")] = {"old": "***", "new": "***" if value else None}
        if changes:
            record(self.session, self.actor, "host", row.id, "changed", row.name, changes)
        self.session.commit()
        return self.to_host(row)

    def delete(self, host_id: int) -> bool:
        """Remove a host and its secrets."""
        row = self.row(host_id)
        if row is None:
            return False
        for kind in ("password", "sudo-password"):
            self.secrets.delete(f"host:{host_id}:{kind}")
        record(self.session, self.actor, "host", row.id, "deleted", row.name, diff(snapshot(row, AUDITED), {}))
        self.session.delete(row)
        self.session.commit()
        return True

    def trust(self, host_id: int, key_line: str) -> Host | None:
        """Remember ``key_line`` as this host's key."""
        row = self.row(host_id)
        if row is None:
            return None
        row.host_key = key_line.strip()
        record(self.session, self.actor, "host", row.id, "trusted", row.name,
               {"fingerprint": {"old": None, "new": ssh.fingerprint(row.host_key)}})
        self.session.commit()
        return self.to_host(row)

    def record_check(self, host_id: int, facts: Facts | None = None, error: str | None = None) -> None:
        """Keep the result of a connection check (facts, or the error)."""
        row = self.row(host_id)
        if row is None:
            return
        row.checked_at = utc_now()
        data: dict[str, Any] = {"ok": facts is not None}
        if facts is not None:
            data |= facts.model_dump() | {"supported": facts.supported, "family": facts.family}
        if error:
            data["error"] = error
        row.check_json = json.dumps(data)
        self.session.commit()

    def set_address(self, host_id: int, address: str) -> None:
        """Change the address after a static-IP task moved the host (its key stays trusted: same machine)."""
        row = self.row(host_id)
        if row is not None and row.address != address:
            record(self.session, self.actor, "host", row.id, "changed", row.name,
                   {"address": {"old": row.address, "new": address}})
            row.address = address
            self.session.commit()

    # -- connecting

    def app_public_key(self) -> str:
        """The app's own SSH public key; the key pair is made the first time it's needed."""
        private = self.secrets.get(APP_KEY)
        if private is None:
            private, _ = ssh.generate_key()
            self.secrets.set(APP_KEY, private)
        return ssh.public_key_of(private)

    def app_private_key(self) -> str:
        """The app's own SSH private key, made the first time it's needed."""
        self.app_public_key()
        private = self.secrets.get(APP_KEY)
        assert private is not None
        return private

    def target(self, host_id: int, *, address: str | None = None, allow_untrusted: bool = False) -> ssh.Target:
        """How to connect to the host, with its secrets filled in."""
        row = self.row(host_id)
        if row is None:
            raise LookupError("No such host")
        if not row.host_key and not allow_untrusted:
            raise ssh.ShellError("This host's key isn't trusted yet. Check its fingerprint and trust it first.")
        password = self.secrets.get(f"host:{row.id}:password")
        return ssh.Target(
            address=address or row.address, port=row.port, username=row.username, host_key=row.host_key,
            password=password if row.auth == "password" else None,
            private_key=self.app_private_key() if row.auth == "app-key" else None,
            key_path=str(Path(row.key_path).expanduser()) if row.auth == "key-file" and row.key_path else None,
            use_agent=row.auth == "agent",
            sudo_password=self.secrets.get(f"host:{row.id}:sudo-password") or password,
        )


# ------------------------------------------------------------------------------------------- ~/.ssh/config import


class ConfigEntry(BaseModel):
    """One ``Host`` block from an OpenSSH config file."""

    name: str
    address: str
    port: int = 22
    username: str | None = None
    key_path: str | None = None


def parse_ssh_config(text: str) -> list[ConfigEntry]:
    """The concrete hosts in an OpenSSH config (wildcard patterns and ``Match`` blocks are skipped)."""
    entries: list[ConfigEntry] = []
    current: list[dict[str, str]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = re.split(r"\s*=\s*|\s+", line, maxsplit=1)
        key, value = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
        if key == "host":
            current = [{"name": name} for name in value.split() if not re.search(r"[*?!]", name)]
            for entry in current:
                entries_index = len(entries)
                entry["_index"] = str(entries_index)
                entries.append(ConfigEntry(name=entry["name"], address=entry["name"]))
        elif key == "match":
            current = []
        else:
            for entry in current:
                item = entries[int(entry["_index"])]
                if key == "hostname":
                    item.address = value
                elif key == "port" and value.isdigit():
                    item.port = int(value)
                elif key == "user":
                    item.username = value
                elif key == "identityfile" and item.key_path is None:
                    item.key_path = value.strip('"')
    return entries
