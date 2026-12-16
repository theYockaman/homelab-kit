"""Media tasks: qBittorrent, the Servarr apps (Sonarr, Radarr, Lidarr, Prowlarr), Jellyseerr, Jellyfin and
PhotoPrism. From torrent-utility and homelab, with their bugs fixed: the right download for the host's CPU, apps
under their own users in a shared ``media`` group, and data kept on uninstall unless you ask."""

from __future__ import annotations

import base64
import hashlib
import os
import shlex
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from homelab_kit.features.tasks.catalog.base import (
    NoParams,
    Port,
    Status,
    Task,
    secret,
    service_status,
)
from homelab_kit.remote.facts import Facts
from homelab_kit.remote.steps import (
    Always,
    AptPackages,
    AptRepository,
    Command,
    Context,
    Directory,
    File,
    Firewall,
    Group,
    RemoveFiles,
    Service,
    Snap,
    Step,
    StepFailed,
    SystemUser,
    Unit,
)

MEDIA_GROUP = "media"
PATH = r"^/[A-Za-z0-9._/-]*$"


def q(value: str) -> str:
    """Shell-quote."""
    return shlex.quote(value)


# ---------------------------------------------------------------------------------------------------- qBittorrent


def qbittorrent_password_hash(password: str, salt: bytes | None = None) -> str:
    """qBittorrent's ``WebUI\\Password_PBKDF2`` value: PBKDF2-HMAC-SHA512, 100,000 rounds, 16-byte salt."""
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000, dklen=64)
    return f"@ByteArray({base64.b64encode(salt).decode()}:{base64.b64encode(digest).decode()})"


class QbittorrentParams(BaseModel):
    """qBittorrent options."""

    model_config = ConfigDict(extra="forbid")

    downloads_dir: str = Field(default="/srv/media/downloads", title="Downloads folder", pattern=PATH)
    webui_port: int = Field(default=8888, ge=1024, le=65535, title="Web UI port")
    webui_username: str = Field(default="admin", title="Web UI user name", pattern=r"^[A-Za-z0-9._-]+$")
    webui_password: SecretStr | None = Field(
        default=None, title="Web UI password",
        description="Set on first install only. Blank: qBittorrent makes a temporary one and logs it.")


class PasswordParams(BaseModel):
    """A new password."""

    model_config = ConfigDict(extra="forbid")

    password: SecretStr = Field(title="New password", min_length=8)


QBT_HOME = "/var/lib/qbittorrent"
QBT_CONF = f"{QBT_HOME}/.config/qBittorrent/qBittorrent.conf"


