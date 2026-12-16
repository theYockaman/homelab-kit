"""File tasks: Samba shares, FileBrowser, Nextcloud and scheduled rsync backups. From nas-utility and homelab, with
safer defaults: no SMB1, no 0777 or ``force user = root``, passwords on stdin only, no plaintext password files,
and a restore that never writes over ``/``."""

from __future__ import annotations

import re
import shlex
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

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
    Command,
    Context,
    Directory,
    File,
    Firewall,
    Fn,
    Group,
    RemoveFiles,
    Service,
    Snap,
    Step,
    StepFailed,
    SystemUser,
    Unit,
)

PATH = r"^/[A-Za-z0-9._/-]*$"
NAME = r"^[a-z_][a-z0-9_-]{0,31}$"
SMB_CONF = "/etc/samba/smb.conf"
PROTECTED = ("/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/proc", "/root", "/run", "/sbin", "/sys",
             "/usr", "/var")


def q(value: str) -> str:
    """Shell-quote."""
    return shlex.quote(value)


def not_system_path(value: str) -> str:
    """Refuse ``/`` and the system folders as a share, backup or restore folder."""
    if value.rstrip("/") in PROTECTED or value.rstrip("/") == "":
        raise ValueError(f"{value} is a system folder")
    return value.rstrip("/") or value


# ------------------------------------------------------------------------------------------------------- Samba


def begin_marker(name: str) -> str:
    return f"# BEGIN homelab-kit share {name}"


def end_marker(name: str) -> str:
    return f"# END homelab-kit share {name}"


def set_block(text: str, name: str, block: str | None) -> str:
    """``text`` with the managed section for share ``name`` set to ``block``: replaced where it is, appended when
    missing, or removed when ``block`` is None. Everything outside the markers stays exactly as it was."""
    begin, end = re.escape(begin_marker(name)), re.escape(end_marker(name))
    present = re.compile(rf"{begin}\n.*?{end}\n?", re.DOTALL)
    if block is None:
        if not present.search(text):
            return text
        text = re.sub(rf"\n?{begin}\n.*?{end}\n?", "\n", text, count=1, flags=re.DOTALL)
        return text.rstrip("\n") + "\n" if text.strip() else ""
    wrapped = f"{begin_marker(name)}\n{block.rstrip()}\n{end_marker(name)}\n"
    if present.search(text):
        return present.sub(lambda _match: wrapped, text, count=1)
    base = text.rstrip("\n")
    return f"{base}\n\n{wrapped}" if base else wrapped


class ShareUser(BaseModel):
    """Someone who may use the share."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(title="User name", pattern=NAME)
    password: SecretStr | None = Field(default=None, title="Samba password",
                                       description="Needed for a new Samba user; blank keeps an existing one.")


class ShareParams(BaseModel):
    """A Samba share."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Shared", title="Share name", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    path: str = Field(default="/srv/share", title="Folder", pattern=PATH)
    users: list[ShareUser] = Field(min_length=1, title="Users")
    writable: bool = Field(default=True, title="Users can write")

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        """Not a system folder."""
        return not_system_path(value)


class ShareRemoveParams(BaseModel):
    """Which share to remove."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Shared", title="Share name", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    path: str = Field(default="/srv/share", title="Folder (deleted only with \"Delete data\")", pattern=PATH)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value: str) -> str:
        """Not a system folder."""
        return not_system_path(value)


def share_group(name: str) -> str:
    """The Linux group whose members may use share ``name``."""
    return f"share-{name.lower()}"[:32]


def share_block(params: ShareParams) -> str:
    """The smb.conf section for the share: group access, group-writable files, no guests."""
    group = share_group(params.name)
    return "\n".join([
        f"[{params.name}]",
        f"   path = {params.path}",
        f"   valid users = @{group}",
        f"   force group = {group}",
        "   create mask = 0660",
        "   directory mask = 2770",
        f"   read only = {'no' if params.writable else 'yes'}",
        "   browseable = yes",
        "   guest ok = no",
    ])


def managed_block_step(name: str, block: str | None) -> Fn:
    """Put (or take out) the share's section in smb.conf, check it with testparm, and reload Samba."""

    async def current(ctx: Context) -> str:
        return await ctx.read(f"cat {SMB_CONF} 2>/dev/null")

    async def check(ctx: Context) -> bool:
        text = await current(ctx)
        return set_block(text, name, block) == text.rstrip("\n") + "\n" if text else block is None

    async def apply(ctx: Context) -> None:
        text = await current(ctx)
        await ctx.must(f"cp -p {SMB_CONF} {SMB_CONF}.homelab-kit.bak")
        await ctx.shell.write_file(SMB_CONF, set_block(text, name, block), mode="0644")
        if not await ctx.test("testparm -s >/dev/null 2>&1"):
            await ctx.must(f"cp -p {SMB_CONF}.homelab-kit.bak {SMB_CONF}")
            raise StepFailed("Samba rejected the new configuration (testparm); the old smb.conf is back")
        await ctx.sh("smbcontrol all reload-config")

    verb = "Remove" if block is None else "Write"
    return Fn(f"{verb} the [{name}] section in {SMB_CONF}", check, apply, detail=block or "")


