"""Typed, idempotent steps: each one checks the host first and only changes what isn't done yet.

A step has a ``title``, a read-only ``check`` (True means already done) and an ``apply``. ``execute`` runs a list of
them: check, then apply (or, on a dry run, say what it would do), then check again to confirm it worked.
"""

from __future__ import annotations

import posixpath
import shlex
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from homelab_kit.remote.facts import Facts
from homelab_kit.remote.shell import CommandResult, Redactor, Shell, ShellError

Level = Literal["info", "step", "ok", "skip", "would", "change", "output", "warn", "error"]
LogFn = Callable[[Level, str], None]

APT_ENV = "DEBIAN_FRONTEND=noninteractive"
APT_INSTALL = f"{APT_ENV} apt-get install -y --no-install-recommends"


class StepFailed(RuntimeError):
    """A step's command failed or it did not take effect."""


@dataclass
class Context:
    """One run against one host."""

    shell: Shell
    facts: Facts
    log: LogFn
    dry_run: bool = False
    redact: Redactor = field(default_factory=Redactor)
    reconnect: Callable[[str], Awaitable[Shell]] | None = None   # static IP: connect to the new address
    notes: dict[str, str] = field(default_factory=dict)          # results a later step or the run summary uses

    async def sh(self, command: str, *, sudo: bool = True, input: str | None = None, timeout: float = 1800,
                 quiet: bool = False) -> CommandResult:
        """Run a changing command as root, streaming its output to the log."""
        self.log("change", self.redact(command))
        result = await self.shell.run(command, sudo=sudo, input=input, timeout=timeout,
                                      on_output=None if quiet else (lambda line: self.log("output", line)))
        return result

    async def must(self, command: str, *, sudo: bool = True, input: str | None = None,
                   timeout: float = 1800) -> CommandResult:
        """``sh``, raising ``StepFailed`` when it exits non-zero."""
        result = await self.sh(command, sudo=sudo, input=input, timeout=timeout)
        if not result.ok:
            raise StepFailed(f"exit {result.exit_status}: {self.redact(command)}")
        return result

    async def test(self, command: str, *, sudo: bool = True, timeout: float = 120) -> bool:
        """A read-only check: whether ``command`` exits 0. Its output is not logged."""
        return (await self.shell.run(command, sudo=sudo, timeout=timeout)).ok

    async def read(self, command: str, *, sudo: bool = True, timeout: float = 120) -> str:
        """A read-only command's output (empty when it fails)."""
        result = await self.shell.run(command, sudo=sudo, timeout=timeout)
        return result.output if result.ok else ""


class Step:
    """One idempotent change. Subclasses set ``title`` and implement ``check`` and ``apply``."""

    title: str = ""
    destructive: bool = False      # deletes data: shown in red and only run when the user ticked "delete data"
    verify: bool = True            # check again after applying
    notify: str = ""               # when this step changes something, restart this service (or compose stack)

    async def check(self, ctx: Context) -> bool:
        """Whether the host already looks like this step's result. Read-only."""
        raise NotImplementedError

    async def apply(self, ctx: Context) -> None:
        """Make the change."""
        raise NotImplementedError

    def preview(self) -> str:
        """What a dry run says it would do."""
        return self.title


def q(value: str) -> str:
    """Shell-quote."""
    return shlex.quote(value)


def changed(ctx: Context, name: str) -> bool:
    """Whether an earlier step in this run changed something ``name`` reads (so it needs a restart)."""
    return f"changed:{name}" in ctx.notes


# ---------------------------------------------------------------------------------------------------- packages


@dataclass
class AptUpdate(Step):
    """Refresh the package lists (always runs, never "done"; used after adding a repository)."""

    title: str = "Refresh the package lists"
    verify: bool = False

    async def check(self, ctx: Context) -> bool:
        return False

    async def apply(self, ctx: Context) -> None:
        await ctx.must(f"{APT_ENV} apt-get update")


@dataclass
class AptPackages(Step):
    """These packages are installed (or, with ``absent``, removed)."""

    packages: Sequence[str]
    absent: bool = False
    purge: bool = False

    def __post_init__(self) -> None:
        verb = "Remove" if self.absent else "Install"
        self.title = f"{verb} {', '.join(self.packages)}"
        self.destructive = self.absent and self.purge

    async def missing(self, ctx: Context) -> list[str]:
        """The packages not in the wanted state."""
        wrong = []
        for package in self.packages:
            status = await ctx.read(f"dpkg-query -W -f='${{Status}}' {q(package)} 2>/dev/null", sudo=False)
            installed = status.strip().endswith("install ok installed")
            if installed == self.absent:
                wrong.append(package)
        return wrong

    async def check(self, ctx: Context) -> bool:
        return not await self.missing(ctx)

    async def apply(self, ctx: Context) -> None:
        todo = " ".join(q(p) for p in await self.missing(ctx))
        if self.absent:
            await ctx.must(f"{APT_ENV} apt-get {'purge' if self.purge else 'remove'} -y {todo}")
            return
        result = await ctx.sh(f"{APT_INSTALL} {todo}")
        if not result.ok:   # stale lists on a fresh host: refresh once and retry
            await ctx.must(f"{APT_ENV} apt-get update")
            await ctx.must(f"{APT_INSTALL} {todo}")