class Qbittorrent(Task):
    """qbittorrent-nox as a service under its own user."""

    id = "qbittorrent"
    title = "qBittorrent"
    group = "Media"
    summary = "Torrent client with a web UI (qbittorrent-nox), running as its own user."
    ports = (Port(port=8888, what="Web UI (default)"),)
    install_params = QbittorrentParams
    extra_actions: ClassVar = {"set-password": ("Set the Web UI password", PasswordParams)}
    deletes_data_on_uninstall = True
    notes = "Uninstalling keeps the downloads folder. \"Delete data\" removes qBittorrent's settings, not downloads."

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        unit = "qbittorrent-nox.service"
        if action == "uninstall":
            return [Service("qbittorrent-nox", running=False),
                    RemoveFiles([f"/etc/systemd/system/{unit}"], title="Remove the service"),
                    AptPackages(["qbittorrent-nox"], absent=True),
                    RemoveFiles([QBT_HOME], title="Delete qBittorrent's settings", destructive=True)]
        if action == "set-password":
            assert isinstance(params, PasswordParams)
            line = f'WebUI\\\\Password_PBKDF2="{qbittorrent_password_hash(secret(params.password))}"'
            script = (f"test -f {QBT_CONF} || {{ echo 'qBittorrent has no settings file yet: install it first'; "
                      f"exit 1; }}; systemctl stop qbittorrent-nox; "
                      f"sed -i '/^WebUI\\\\Password_PBKDF2=/d' {QBT_CONF}; "
                      f"sed -i '/^\\[Preferences\\]/a {line}' {QBT_CONF}; systemctl start qbittorrent-nox")
            return [Always("Set the Web UI password and restart qBittorrent", script)]
        assert isinstance(params, QbittorrentParams)
        lines = ["[LegalNotice]", "Accepted=true", "", "[BitTorrent]",
                 f"Session\\DefaultSavePath={params.downloads_dir}", "", "[Preferences]",
                 f"Downloads\\SavePath={params.downloads_dir}", f"WebUI\\Port={params.webui_port}",
                 f"WebUI\\Username={params.webui_username}"]
        if params.webui_password:
            lines.append(f'WebUI\\Password_PBKDF2="{qbittorrent_password_hash(secret(params.webui_password))}"')
        service = f"""[Unit]
Description=qBittorrent (homelab-kit)
After=network-online.target
Wants=network-online.target

[Service]
User=qbittorrent
Group={MEDIA_GROUP}
UMask=0002
ExecStart=/usr/bin/qbittorrent-nox --webui-port={params.webui_port}
Restart=on-failure

[Install]
WantedBy=multi-user.target
"""
        return [
            AptPackages(["qbittorrent-nox"]),
            Group(MEDIA_GROUP),
            SystemUser("qbittorrent", home=QBT_HOME, groups=[MEDIA_GROUP]),
            Directory(params.downloads_dir, mode="2775", owner="qbittorrent", group=MEDIA_GROUP),
            File(QBT_CONF, "\n".join(lines), mode="0600", owner="qbittorrent", group="qbittorrent",
                 create_only=True, secret=True),
            Unit(unit, service, notify="qbittorrent-nox"),
            Service("qbittorrent-nox"),
            Firewall(f"{params.webui_port}/tcp"),
        ]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "qbittorrent-nox", package="qbittorrent-nox")


# ---------------------------------------------------------------------------------------------------- Servarr

SERVARR_ARCH = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64", "armhf": "arm"}


class ServarrParams(BaseModel):
    """Where the app keeps its database and settings."""

    model_config = ConfigDict(extra="forbid")

    data_dir: str = Field(default="", title="Data folder", description="Blank: /var/lib/<app>", pattern=r"^$|" + PATH)


class Servarr(Task):
    """One of the *arr apps, installed the way the Servarr wiki does it: the release for this CPU in /opt/<App>,
    its own user in the media group, and a systemd unit."""

    app: ClassVar[str]           # "Sonarr"
    url: ClassVar[str]           # with {arch}
    group = "Media"
    install_params = ServarrParams
    deletes_data_on_uninstall = True

    @property
    def user(self) -> str:
        return self.app.lower()

    def data_dir(self, params: BaseModel) -> str:
        return getattr(params, "data_dir", "") or f"/var/lib/{self.user}"

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        unit = f"{self.user}.service"
        if action == "uninstall":
            return [Service(self.user, running=False),
                    RemoveFiles([f"/etc/systemd/system/{unit}", f"/opt/{self.app}"],
                                title=f"Remove {self.app} and its service"),
                    RemoveFiles([f"/var/lib/{self.user}"], title=f"Delete {self.app}'s database and settings",
                                destructive=True)]
        arch = SERVARR_ARCH.get(facts.arch)
        if arch is None:
            raise StepFailed(f"{self.app} has no build for this CPU ({facts.arch})")
        data = self.data_dir(params)
        url = self.url.format(arch=arch)
        binary = f"/opt/{self.app}/{self.app}"
        service = f"""[Unit]
Description={self.app} (homelab-kit)
After=syslog.target network.target

[Service]
User={self.user}
Group={MEDIA_GROUP}
UMask=0002
Type=simple
ExecStart={binary} -nobrowser -data={data}
TimeoutStopSec=20
KillMode=process
Restart=on-failure

[Install]
WantedBy=multi-user.target
"""
        return [
            AptPackages(["curl", "sqlite3"]),
            Group(MEDIA_GROUP),
            SystemUser(self.user, groups=[MEDIA_GROUP]),
            Directory(data, mode="0775", owner=self.user, group=MEDIA_GROUP),
            Command(f"Download {self.app} for {arch} to /opt/{self.app}", test=f"test -x {q(binary)}",
                    run=(f"tmp=$(mktemp -d) && curl -fsSL -o \"$tmp/app.tar.gz\" {q(url)} && "
                         f"tar -xzf \"$tmp/app.tar.gz\" -C \"$tmp\" && rm -rf /opt/{self.app} && "
                         f"mv \"$tmp/{self.app}\" /opt/{self.app} && "
                         f"chown -R {self.user}:{MEDIA_GROUP} /opt/{self.app}; status=$?; rm -rf \"$tmp\"; "
                         "exit $status"), timeout=900),
            Unit(unit, service, notify=self.user),
            Service(self.user),
            *[Firewall(f"{port.port}/{port.protocol}") for port in self.ports],
        ]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, self.user, path=f"/opt/{self.app}/{self.app}")


