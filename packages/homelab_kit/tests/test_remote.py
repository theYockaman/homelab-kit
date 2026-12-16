"""The SSH layer's pure parts and the step engine, against a FakeShell."""

from __future__ import annotations

import pytest

from homelab_kit.remote import shell as ssh
from homelab_kit.remote.facts import PROBE, parse
from homelab_kit.remote.fake import FakeShell
from homelab_kit.remote.steps import (
    AptPackages,
    Command,
    Context,
    File,
    Firewall,
    RemoveFiles,
    Service,
    StepFailed,
    Unit,
    execute,
)

UBUNTU = """os_id=ubuntu
os_like=debian
os_version=24.04
codename=noble
os_name=Ubuntu 24.04.1 LTS
arch=amd64
kernel=6.8.0
hostname=nas
uid=1000
has_systemctl=1
has_apt-get=1
has_ufw=1
has_snap=0
has_docker=0
has_tailscale=0
has_netplan=1
systemd_running=1
uptime_seconds=3600
disk_used_pct=42
disk_total_kb=1000
mem_total_kb=2000
mem_available_kb=1000
load=0.15
tailscale_ip="""


def ubuntu():
    return parse(UBUNTU)


def context(shell: FakeShell, *, dry_run: bool = False) -> tuple[Context, list[tuple[str, str]]]:
    lines: list[tuple[str, str]] = []
    return Context(shell=shell, facts=ubuntu(), log=lambda level, text: lines.append((level, text)),
                   dry_run=dry_run), lines


def test_facts_parse() -> None:
    facts = ubuntu()
    assert facts.supported and facts.family == "ubuntu" and facts.codename == "noble"
    assert facts.has("ufw") and not facts.has("docker")
    assert facts.load == 0.15 and facts.disk_used_pct == 42 and facts.uid == 1000
    mint = parse("os_id=linuxmint\nos_like=ubuntu debian\nhas_apt-get=1")
    assert mint.family == "ubuntu" and mint.supported
    fedora = parse("os_id=fedora\nhas_apt-get=0")
    assert not fedora.supported
    assert "sudo" not in PROBE   # the probe is read-only and never needs root


def test_redactor_and_sudo_wrapping() -> None:
    redact = ssh.Redactor(["hunter22", "", "ab"])
    assert redact("pw=hunter22 x ab") == "pw=*** x ab"
    assert ssh.wrap("echo hi", "root", sudo=True) == "sh -c 'echo hi'"
    assert ssh.wrap("echo hi", "nopasswd", sudo=True) == "sudo -n -- sh -c 'echo hi'"
    assert ssh.wrap("echo hi", "password", sudo=True).startswith("sudo -k -S -p '' -- ")
    assert ssh.wrap("echo hi", "password", sudo=False) == "sh -c 'echo hi'"
    command = ssh.install_command("/tmp/x", "/etc/a b", mode="0600", owner="root", group="media")
    assert "install -D -m 0600 -o root -g media /tmp/x '/etc/a b'" in command and "rm -f /tmp/x" in command


def test_generated_keys_round_trip() -> None:
    private, public = ssh.generate_key()
    assert public.startswith("ssh-ed25519 ") and ssh.public_key_of(private) == public
    assert ssh.fingerprint(public).startswith("SHA256:")


async def test_apt_installs_only_missing_packages() -> None:
    shell = FakeShell().on(r"dpkg-query .* curl", 0, "install ok installed")
    shell.on(r"dpkg-query .* git", 1, "")
    ctx, _ = context(shell)
    step = AptPackages(["curl", "git"])
    assert not await step.check(ctx)
    shell.on(r"apt-get install", 0, "")
    await step.apply(ctx)
    assert shell.ran(r"apt-get install -y --no-install-recommends git$")
    assert not shell.ran(r"apt-get install .*curl")


async def test_dry_run_changes_nothing_and_says_what_it_would_do() -> None:
    shell = FakeShell(default=1)
    ctx, lines = context(shell, dry_run=True)
    outcome = await execute(ctx, [AptPackages(["samba"]), File("/etc/x.conf", "a=1")])
    assert outcome.would == 2 and outcome.changed == 0
    assert not any(c.sudo and "apt-get install" in c.command for c in shell.calls)
    assert not shell.files
    assert any(level == "would" and "a=1" in text for level, text in lines)


async def test_secret_files_are_not_shown_in_a_dry_run() -> None:
    ctx, lines = context(FakeShell(default=1), dry_run=True)
    await execute(ctx, [File("/etc/env", "PASSWORD=s3cret!", secret=True)])
    assert not any("s3cret" in text for _, text in lines)


async def test_files_are_idempotent() -> None:
    shell = FakeShell(default=1)
    ctx, _ = context(shell)
    step = File("/etc/app.conf", "port=1\n", mode="0640", owner="root")
    first = await execute(ctx, [step])
    assert first.changed == 1 and shell.files["/etc/app.conf"][0] == "port=1\n"
    second = await execute(ctx, [step])
    assert second.done == 1 and second.changed == 0
    once = File("/etc/created", "x", create_only=True)
    shell.on(r"test -e '?/etc/created", 0)
    assert await once.check(ctx)


async def test_destructive_steps_need_permission() -> None:
    shell = FakeShell().on(r"test -e", 0)
    ctx, lines = context(shell)
    outcome = await execute(ctx, [RemoveFiles(["/var/lib/app"], destructive=True)])
    assert outcome.skipped == 1 and not shell.ran("rm -rf")
    assert any(level == "skip" for level, _ in lines)
    step = RemoveFiles(["/var/lib/app"], destructive=True)
    await step.apply(ctx)                   # allowed: execute(..., allow_destructive=True) gets this far
    assert shell.ran(r"rm -rf -- /var/lib/app")


async def test_refuses_to_remove_system_folders() -> None:
    shell = FakeShell().on(r"test -e", 0)
    ctx, _ = context(shell)
    with pytest.raises(StepFailed):
        await RemoveFiles(["/etc/"]).apply(ctx)


async def test_a_changed_unit_restarts_its_service() -> None:
    shell = FakeShell(default=0)
    ctx, _ = context(shell)
    shell.default = 1
    shell.on(r"systemctl is-(enabled|active)", 0)
    shell.on(r"systemctl (daemon-reload|enable|restart|start)", 0)
    await execute(ctx, [Unit("demo.service", "[Service]\nExecStart=/bin/true"),
                        Service("demo")])
    assert not shell.ran("systemctl restart")          # no notify: an unchanged running service is left alone
    shell.files.clear()
    await execute(ctx, [Unit("demo.service", "[Service]\nExecStart=/bin/false", notify="demo"), Service("demo")])
    assert shell.ran("systemctl restart 'demo'|systemctl restart demo")


async def test_failure_stops_the_run() -> None:
    shell = FakeShell(default=1)
    ctx, _ = context(shell)
    with pytest.raises(StepFailed):
        await execute(ctx, [Command("Make it so", test="false", run="false"), File("/etc/never", "x")])
    assert "/etc/never" not in shell.files


async def test_firewall_is_skipped_without_ufw() -> None:
    ctx, _ = context(FakeShell(default=1))
    ctx.facts = parse(UBUNTU.replace("has_ufw=1", "has_ufw=0"))
    assert await Firewall("8080/tcp").check(ctx)
