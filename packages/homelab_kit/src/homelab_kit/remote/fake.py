"""``FakeShell``: a ``Shell`` with scripted answers, for tests and for planning without a connection."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from homelab_kit.remote.shell import CommandResult, OutputHandler


@dataclass
class Call:
    """One command the fake was asked to run."""

    command: str
    sudo: bool
    input: str | None


@dataclass
class FakeShell:
    """Answers commands from ``rules`` (regex -> (exit status, output)); anything else exits ``default``.

    Files written with ``write_file`` are kept in ``files`` and ``cat <path>`` returns them, so idempotency checks
    that compare file contents see what an earlier step wrote. Likewise a successful ``apt-get install`` adds to
    ``packages``, which ``dpkg-query`` then reports as installed (and ``apt-get remove/purge`` takes away).
    """

    rules: list[tuple[str, int, str]] = field(default_factory=list)
    default: int = 0
    calls: list[Call] = field(default_factory=list)
    files: dict[str, tuple[str, str, str]] = field(default_factory=dict)   # path -> (content, mode, owner)
    packages: set[str] = field(default_factory=set)    # what a successful apt-get install put there
    closed: bool = False

    def on(self, pattern: str, status: int = 0, output: str = "") -> FakeShell:
        """Answer commands matching ``pattern`` (searched, not anchored). Later rules win."""
        self.rules.insert(0, (pattern, status, output))
        return self

    @property
    def commands(self) -> list[str]:
        """Every command run, in order."""
        return [call.command for call in self.calls]

    def ran(self, pattern: str) -> bool:
        """Whether any command matched ``pattern``."""
        return any(re.search(pattern, command) for command in self.commands)

    async def run(self, command: str, *, sudo: bool = False, input: str | None = None,
                  on_output: OutputHandler | None = None, timeout: float | None = None) -> CommandResult:
        """Record the call and answer it."""
        self.calls.append(Call(command, sudo, input))
        cat = re.fullmatch(r"cat (\S+) 2>/dev/null", command)
        stat = re.fullmatch(r"stat -c '%a %U' (\S+) 2>/dev/null", command)
        dpkg = re.match(r"dpkg-query -W .* '?([A-Za-z0-9.+:-]+)'? 2>/dev/null$", command)
        if dpkg and dpkg.group(1) in self.packages:
            output, status = "install ok installed", 0
        elif cat and cat.group(1).strip("'") in self.files:
            output, status = self.files[cat.group(1).strip("'")][0], 0
        elif stat and stat.group(1).strip("'") in self.files:
            _, mode, owner = self.files[stat.group(1).strip("'")]
            output, status = f"{mode.lstrip('0') or '0'} {owner}", 0
        else:
            status, output = self.default, ""
            for pattern, rule_status, rule_output in self.rules:
                if re.search(pattern, command):
                    status, output = rule_status, rule_output
                    break
            apt = re.search(r"apt-get (install|remove|purge)\b(.*)", command)
            if apt and status == 0:
                names = {word.strip("'") for word in apt.group(2).split() if not word.startswith("-")}
                if apt.group(1) == "install":
                    self.packages |= names
                else:
                    self.packages -= names
        if on_output:
            for line in output.splitlines():
                on_output(line)
        return CommandResult(status, output)

    async def write_file(self, path: str, content: str, *, mode: str = "0644", owner: str = "root",
                         group: str | None = None) -> None:
        """Keep the file."""
        self.calls.append(Call(f"<write {path} mode={mode} owner={owner}:{group or ''}>", True, None))
        self.files[path] = (content, mode, owner)

    async def close(self) -> None:
        """Mark closed."""
        self.closed = True
