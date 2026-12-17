"""Media tasks: the media stack (qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr and Seerr, run by media-kit in
Docker), Jellyfin and PhotoPrism. Jellyfin and PhotoPrism come from the old ``homelab`` repository, with its bugs
fixed: apps under their own users in a shared ``media`` group, and data kept on uninstall unless you ask."""

from __future__ import annotations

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
from homelab_kit.features.tasks.catalog.system import Docker, DockerParams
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
    Step,
    StepFailed,
    SystemUser,
    Unit,
)

MEDIA_GROUP = "media"
PATH = r"^/[A-Za-z0-9._/-]*$"
USER = r"^[a-z_][a-z0-9_-]*$"


def q(value: str) -> str:
    """Shell-quote."""
    return shlex.quote(value)


# ---------------------------------------------------------------------------------------------------- media stack

MEDIA_KIT = "media-kit @ git+https://github.com/theYockaman/media-kit"
MEDIA_KIT_BIN = "/usr/local/bin/media-kit"
STACK_PORTS = (Port(port=8888, what="qBittorrent"), Port(port=8989, what="Sonarr"), Port(port=7878, what="Radarr"),
               Port(port=8686, what="Lidarr"), Port(port=9696, what="Prowlarr"), Port(port=5055, what="Seerr"),
               Port(port=6881, what="Torrent peers (TCP and UDP)"))


class StackParams(BaseModel):
    """Where the stack lives, who it runs as, and who can reach it."""

    model_config = ConfigDict(extra="forbid")

    user: str = Field(title="Run the apps as", pattern=USER,
                      description="An account on the host. It owns the media folder, and the apps run with its IDs.")
    folder: str = Field(default="/srv/media-stack", title="Stack folder", pattern=PATH,
                        description="media-kit's compose.yaml and .env (with the apps' generated keys) go here.")
    data_dir: str = Field(default="/srv/media", title="Media folder", pattern=PATH,
                          description="Downloads (torrents/) and libraries (media/). Point Jellyfin at media/.")
    open_to_network: bool = Field(default=False, title="Open the web pages to the network",
                                  description="Off: only the host itself (or an SSH tunnel) can open them.")
    package: str = Field(default=MEDIA_KIT, title="media-kit package", min_length=3,
                         pattern=r"^[A-Za-z0-9 @:/._+=-]+$",
                         description="What uv installs. The host must be able to fetch it (media-kit is private: "
                                     "use a deploy key, or a wheel already on the host).")


class StackFolderParams(BaseModel):
    """Which stack to stop."""

    model_config = ConfigDict(extra="forbid")

    folder: str = Field(default="/srv/media-stack", title="Stack folder", pattern=PATH)


class MediaStack(Task):
    """qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr and Seerr, run and connected by media-kit in Docker.

    media-kit owns the stack (it replaced torrent-utility); this task installs it on the host and calls it."""

    id = "media-stack"
    title = "Media stack (media-kit)"
    group = "Media"
    summary = "qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr and Seerr in Docker, set up and connected by media-kit."
    ports = STACK_PORTS
    install_params = StackParams
    uninstall_params = StackFolderParams
    deletes_data_on_uninstall = True
    notes = ("Replaces the old qBittorrent, Sonarr, Radarr, Lidarr, Prowlarr and Jellyseerr installers. App settings "
             "live in Docker volumes; \"Delete data\" removes those volumes, never the media folder. The media folder, "
             "open to the network and the account are set when the stack is first made: to change them later, edit "
             "DATA_DIR, MEDIA_BIND, PUID or PGID in <stack folder>/.env and run Install again (never delete that "
             "file: the apps' passwords and API keys are in it). Not tried on a real host yet.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            assert isinstance(params, StackFolderParams)
            down = f"cd {q(params.folder)} && {MEDIA_KIT_BIN} stack down --dir {q(params.folder)}"
            running = ("docker ps -q --filter label=com.docker.compose.project=$(sed -n 's/^STACK_NAME=//p' "
                       f"{q(params.folder)}/.env 2>/dev/null | tail -n 1 | grep . || echo media-kit) | grep -q .")
            return [
                Command("Stop the media stack", test=f"! test -x {MEDIA_KIT_BIN} || ! {running}", run=down),
                Command("Delete the apps' settings volumes (the media folder stays)", destructive=True,
                        test=f"! test -f {q(params.folder)}/compose.yaml", run=f"{down} --purge && "
                        f"rm -f {q(params.folder)}/compose.yaml {q(params.folder)}/.env"),
                *(Firewall(rule, absent=True) for rule in self.firewall_rules()),
            ]
        assert isinstance(params, StackParams)
        user, folder, data = q(params.user), q(params.folder), q(params.data_dir)
        bind = "0.0.0.0" if params.open_to_network else "127.0.0.1"
        sets = (f"--set DATA_DIR={data} --set MEDIA_BIND={bind} "
                f"--set PUID=$(id -u {user}) --set PGID=$(getent group {MEDIA_GROUP} | cut -d: -f3)")
        steps: list[Step] = [
            *Docker().steps("install", DockerParams(), facts),
            Command("Check that the account exists", test=f"id -u {user} >/dev/null",
                    run=f"echo 'There is no account called {params.user} on this host' >&2; exit 1"),
            Group(MEDIA_GROUP),
            Command(f"Add {params.user} to the {MEDIA_GROUP} group",
                    test=f"id -nG {user} | tr ' ' '\\n' | grep -qx {MEDIA_GROUP}",
                    run=f"usermod -aG {MEDIA_GROUP} {user}"),
            Command("Install uv", test="test -x /usr/local/bin/uv",
                    run="curl -LsSf https://astral.sh/uv/install.sh | "
                        "env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh", timeout=600),
            Command("Install media-kit", test=f"test -x {MEDIA_KIT_BIN}",
                    run=(f"UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin /usr/local/bin/uv tool install "
                         f"--force {q(params.package)}"), timeout=900),
            Directory(params.folder, mode="0750"),
            Directory(params.data_dir, mode="2775", owner=params.user, group=MEDIA_GROUP),
            # media-kit's up is safe to repeat: it keeps an existing .env (its --set values only seed a new one, and
            # it says so when it ignores them), starts what isn't running and re-wires the apps (0 changes when
            # nothing changed). It waits for the apps on the first run; 600 s leaves room for a slow host.
            Always("Start the stack and connect the apps (media-kit stack up)",
                   f"cd {folder} && {MEDIA_KIT_BIN} stack up --dir {folder} --timeout 600 {sets}"),
        ]
        if params.open_to_network:
            steps += [Firewall(rule) for rule in self.firewall_rules()]
        else:
            steps += [Firewall("6881/tcp"), Firewall("6881/udp")]
        return steps

    @staticmethod
    def firewall_rules() -> list[str]:
        return [f"{port.port}/tcp" for port in STACK_PORTS] + ["6881/udp"]

    async def status(self, ctx: Context) -> Status:
        installed = await ctx.test(f"test -x {MEDIA_KIT_BIN}", sudo=False)
        running = None
        if installed:
            running = await ctx.test("docker ps -q --filter label=com.docker.compose.project=media-kit | grep -q .")
        return Status(installed=installed, running=running)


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


TASKS = (MediaStack(), Jellyfin(), Photoprism())