class Sonarr(Servarr):
    id = "sonarr"
    title = "Sonarr"
    app = "Sonarr"
    summary = "TV series manager (Sonarr v4)."
    url = "https://services.sonarr.tv/v1/download/main/latest?version=4&os=linux&arch={arch}"
    ports = (Port(port=8989, what="Web UI"),)


class Radarr(Servarr):
    id = "radarr"
    title = "Radarr"
    app = "Radarr"
    summary = "Movie manager."
    url = "https://radarr.servarr.com/v1/update/master/updatefile?os=linux&runtime=netcore&arch={arch}"
    ports = (Port(port=7878, what="Web UI"),)


class Lidarr(Servarr):
    id = "lidarr"
    title = "Lidarr"
    app = "Lidarr"
    summary = "Music manager."
    url = "https://lidarr.servarr.com/v1/update/master/updatefile?os=linux&runtime=netcore&arch={arch}"
    ports = (Port(port=8686, what="Web UI"),)


class Prowlarr(Servarr):
    id = "prowlarr"
    title = "Prowlarr"
    app = "Prowlarr"
    summary = "Indexer manager for the other *arr apps."
    url = "https://prowlarr.servarr.com/v1/update/master/updatefile?os=linux&runtime=netcore&arch={arch}"
    ports = (Port(port=9696, what="Web UI"),)


# ---------------------------------------------------------------------------------------------------- Jellyseerr


class Jellyseerr(Task):
    """Jellyseerr from its snap: the old script built it from source as root and removed the distro's Node.js."""

    id = "jellyseerr"
    title = "Jellyseerr"
    group = "Media"
    summary = "Request manager for Jellyfin, from the jellyseerr snap."
    ports = (Port(port=5055, what="Web UI"),)
    deletes_data_on_uninstall = True
    notes = "Installs the snap instead of building from source. Not tried on a real host yet."

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            # The purge is destructive, so it only runs with "Delete data"; otherwise the plain removal does.
            return [Snap("jellyseerr", absent=True, purge=True), Snap("jellyseerr", absent=True),
                    Firewall("5055/tcp", absent=True)]
        return [AptPackages(["snapd"]), Snap("jellyseerr"), Firewall("5055/tcp")]

    async def status(self, ctx: Context) -> Status:
        listed = await ctx.read("snap list jellyseerr 2>/dev/null", sudo=False)
        rows = listed.splitlines()
        installed = len(rows) > 1
        version = rows[1].split()[1] if installed and len(rows[1].split()) > 1 else None
        running = None
        if installed:
            services = await ctx.read("snap services jellyseerr 2>/dev/null", sudo=False)
            running = " active" in services
        return Status(installed=installed, running=running, version=version)


# ---------------------------------------------------------------------------------------------------- Jellyfin


class BackupParams(BaseModel):
    """Where backups go."""

    model_config = ConfigDict(extra="forbid")

    backup_dir: str = Field(default="/srv/backups/jellyfin", title="Backup folder", pattern=PATH)
    keep: int = Field(default=5, ge=1, le=100, title="Backups to keep")


