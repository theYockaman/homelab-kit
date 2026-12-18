"""Settings: Python defaults, then ``configs/`` TOML layers, then ``HOMELAB_KIT_*`` variables, then arguments.

Precedence, highest first: keyword arguments to ``load_config``, ``HOMELAB_KIT_*`` process environment,
``configs/local/homelab_kit.toml``, the selected profile (``configs/<env>/homelab_kit.toml``), ``configs/base/homelab_kit.toml``,
the defaults below. ``HOMELAB_KIT_ENV`` picks the profile (else ``env =`` in the local file, else ``dev``).
Unknown keys fail startup, so a typo never silently falls back to a default.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.engine import make_url
from utilities_kit.config import deep_merge, env_overrides, load_layers

from homelab_kit.core.paths import Paths, find_root

NAME = "homelab_kit"
PREFIX = "HOMELAB_KIT_"
# Variables that steer loading (or the bot runner) rather than being settings themselves.
# MCP_TOKEN belongs to `homelab_kit mcp stdio`. URL and TOKEN belong to homelab-kit-cli (apps/cli), TEST_DATABASE_URL to the test plugin (homelab_kit.testing).
# Variables read directly by other code, not settings. SECRET_KEY is the secret store's key (features/secrets),
# IN_DOCKER tells the network probes they run in a container.
RESERVED = frozenset({"ROOT", "ENV", "USE_LOCAL_CONFIG", "PROJECT_ROOT", "BOT_RUN_DIR", "TEST_DATABASE_URL",
                      "URL", "TOKEN", "MCP_TOKEN", "SECRET_KEY", "IN_DOCKER"})
REMOVED = {"api_key": "the shared api_key is gone: sign in as a user (homelab_kit users create-admin makes the first one), "
                      "and use a personal API token for scripts and homelab-kit-cli"}


class BackupSettings(BaseModel):
    """``[backups]``: how many snapshots the retention rule keeps (the newest one is always kept)."""

    model_config = ConfigDict(extra="forbid")

    keep_daily: int = Field(default=7, ge=0)    # the newest snapshot of each of the last N days with one
    keep_weekly: int = Field(default=4, ge=0)   # the newest snapshot of each of the last N weeks with one


class AuthSettings(BaseModel):
    """``[auth]``: sign-in sessions and the lockout rule."""

    model_config = ConfigDict(extra="forbid")

    session_days: int = Field(default=30, ge=1)          # how long a sign-in lasts
    lockout_attempts: int = Field(default=5, ge=1)       # wrong passwords for one username...
    lockout_minutes: int = Field(default=15, ge=1)       # ...within this window lock it for this long
    secure_cookie: bool | None = None                    # None: Secure when the request came over https
    min_password_length: int = Field(default=8, ge=8, le=256)  # apps may raise it, never below 8


class EmailSettings(BaseModel):
    """``[notifications.email]``: the SMTP server email notifications go through. No host means no email."""

    model_config = ConfigDict(extra="forbid")

    host: str | None = None
    port: int = 587
    security: Literal["starttls", "ssl", "none"] = "starttls"
    username: str | None = None
    password: str | None = Field(default=None, repr=False)   # a secret: configs/local or HOMELAB_KIT_ variables only
    from_address: str | None = None                         # e.g. "Homelab Kit <homelab_kit@example.com>"
    timeout_seconds: float = 10

    @property
    def configured(self) -> bool:
        """Whether email can be sent at all."""
        return bool(self.host and self.from_address)


class PushSettings(BaseModel):
    """``[notifications.push]``: the ntfy server push notifications go to. Each user picks their own topic."""

    model_config = ConfigDict(extra="forbid")

    server: str | None = None                               # e.g. "https://ntfy.sh"; none means no push
    token: str | None = Field(default=None, repr=False)     # an ntfy access token, for a server that needs one
    timeout_seconds: float = 10

    @property
    def configured(self) -> bool:
        """Whether push can be sent at all."""
        return bool(self.server)


class NotificationSettings(BaseModel):
    """``[notifications]``: delivery retries, the app's address for links, and the email and push channels."""

    model_config = ConfigDict(extra="forbid")

    public_url: str | None = None          # e.g. "https://homelab-kit.example.com": links in email and push open here
    max_attempts: int = Field(default=5, ge=1)
    email: EmailSettings = EmailSettings()
    push: PushSettings = PushSettings()