@dataclass
class AptRepository(Step):
    """A signed third-party apt repository: its key in /etc/apt/keyrings and one sources file."""

    name: str
    key_url: str
    source_line: str            # "deb [signed-by=...] https://... suite component"
    key_path: str = ""
    dearmor: bool = False       # the key is ASCII-armored but apt wants it binary under this path

    def __post_init__(self) -> None:
        self.title = f"Add the {self.name} package repository"
        self.key_path = self.key_path or f"/etc/apt/keyrings/{self.name}.asc"

    @property
    def list_path(self) -> str:
        return f"/etc/apt/sources.list.d/{self.name}.list"

    async def check(self, ctx: Context) -> bool:
        line = (await ctx.read(f"cat {q(self.list_path)} 2>/dev/null")).strip()
        return line == self.source_line and await ctx.test(f"test -s {q(self.key_path)}")

    async def apply(self, ctx: Context) -> None:
        await ctx.must(f"install -d -m 0755 {q(posixpath.dirname(self.key_path))}")
        convert = " | gpg --dearmor" if self.dearmor else ""
        await ctx.must(f"curl -fsSL {q(self.key_url)}{convert} > {q(self.key_path)}.new && "
                       f"chmod 0644 {q(self.key_path)}.new && mv {q(self.key_path)}.new {q(self.key_path)}")
        await ctx.shell.write_file(self.list_path, self.source_line + "\n", mode="0644")
        await ctx.must(f"{APT_ENV} apt-get update")

    def preview(self) -> str:
        return f"{self.title}: {self.source_line}"


@dataclass
class RemoveFiles(Step):
    """These files or folders are gone."""

    paths: Sequence[str]
    title: str = ""
    destructive: bool = False

    def __post_init__(self) -> None:
        self.title = self.title or f"Remove {', '.join(self.paths)}"

    async def check(self, ctx: Context) -> bool:
        for path in self.paths:
            if await ctx.test(f"test -e {q(path)} -o -L {q(path)}"):
                return False
        return True

    async def apply(self, ctx: Context) -> None:
        for path in self.paths:
            if path.rstrip("/") in ("", "/", "/etc", "/home", "/root", "/usr", "/var", "/srv", "/opt", "/mnt"):
                raise StepFailed(f"Refusing to remove {path}")
            await ctx.must(f"rm -rf -- {q(path)}")


@dataclass
class Snap(Step):
    """A snap is installed (or removed)."""

    name: str
    absent: bool = False
    purge: bool = False

    def __post_init__(self) -> None:
        self.title = f"{'Remove' if self.absent else 'Install'} the {self.name} snap"
        self.destructive = self.absent and self.purge

    async def check(self, ctx: Context) -> bool:
        installed = await ctx.test(f"snap list {q(self.name)} >/dev/null 2>&1", sudo=False)
        return installed != self.absent

    async def apply(self, ctx: Context) -> None:
        if self.absent:
            await ctx.must(f"snap remove {'--purge ' if self.purge else ''}{q(self.name)}")
        else:
            await ctx.must(f"snap install {q(self.name)}")


# ------------------------------------------------------------------------------------------------ files, users


@dataclass
class File(Step):
    """A file has exactly this content, mode and owner."""

    path: str
    content: str
    mode: str = "0644"
    owner: str = "root"
    group: str | None = None
    title: str = ""
    secret: bool = False                 # never show the content in a dry run
    create_only: bool = False            # the app rewrites this file itself: write it once, never overwrite
    notify: str = ""                     # restart this service when the file changes

    def __post_init__(self) -> None:
        self.title = self.title or f"{'Create' if self.create_only else 'Write'} {self.path}"
        if not self.content.endswith("\n"):
            self.content += "\n"

    async def check(self, ctx: Context) -> bool:
        if self.create_only:
            return await ctx.test(f"test -e {q(self.path)}")
        current = await ctx.read(f"cat {q(self.path)} 2>/dev/null")
        if current.rstrip("\n") != self.content.rstrip("\n"):
            return False
        stat = (await ctx.read(f"stat -c '%a %U' {q(self.path)} 2>/dev/null")).split()
        return stat == [self.mode.lstrip("0") or "0", self.owner]

    async def apply(self, ctx: Context) -> None:
        ctx.log("change", f"write {self.path} (mode {self.mode}, owner {self.owner})")
        await ctx.shell.write_file(self.path, self.content, mode=self.mode, owner=self.owner, group=self.group)

    def preview(self) -> str:
        if self.secret:
            return f"{self.title} (contents hidden: it holds a secret)"
        return f"{self.title}:\n{self.content.rstrip()}"