class RestoreParams(BaseModel):
    """Which backup to restore."""

    model_config = ConfigDict(extra="forbid")

    archive: str = Field(title="Backup file", description="Full path of a jellyfin-*.tar.gz from a backup",
                         pattern=r"^/[A-Za-z0-9._/-]*jellyfin-[0-9-]+\.tar\.gz$")


class Jellyfin(Task):
    """Jellyfin from its own apt repository, with backup and restore of its settings and database."""

    id = "jellyfin"
    title = "Jellyfin"
    group = "Media"
    summary = "Media server from Jellyfin's apt repository, with backup and restore."
    ports = (Port(port=8096, what="Web UI"),)
    deletes_data_on_uninstall = True
    extra_actions: ClassVar = {"backup": ("Back up settings and database", BackupParams),
                               "restore": ("Restore a backup", RestoreParams)}
    notes = ("A restore moves the current settings aside (…before-restore-<time>) instead of deleting them; "
             "the old script's restore deleted Jellyfin's config.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        dirs = "/etc/jellyfin /var/lib/jellyfin"
        if action == "uninstall":
            return [Service("jellyfin", running=False), AptPackages(["jellyfin"], absent=True),
                    RemoveFiles(["/etc/apt/sources.list.d/jellyfin.list", "/etc/apt/keyrings/jellyfin.asc"],
                                title="Remove the Jellyfin repository"),
                    RemoveFiles(["/etc/jellyfin", "/var/lib/jellyfin", "/var/cache/jellyfin"],
                                title="Delete Jellyfin's settings and database", destructive=True)]
        if action == "backup":
            assert isinstance(params, BackupParams)
            target = q(params.backup_dir)
            script = (f"install -d -m 0750 {target} && systemctl stop jellyfin && "
                      f"tar -czf {target}/jellyfin-$(date +%Y-%m-%d-%H%M%S).tar.gz {dirs}; status=$?; "
                      f"systemctl start jellyfin; [ $status -eq 0 ] || exit $status; "
                      f"ls -1t {target}/jellyfin-*.tar.gz | tail -n +{params.keep + 1} | xargs -r rm -f; "
                      f"ls -1t {target}/jellyfin-*.tar.gz | head -n 1")
            return [Always("Stop Jellyfin, archive /etc/jellyfin and /var/lib/jellyfin, start it again", script)]
        if action == "restore":
            assert isinstance(params, RestoreParams)
            archive = q(params.archive)
            script = (f"test -f {archive} || {{ echo 'No such backup: {params.archive}'; exit 1; }}; "
                      f"tar -tzf {archive} >/dev/null || exit 1; stamp=$(date +%Y%m%d%H%M%S); "
                      "systemctl stop jellyfin; for d in /etc/jellyfin /var/lib/jellyfin; do "
                      "[ -e \"$d\" ] && mv \"$d\" \"$d.before-restore-$stamp\"; done; "
                      f"tar -xzf {archive} -C / && chown -R jellyfin:jellyfin /etc/jellyfin /var/lib/jellyfin; "
                      "status=$?; systemctl start jellyfin; exit $status")
            return [Always(f"Restore {params.archive} (current settings are moved aside, not deleted)", script)]
        family = facts.family
        line = (f"deb [arch={facts.arch} signed-by=/etc/apt/keyrings/jellyfin.asc] "
                f"https://repo.jellyfin.org/{family} {facts.codename} main")
        return [
            AptPackages(["curl", "gnupg", "ca-certificates"]),
            AptRepository("jellyfin", "https://repo.jellyfin.org/jellyfin_team.gpg.key", line),
            AptPackages(["jellyfin"]),
            Service("jellyfin"),
            Firewall("8096/tcp"),
        ]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "jellyfin", package="jellyfin")


# ---------------------------------------------------------------------------------------------------- PhotoPrism

PHOTOPRISM_ARCH = {"amd64": "amd64", "arm64": "arm64"}


class PhotoprismParams(BaseModel):
    """PhotoPrism options."""

    model_config = ConfigDict(extra="forbid")

    originals_dir: str = Field(default="/srv/media/photos", title="Photos folder", pattern=PATH)
    import_dir: str = Field(default="/srv/media/photos-import", title="Import folder", pattern=PATH)
    port: int = Field(default=2342, ge=1024, le=65535, title="Web UI port")
    admin_password: SecretStr = Field(title="Admin password", min_length=8,
                                      description="Used when PhotoPrism first creates its admin account.")