class SambaShare(Task):
    """A Samba share for a group of users (the old nas-utility "Install SMB" and homelab's NAS wizard)."""

    id = "samba-share"
    title = "Samba share"
    group = "Files"
    summary = "A network share for Windows, macOS and Linux, limited to the users you list."
    ports = (Port(port=445, what="SMB"),)
    install_params = ShareParams
    uninstall_params = ShareRemoveParams
    deletes_data_on_uninstall = True
    notes = ("Files belong to the share's group (mode 2770), not root, and SMB1 stays off: if the old tool turned it "
             "on, this turns it off again. Users get a Samba password only, not a login password. Run it again "
             "with the same share name to add users or change the folder.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            assert isinstance(params, ShareRemoveParams)
            return [managed_block_step(params.name, None),
                    RemoveFiles([params.path], title=f"Delete {params.path} and everything in it",
                                destructive=True)]
        assert isinstance(params, ShareParams)
        group = share_group(params.name)
        steps: list[Step] = [AptPackages(["samba"]), Group(group)]
        for user in params.users:
            steps.append(SystemUser(user.name, groups=[group]))
            if user.password:
                password = secret(user.password)
                steps.append(Always(f"Set the Samba password for {user.name}",
                                    f"smbpasswd -a -s {q(user.name)} >/dev/null",
                                    input=f"{password}\n{password}\n"))
            else:
                steps.append(Command(f"Check {user.name} already has a Samba password",
                                     test=f"pdbedit -L -u {q(user.name)} >/dev/null 2>&1",
                                     run=f"echo '{user.name} has no Samba password yet: give one' >&2; exit 1"))
        steps += [
            Directory(params.path, mode="2770", owner="root", group=group),
            Command("Turn off SMB1 (the old tool turned it on)",
                    test=f"! grep -Eqi '^[[:space:]]*(server|client) min protocol[[:space:]]*=[[:space:]]*NT1' "
                         f"{SMB_CONF}",
                    run=f"sed -i -E '/^[[:space:]]*(server|client) min protocol[[:space:]]*=[[:space:]]*NT1/Id' "
                        f"{SMB_CONF} && smbcontrol all reload-config || true"),
            managed_block_step(params.name, share_block(params)),
            Service("smbd"),
            Firewall("Samba"),
        ]
        return steps

    async def status(self, ctx: Context) -> Status:
        result = await service_status(ctx, "smbd", package="samba")
        if result.installed:
            shares = re.findall(r"# BEGIN homelab-kit share (\S+)", await ctx.read(f"cat {SMB_CONF} 2>/dev/null"))
            result.detail = f"shares: {', '.join(shares)}" if shares else "no shares from this app"
        return result


# ------------------------------------------------------------------------------------------------- FileBrowser

FILEBROWSER_ARCH = {"amd64": "amd64", "arm64": "arm64", "armhf": "armv7"}
FB_DB = "/var/lib/filebrowser/filebrowser.db"


class FileBrowserParams(BaseModel):
    """FileBrowser options."""

    model_config = ConfigDict(extra="forbid")

    root: str = Field(default="/srv", title="Folder to browse", pattern=PATH)
    port: int = Field(default=8080, ge=1024, le=65535, title="Port")
    admin_password: SecretStr | None = Field(
        default=None, title="Admin password", min_length=12,
        description="For the first install. Blank: FileBrowser makes one and prints it in its log.")


class FileBrowser(Task):
    """FileBrowser from its GitHub release, as its own user in the media group."""

    id = "filebrowser"
    title = "FileBrowser"
    group = "Files"
    summary = "Browse, upload and share files from a web page."
    ports = (Port(port=8080, what="Web UI (default)"),)
    install_params = FileBrowserParams
    deletes_data_on_uninstall = True
    notes = ("Runs as the filebrowser user (in the media group), not root, so it sees what that group may see. "
             "The admin password is passed to FileBrowser's own command once, on the host.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Service("filebrowser", running=False),
                    RemoveFiles(["/etc/systemd/system/filebrowser.service", "/usr/local/bin/filebrowser"],
                                title="Remove FileBrowser and its service"),
                    RemoveFiles(["/var/lib/filebrowser"], title="Delete FileBrowser's users and settings",
                                destructive=True)]
        assert isinstance(params, FileBrowserParams)
        arch = FILEBROWSER_ARCH.get(facts.arch)
        if arch is None:
            raise StepFailed(f"FileBrowser has no build for this CPU ({facts.arch})")
        url = f"https://github.com/filebrowser/filebrowser/releases/latest/download/linux-{arch}-filebrowser.tar.gz"
        init = (f"filebrowser -d {FB_DB} config init >/dev/null && chown filebrowser:filebrowser {FB_DB}")
        password = secret(params.admin_password)
        if password:
            init += (f" && IFS= read -r pw && filebrowser -d {FB_DB} users add admin \"$pw\" --perm.admin >/dev/null"
                     f" && chown filebrowser:filebrowser {FB_DB}")
        service = f"""[Unit]
Description=FileBrowser (homelab-kit)
After=network.target

[Service]
User=filebrowser
Group=media
UMask=0002
ExecStart=/usr/local/bin/filebrowser -d {FB_DB} -a 0.0.0.0 -p {params.port} -r {params.root}
Restart=on-failure

[Install]
WantedBy=multi-user.target
"""
        return [
            AptPackages(["curl"]),
            Group("media"),
            SystemUser("filebrowser", groups=["media"]),
            Command(f"Download FileBrowser for {arch}", test="test -x /usr/local/bin/filebrowser",
                    run=(f"tmp=$(mktemp -d) && curl -fsSL {q(url)} | tar -xz -C \"$tmp\" filebrowser && "
                         "install -m 0755 \"$tmp/filebrowser\" /usr/local/bin/filebrowser; status=$?; "
                         "rm -rf \"$tmp\"; exit $status"), timeout=600),
            Directory("/var/lib/filebrowser", mode="0750", owner="filebrowser", group="filebrowser"),
            Command("Create FileBrowser's database" + (" and admin user" if password else ""),
                    test=f"test -s {FB_DB}", run=init, input=f"{password}\n" if password else None),
            Unit("filebrowser.service", service, notify="filebrowser"),
            Service("filebrowser"),
            Firewall(f"{params.port}/tcp"),
        ]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "filebrowser", path="/usr/local/bin/filebrowser",
                                    version_command="/usr/local/bin/filebrowser version 2>/dev/null")


