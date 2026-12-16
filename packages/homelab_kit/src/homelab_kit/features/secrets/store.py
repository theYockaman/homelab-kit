"""Where passwords, private keys and tokens live: never the database, never git.

- ``keyring``: the operating system's keychain (Windows Credential Manager, macOS Keychain, Secret Service on a
  Linux desktop). The default for a local install.
- ``file``: one file in ``var/data`` (in Docker, the app's volume), encrypted with a key from
  ``HOMELAB_KIT_SECRET_KEY`` (``install.sh`` puts a random one in the gitignored ``infra/.env``). Without that
  variable the key is kept next to the file, readable only by the app's user.

``auto`` uses the keychain when the OS has a working one, and the file otherwise (Docker, headless Linux).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Protocol

from cryptography.fernet import Fernet, InvalidToken

SERVICE = "homelab-kit"
KEY_VARIABLE = "HOMELAB_KIT_SECRET_KEY"


class SecretStore(Protocol):
    """Get, set and delete secrets by name."""

    kind: str

    def get(self, name: str) -> str | None:
        """The secret, or None."""
        ...

    def set(self, name: str, value: str) -> None:
        """Store or replace it."""
        ...

    def delete(self, name: str) -> None:
        """Forget it (no error if it isn't there)."""
        ...


class KeyringStore:
    """The OS keychain, under the service name ``homelab-kit``."""

    kind = "keyring"

    def __init__(self, service: str = SERVICE) -> None:
        """Use this service name."""
        import keyring

        self.keyring = keyring
        self.service = service

    def get(self, name: str) -> str | None:
        return self.keyring.get_password(self.service, name)

    def set(self, name: str, value: str) -> None:
        self.keyring.set_password(self.service, name, value)

    def delete(self, name: str) -> None:
        from keyring.errors import PasswordDeleteError

        try:
            self.keyring.delete_password(self.service, name)
        except PasswordDeleteError:
            pass


class FileStore:
    """An encrypted JSON file (Fernet: AES-128-CBC with HMAC-SHA256)."""

    kind = "file"
    _lock = threading.Lock()

    def __init__(self, folder: Path, key: str | None = None) -> None:
        """Keep ``secrets.enc`` in ``folder``; the key comes from ``key``, the environment, or ``secret.key``."""
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "secrets.enc"
        self.fernet = Fernet(key or os.environ.get(KEY_VARIABLE) or self._local_key(folder / "secret.key"))

    @staticmethod
    def _local_key(path: Path) -> bytes:
        if not path.exists():
            key = Fernet.generate_key()
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(key)
        return path.read_bytes().strip()

    def _load(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.fernet.decrypt(self.path.read_bytes()))
        except InvalidToken as exc:
            raise RuntimeError(f"Can't decrypt {self.path}: {KEY_VARIABLE} isn't the key it was written with") from exc

    def _save(self, data: dict[str, str]) -> None:
        temp = self.path.with_suffix(".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(self.fernet.encrypt(json.dumps(data).encode()))
        os.replace(temp, self.path)

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._load().get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            data = self._load()
            data[name] = value
            self._save(data)

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(name, None) is not None:
                self._save(data)


class MemoryStore:
    """For tests."""

    kind = "memory"

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self.data.get(name)

    def set(self, name: str, value: str) -> None:
        self.data[name] = value

    def delete(self, name: str) -> None:
        self.data.pop(name, None)


def keyring_works() -> bool:
    """Whether the OS has a real keychain backend (not keyring's "fail" or a plaintext one)."""
    try:
        import keyring
        from keyring.backends import fail

        backend = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - any import or backend error means "no"
        return False
    if isinstance(backend, fail.Keyring):
        return False
    name = type(backend).__module__ + "." + type(backend).__name__
    if "chainer" in name.lower():
        return any(not isinstance(b, fail.Keyring) for b in getattr(backend, "backends", []))
    return "plaintext" not in name.lower() and getattr(backend, "priority", 0) > 0


_stores: dict[str, SecretStore] = {}


def open_store(backend: str, folder: Path) -> SecretStore:
    """The store for ``backend`` (auto, keyring, file or memory), one per folder and process."""
    cache = f"{backend}:{folder}"
    if cache not in _stores:
        if backend == "memory":
            _stores[cache] = MemoryStore()
        elif backend == "keyring" or (backend == "auto" and keyring_works()):
            _stores[cache] = KeyringStore()
        else:
            _stores[cache] = FileStore(folder)
    return _stores[cache]