class Photoprism(Task):
    """PhotoPrism's Linux package, as a service under its own user. The password lives in a root-only file."""

    id = "photoprism"
    title = "PhotoPrism"
    group = "Media"
    summary = "Photo library from PhotoPrism's Linux package (amd64 or arm64), running as its own user."
    ports = (Port(port=2342, what="Web UI (default)"),)
    install_params = PhotoprismParams
    uninstall_params = NoParams
    deletes_data_on_uninstall = True
    notes = ("The old script put the admin password \"admin\" in a world-readable unit; this asks for one and "
             "keeps it in /etc/photoprism/env (root only). The package URL isn't tried on a real host yet.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Service("photoprism", running=False),
                    RemoveFiles(["/etc/systemd/system/photoprism.service", "/etc/photoprism"],
                                title="Remove the service and its settings"),
                    AptPackages(["photoprism"], absent=True),
                    RemoveFiles(["/var/lib/photoprism"], title="Delete PhotoPrism's index and thumbnails",
                                destructive=True)]
        assert isinstance(params, PhotoprismParams)
        arch = PHOTOPRISM_ARCH.get(facts.arch)
        if arch is None:
            raise StepFailed(f"PhotoPrism has no package for this CPU ({facts.arch})")
        url = f"https://dl.photoprism.app/pkg/linux/deb/{arch}.deb"
        env = "\n".join([
            "PHOTOPRISM_ADMIN_USER=admin",
            f"PHOTOPRISM_ADMIN_PASSWORD={secret(params.admin_password)}",
            "PHOTOPRISM_AUTH_MODE=password",
            f"PHOTOPRISM_HTTP_PORT={params.port}",
            "PHOTOPRISM_DATABASE_DRIVER=sqlite",
            f"PHOTOPRISM_ORIGINALS_PATH={params.originals_dir}",
            f"PHOTOPRISM_IMPORT_PATH={params.import_dir}",
            "PHOTOPRISM_STORAGE_PATH=/var/lib/photoprism/storage",
        ])
        service = """[Unit]
Description=PhotoPrism (homelab-kit)
After=network.target

[Service]
User=photoprism
Group=media
EnvironmentFile=/etc/photoprism/env
ExecStart=/opt/photoprism/bin/photoprism start
Restart=on-failure

[Install]
WantedBy=multi-user.target
"""
        return [
            AptPackages(["curl"]),
            Command("Install the PhotoPrism package",
                    test="dpkg-query -W -f='${Status}' photoprism 2>/dev/null | grep -q 'install ok installed'",
                    run=(f"tmp=$(mktemp -d) && curl -fsSL -o \"$tmp/photoprism.deb\" {q(url)} && "
                         "chmod 0755 \"$tmp\" && DEBIAN_FRONTEND=noninteractive apt-get install -y "
                         "\"$tmp/photoprism.deb\"; status=$?; rm -rf \"$tmp\"; exit $status"), timeout=1200),
            Group(MEDIA_GROUP),
            SystemUser("photoprism", groups=[MEDIA_GROUP]),
            Directory("/var/lib/photoprism", mode="0750", owner="photoprism", group="photoprism"),
            Directory(params.originals_dir, mode="2775", owner="photoprism", group=MEDIA_GROUP),
            Directory(params.import_dir, mode="2775", owner="photoprism", group=MEDIA_GROUP),
            File("/etc/photoprism/env", env, mode="0600", secret=True, title="Write PhotoPrism's settings",
                 notify="photoprism"),
            Unit("photoprism.service", service, notify="photoprism"),
            Service("photoprism"),
            Firewall(f"{params.port}/tcp"),
        ]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "photoprism", package="photoprism")


TASKS = (Qbittorrent(), Sonarr(), Radarr(), Lidarr(), Prowlarr(), Jellyseerr(), Jellyfin(), Photoprism())