# ---------------------------------------------------------------------------------------------------- Nextcloud


class NextcloudParams(BaseModel):
    """Nextcloud options."""

    model_config = ConfigDict(extra="forbid")

    admin_user: str = Field(default="admin", title="Admin user", pattern=r"^[A-Za-z0-9._-]+$")
    admin_password: SecretStr | None = Field(
        default=None, title="Admin password", min_length=10,
        description="Blank: Nextcloud asks for one the first time you open it.")


class Nextcloud(Task):
    """Nextcloud from its snap (as nas-utility did), with its data in the snap's own folder."""

    id = "nextcloud"
    title = "Nextcloud"
    group = "Files"
    summary = "Your own file sync and sharing cloud, from the nextcloud snap."
    ports = (Port(port=80, what="HTTP"), Port(port=443, what="HTTPS"))
    install_params = NextcloudParams
    deletes_data_on_uninstall = True
    notes = ("The old script pointed the data folder at /srv, which the snap can't reach. This keeps the snap's "
             "own data folder. Not tried on a real host yet.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Snap("nextcloud", absent=True, purge=True), Snap("nextcloud", absent=True),
                    Firewall("80/tcp", absent=True), Firewall("443/tcp", absent=True)]
        assert isinstance(params, NextcloudParams)
        steps: list[Step] = [AptPackages(["snapd"]), Snap("nextcloud"), Firewall("80/tcp"), Firewall("443/tcp")]
        password = secret(params.admin_password)
        if password:
            steps.append(Command(
                "Create the admin account",
                test="nextcloud.occ status 2>/dev/null | grep -q 'installed: true'",
                run=f"IFS= read -r pw && nextcloud.manual-install {q(params.admin_user)} \"$pw\"",
                input=f"{password}\n", timeout=900))
        return steps

    async def status(self, ctx: Context) -> Status:
        listed = (await ctx.read("snap list nextcloud 2>/dev/null", sudo=False)).splitlines()
        installed = len(listed) > 1
        version = listed[1].split()[1] if installed else None
        return Status(installed=installed, running=True if installed else None, version=version)