class KeystoreSettings(BaseModel):
    """``[keystore]``: where host passwords, keys and tokens are kept (``homelab_kit.features.secrets.store``)."""

    model_config = ConfigDict(extra="forbid")

    backend: Literal["auto", "keyring", "file", "memory"] = "auto"   # auto: the OS keychain if there is one


class HostSettings(BaseModel):
    """``[hosts]``: how often the worker checks every host, and SSH timeouts."""

    model_config = ConfigDict(extra="forbid")

    probe_minutes: int = Field(default=5, ge=1)
    connect_timeout_seconds: float = Field(default=15, gt=0)
    ssh_config: str = "~/.ssh/config"        # what "Import from SSH config" reads on a local install


class McpSettings(BaseModel):
    """``[mcp]``: the app's tools for AI clients at ``/mcp``. Off until switched on; clients always sign in."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    allowed_origins: list[str] = []   # web pages that may call /mcp, e.g. "https://chat.example.com"; none by default


class AppConfig(BaseModel):
    """Every setting the app reads."""

    model_config = ConfigDict(extra="forbid")

    env: str = "dev"
    root: Path
    app_name: str = "Homelab Kit"
    api_host: str = "127.0.0.1"
    api_port: int = 8150
    # The port people reach the API at when it differs from api_port (Docker's host port), for the setup address
    # the API prints. infra/compose.yaml sets it from HOMELAB_KIT_API_PORT.
    host_port: int | None = None
    # SQLite in var/data by default. For Postgres: postgresql+psycopg://user:password@host:5432/name, set in
    # configs/local or HOMELAB_KIT_DATABASE_URL only, since it holds a password.
    database_url: str | None = Field(default=None, repr=False)
    cors_origins: list[str] = []
    # Host names the API answers to, e.g. ["my-pc", "my-pc.tail1234.ts.net", "100.101.102.103"]
    # ("*.ts.net" works too). Empty: any host, since a container can't see the names it is reached by (a tailnet
    # name, a LAN address). localhost, 127.0.0.1 and ::1 always work.
    allowed_hosts: list[str] = []
    log_level: str = "INFO"
    timezone: str = "America/Chicago"
    backups: BackupSettings = BackupSettings()
    auth: AuthSettings = AuthSettings()
    notifications: NotificationSettings = NotificationSettings()
    mcp: McpSettings = McpSettings()
    keystore: KeystoreSettings = KeystoreSettings()
    hosts: HostSettings = HostSettings()

    @field_validator("database_url")
    @classmethod
    def blank_means_default(cls, value: str | None) -> str | None:
        """Treat an empty ``database_url`` (e.g. an unset Compose variable) as "use SQLite"."""
        if value is None or not value.strip():
            return None
        return value.strip()

    @property
    def paths(self) -> Paths:
        """Named folders under ``root``."""
        return Paths(self.root)

    @property
    def db_url(self) -> str:
        """The database to use: ``database_url``, else SQLite in ``var/data``."""
        return self.database_url or f"sqlite:///{self.paths.db}"

    def public(self) -> dict[str, Any]:
        """The settings with secrets masked, for display."""
        data = self.model_dump(mode="json")
        if data.get("database_url"):
            data["database_url"] = make_url(data["database_url"]).render_as_string(hide_password=True)
        channels = data["notifications"]
        for section, key in (("email", "password"), ("push", "token")):
            if channels[section][key]:
                channels[section][key] = "***"
        return data


def load_config(root: Path | None = None, *, use_local: bool | None = None, **overrides: Any) -> AppConfig:
    """Build the config from every layer. ``root`` cannot be set from TOML."""
    root = Path(root).resolve() if root else find_root()
    if use_local is None:
        use_local = os.environ.get(f"{PREFIX}USE_LOCAL_CONFIG", "true").lower() != "false"
    data = load_layers(root / "configs", NAME, env=os.environ.get(f"{PREFIX}ENV"), use_local=use_local)
    data = deep_merge(data, env_overrides(PREFIX, exclude=RESERVED))
    data = deep_merge(data, overrides)
    data.pop("root", None)
    for key, why in REMOVED.items():
        if key in data:
            raise ValueError(f"{key} (or {PREFIX}{key.upper()}): {why}")
    return AppConfig(root=root, **data)


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    """The process-wide config, loaded once. Restart after editing ``configs/``."""
    return load_config()