@dataclass
class Directory(Step):
    """A folder exists with this mode and owner."""

    path: str
    mode: str = "0755"
    owner: str = "root"
    group: str = "root"

    def __post_init__(self) -> None:
        self.title = f"Create {self.path} ({self.owner}:{self.group}, {self.mode})"

    async def check(self, ctx: Context) -> bool:
        stat = (await ctx.read(f"stat -c '%a %U %G' {q(self.path)} 2>/dev/null")).split()
        return stat == [self.mode.lstrip("0") or "0", self.owner, self.group]

    async def apply(self, ctx: Context) -> None:
        await ctx.must(f"install -d -m {self.mode} -o {q(self.owner)} -g {q(self.group)} {q(self.path)}")


@dataclass
class Group(Step):
    """A group exists."""

    name: str
    system: bool = True

    def __post_init__(self) -> None:
        self.title = f"Create the {self.name} group"

    async def check(self, ctx: Context) -> bool:
        return await ctx.test(f"getent group {q(self.name)} >/dev/null", sudo=False)

    async def apply(self, ctx: Context) -> None:
        await ctx.must(f"groupadd {'--system ' if self.system else ''}{q(self.name)}")


@dataclass
class SystemUser(Step):
    """A service account (no login, no password) exists and belongs to ``groups``."""

    name: str
    home: str | None = None
    groups: Sequence[str] = ()
    login: bool = False

    def __post_init__(self) -> None:
        extra = f" in {', '.join(self.groups)}" if self.groups else ""
        self.title = f"Create the {self.name} user{extra}"

    async def check(self, ctx: Context) -> bool:
        if not await ctx.test(f"getent passwd {q(self.name)} >/dev/null", sudo=False):
            return False
        current = (await ctx.read(f"id -nG {q(self.name)}", sudo=False)).split()
        return all(group in current for group in self.groups)

    async def apply(self, ctx: Context) -> None:
        if not await ctx.test(f"getent passwd {q(self.name)} >/dev/null", sudo=False):
            parts = ["useradd"]
            if not self.login:
                parts += ["--system", "--shell", "/usr/sbin/nologin"]
            parts += ["--home-dir", self.home or "/nonexistent"]
            parts += ["--create-home"] if self.home else ["--no-create-home"]
            parts += ["--user-group", self.name]
            await ctx.must(shlex.join(parts))
        for group in self.groups:
            await ctx.must(f"usermod -aG {q(group)} {q(self.name)}")


# ------------------------------------------------------------------------------------------- services, firewall


@dataclass
class Service(Step):
    """A systemd service is enabled and running (or stopped and disabled)."""

    name: str
    running: bool = True
    restart: bool = False          # restart it even if it is already running (after a config change)

    def __post_init__(self) -> None:
        if self.running:
            self.title = f"{'Restart' if self.restart else 'Start'} the {self.name} service (and start it at boot)"
        else:
            self.title = f"Stop the {self.name} service"
        self.verify = not self.restart

    async def check(self, ctx: Context) -> bool:
        if self.restart or (self.running and changed(ctx, self.name)):
            return False
        if not ctx.facts.systemd_running:
            return False
        enabled = await ctx.test(f"systemctl is-enabled --quiet {q(self.name)}", sudo=False)
        active = await ctx.test(f"systemctl is-active --quiet {q(self.name)}", sudo=False)
        if self.running:
            return enabled and active
        exists = await ctx.test(f"systemctl cat {q(self.name)} >/dev/null 2>&1", sudo=False)
        return not exists or (not enabled and not active)

    async def apply(self, ctx: Context) -> None:
        if not ctx.facts.systemd_running:
            raise StepFailed("systemd isn't running on this host, so services can't be started")
        await ctx.must("systemctl daemon-reload")
        if self.running:
            restart = self.restart or ctx.notes.pop(f"changed:{self.name}", None) is not None
            await ctx.must(f"systemctl enable {q(self.name)}")
            await ctx.must(f"systemctl {'restart' if restart else 'start'} {q(self.name)}")
        else:
            await ctx.sh(f"systemctl disable --now {q(self.name)}")