# ------------------------------------------------------------------------------------------------------ Backups

BACKUP_SCRIPT = r"""#!/bin/sh
# homelab-kit backup: one dated snapshot per run; unchanged files are hard links to the previous snapshot.
set -eu
DEST=$(sed -n 's/^DEST=//p' /etc/homelab-kit/backup.conf)
KEEP=$(sed -n 's/^KEEP=//p' /etc/homelab-kit/backup.conf)
[ -n "$DEST" ] && [ "$KEEP" -ge 1 ]
mkdir -p "$DEST"
stamp=$(date +%Y-%m-%d_%H%M%S)
latest=$(ls -1d "$DEST"/20*[0-9] 2>/dev/null | tail -n 1 || true)
work="$DEST/$stamp.partial"
mkdir -p "$work"
while IFS= read -r src || [ -n "$src" ]; do
  [ -n "$src" ] || continue
  if [ ! -e "$src" ]; then echo "skipped (missing): $src"; continue; fi
  name=$(printf '%s' "$src" | sed 's|^/||; s|/|+|g')
  if [ -n "$latest" ] && [ -d "$latest/$name" ]; then
    rsync -a --delete --link-dest="$latest/$name" "$src/" "$work/$name/"
  else
    rsync -a --delete "$src/" "$work/$name/"
  fi
  echo "backed up: $src"
done < /etc/homelab-kit/backup.list
mv "$work" "$DEST/$stamp"
ls -1d "$DEST"/20*[0-9] | head -n -"$KEEP" | xargs -r rm -rf
echo "snapshot: $DEST/$stamp"
"""


class BackupParams(BaseModel):
    """What to back up, where, and when."""

    model_config = ConfigDict(extra="forbid")

    sources: list[str] = Field(min_length=1, title="Folders to back up")
    destination: str = Field(default="/srv/backups/homelab", title="Backup folder", pattern=PATH)
    schedule: str = Field(default="Sun *-*-* 03:00:00", title="When (systemd calendar)",
                          pattern=r"^[A-Za-z0-9 *:,./~-]+$",
                          description="For example: daily, Sun *-*-* 03:00:00, or *-*-* 02:30:00")
    keep: int = Field(default=8, ge=1, le=365, title="Snapshots to keep")

    @field_validator("sources")
    @classmethod
    def absolute(cls, values: list[str]) -> list[str]:
        """Absolute folder paths, without the system folders' roots."""
        for value in values:
            if not re.match(PATH, value):
                raise ValueError(f"{value} is not an absolute path")
            if value.rstrip("/") in ("", "/"):
                raise ValueError("back up folders, not the whole disk")
        return values

    @field_validator("destination")
    @classmethod
    def safe_destination(cls, value: str) -> str:
        """Not a system folder."""
        return not_system_path(value)


class RestoreParams(BaseModel):
    """Copy one folder out of a snapshot into an empty folder."""

    model_config = ConfigDict(extra="forbid")

    snapshot: str = Field(title="Snapshot", pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}_[0-9]{6}$",
                          description="A snapshot's name, like 2026-12-13_030000")
    source: str = Field(title="Backed-up folder", pattern=PATH, description="As listed in the backup, e.g. /srv/share")
    target: str = Field(title="Restore into", pattern=PATH,
                        description="An empty or new folder. Restores never write over the live folder.")
    destination: str = Field(default="/srv/backups/homelab", title="Backup folder", pattern=PATH)

    @field_validator("target")
    @classmethod
    def safe_target(cls, value: str) -> str:
        """Not a system folder."""
        return not_system_path(value)


class BackupJob(Task):
    """Scheduled rsync snapshots with a systemd timer (nas-utility's "Backup CRON", working, with pruning)."""

    id = "backup-job"
    title = "Scheduled backups"
    group = "Files"
    summary = "Dated rsync snapshots of the folders you choose, on a schedule, keeping the newest few."
    install_params = BackupParams
    extra_actions: ClassVar = {"run-now": ("Back up now", NoParams), "restore": ("Restore a folder", RestoreParams)}
    notes = ("Replaces the old \"Upload Backup\", which copied the backup over the live system with --delete. A "
             "restore here only fills an empty folder you name; you move things back yourself.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Service("homelab-kit-backup.timer", running=False),
                    RemoveFiles(["/etc/systemd/system/homelab-kit-backup.timer",
                                 "/etc/systemd/system/homelab-kit-backup.service",
                                 "/usr/local/lib/homelab-kit/backup.sh", "/etc/homelab-kit/backup.conf",
                                 "/etc/homelab-kit/backup.list"],
                                title="Remove the backup job (the snapshots stay)")]
        if action == "run-now":
            return [Always("Run the backup now and wait for it",
                           "systemctl start homelab-kit-backup.service && "
                           "journalctl -u homelab-kit-backup.service -n 20 --no-pager -o cat")]
        if action == "restore":
            assert isinstance(params, RestoreParams)
            name = params.source.lstrip("/").replace("/", "+")
            source = f"{params.destination.rstrip('/')}/{params.snapshot}/{name}/"
            target = params.target
            script = (f"test -d {q(source)} || {{ echo 'Not in that snapshot: {params.source}'; exit 1; }}; "
                      f"if [ -e {q(target)} ] && [ -n \"$(ls -A {q(target)} 2>/dev/null)\" ]; then "
                      f"echo '{target} is not empty'; exit 1; fi; "
                      f"mkdir -p {q(target)} && rsync -a {q(source)} {q(target)}/")
            return [Always(f"Copy {params.source} from {params.snapshot} into {target}", script)]
        assert isinstance(params, BackupParams)
        service = """[Unit]
Description=homelab-kit backup
After=local-fs.target

[Service]
Type=oneshot
Nice=10
IOSchedulingClass=idle
ExecStart=/usr/local/lib/homelab-kit/backup.sh
"""
        timer = f"""[Unit]
Description=homelab-kit backup schedule

[Timer]
OnCalendar={params.schedule}
Persistent=true

[Install]
WantedBy=timers.target
"""
        return [
            AptPackages(["rsync"]),
            Command(f"Check the schedule \"{params.schedule}\"", test=f"systemd-analyze calendar {q(params.schedule)}",
                    run=f"systemd-analyze calendar {q(params.schedule)}", sudo=False),
            Directory(params.destination, mode="0750"),
            File("/usr/local/lib/homelab-kit/backup.sh", BACKUP_SCRIPT, mode="0755"),
            File("/etc/homelab-kit/backup.conf", f"DEST={params.destination}\nKEEP={params.keep}", mode="0600"),
            File("/etc/homelab-kit/backup.list", "\n".join(params.sources), mode="0600"),
            Unit("homelab-kit-backup.service", service),
            Unit("homelab-kit-backup.timer", timer, notify="homelab-kit-backup.timer"),
            Service("homelab-kit-backup.timer"),
        ]

    async def status(self, ctx: Context) -> Status:
        installed = await ctx.test("test -f /etc/systemd/system/homelab-kit-backup.timer", sudo=False)
        if not installed:
            return Status(installed=False)
        running = await ctx.test("systemctl is-active --quiet homelab-kit-backup.timer", sudo=False)
        dest = (await ctx.read("sed -n 's/^DEST=//p' /etc/homelab-kit/backup.conf")).strip()
        latest = (await ctx.read(f"ls -1d {q(dest)}/20*[0-9] 2>/dev/null | tail -n 1")).strip() if dest else ""
        detail = f"newest snapshot: {latest.rsplit('/', 1)[-1]}" if latest else "no snapshot yet"
        return Status(installed=True, running=running, detail=detail)


TASKS = (SambaShare(), FileBrowser(), Nextcloud(), BackupJob())