@dataclass
class Unit(File):
    """A systemd unit file (``File`` plus a ``daemon-reload`` when it changes)."""

    def __post_init__(self) -> None:
        if not self.path.startswith("/"):
            self.path = f"/etc/systemd/system/{self.path}"
        super().__post_init__()

    async def apply(self, ctx: Context) -> None:
        await super().apply(ctx)
        if ctx.facts.systemd_running:
            await ctx.must("systemctl daemon-reload")


@dataclass
class Firewall(Step):
    """A ufw rule allows (or no longer allows) this port. Skipped when ufw isn't installed."""

    rule: str                       # "8989/tcp" or an app profile such as "OpenSSH" or "Samba"
    absent: bool = False
    verify: bool = False

    def __post_init__(self) -> None:
        self.title = f"{'Close' if self.absent else 'Open'} {self.rule} in the firewall (ufw)"

    async def check(self, ctx: Context) -> bool:
        if not ctx.facts.has("ufw"):
            return True
        listed = await ctx.read("ufw show added 2>/dev/null")
        present = any(line.strip() == f"ufw allow {self.rule}" for line in listed.splitlines())
        return present != self.absent

    async def apply(self, ctx: Context) -> None:
        if self.absent:
            await ctx.sh(f"ufw delete allow {q(self.rule)}")
        else:
            await ctx.must(f"ufw allow {q(self.rule)}")


# -------------------------------------------------------------------------------------------------- generic


@dataclass
class Command(Step):
    """A change whose state a shell test can see: ``test`` exits 0 when done, ``run`` makes it so."""

    title: str
    test: str = ""                  # (defaults only because Step.title has one; always pass these)
    run: str = ""
    input: str | None = None
    destructive: bool = False
    sudo: bool = True
    timeout: float = 1800

    async def check(self, ctx: Context) -> bool:
        return await ctx.test(self.test, sudo=self.sudo)

    async def apply(self, ctx: Context) -> None:
        await ctx.must(self.run, sudo=self.sudo, input=self.input, timeout=self.timeout)

    def preview(self) -> str:
        return f"{self.title}: {self.run}"


@dataclass
class Always(Step):
    """A change with no observable "done" state (setting a password): runs every time, never verified."""

    title: str
    run: str = ""
    input: str | None = None
    verify: bool = False

    async def check(self, ctx: Context) -> bool:
        return False

    async def apply(self, ctx: Context) -> None:
        await ctx.must(self.run, input=self.input)

    def preview(self) -> str:
        return self.title


@dataclass
class Fn(Step):
    """A step written as two functions, for the few that need logic (static IP, managed config blocks)."""

    title: str
    checker: Callable[[Context], Awaitable[bool]] | None = None    # always pass both
    applier: Callable[[Context], Awaitable[None]] | None = None
    destructive: bool = False
    verify: bool = True
    detail: str = ""

    async def check(self, ctx: Context) -> bool:
        assert self.checker is not None
        return await self.checker(ctx)

    async def apply(self, ctx: Context) -> None:
        assert self.applier is not None
        await self.applier(ctx)

    def preview(self) -> str:
        return f"{self.title}\n{self.detail}".strip()


# ------------------------------------------------------------------------------------------------- execution


@dataclass
class Outcome:
    """How a list of steps went."""

    done: int = 0           # already in place
    changed: int = 0        # applied now
    would: int = 0          # dry run: would apply
    skipped: int = 0        # destructive and not allowed

    def summary(self, dry_run: bool) -> str:
        """One sentence for the run list."""
        if dry_run:
            return f"{self.would} to change, {self.done} already done"
        text = f"{self.changed} changed, {self.done} already done"
        return text + (f", {self.skipped} skipped" if self.skipped else "")


async def execute(ctx: Context, steps: Sequence[Step], *, allow_destructive: bool = False) -> Outcome:
    """Run ``steps`` in order; stop at the first failure (``StepFailed`` or ``ShellError``)."""
    outcome = Outcome()
    for number, step in enumerate(steps, 1):
        ctx.log("step", f"{number}/{len(steps)} {step.title}")
        if await step.check(ctx):
            ctx.log("ok", "already done")
            outcome.done += 1
            continue
        if step.destructive and not allow_destructive:
            ctx.log("skip", "skipped: it deletes data and \"Delete data\" wasn't ticked")
            outcome.skipped += 1
            continue
        if ctx.dry_run:
            ctx.log("would", "would: " + ctx.redact(step.preview()))
            outcome.would += 1
            if step.notify:
                ctx.notes[f"changed:{step.notify}"] = "1"
            continue
        try:
            await step.apply(ctx)
        except ShellError as exc:
            raise StepFailed(str(exc)) from exc
        if step.notify:
            ctx.notes[f"changed:{step.notify}"] = "1"
        if step.verify and not await step.check(ctx):
            raise StepFailed(f"{step.title}: the change didn't take effect")
        ctx.log("ok", "done")
        outcome.changed += 1
    return outcome
