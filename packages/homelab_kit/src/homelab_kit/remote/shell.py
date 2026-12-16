"""Running commands on a homelab host: the ``Shell`` protocol, the SSH implementation, and host-key trust.

Every command runs through ``sh -c`` on the host. ``sudo=True`` runs it as root:

- the login user is root: no sudo at all;
- ``sudo -n true`` works (NOPASSWD): ``sudo -n``, and no password is ever sent;
- otherwise ``sudo -k -S`` with the sudo password as the first line on stdin. ``-k`` makes sudo ask every time, so
  the password line is always read by sudo and never reaches the command.

Secrets never go on a command line when it can be avoided: they go on stdin, and every known secret is replaced
with ``***`` in anything logged.
"""

from __future__ import annotations

import asyncio
import secrets
import shlex
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Protocol

# asyncssh still names DSA keys in its type hints; the app never uses them, so don't print the warning on every start.
warnings.filterwarnings("ignore", message="DSA is deprecated", module="asyncssh")

import asyncssh  # noqa: E402

OutputHandler = Callable[[str], None]


class ShellError(RuntimeError):
    """A command failed, or the host could not be reached."""


@dataclass
class CommandResult:
    """What a command printed (stdout and stderr together) and its exit status."""

    exit_status: int
    output: str

    @property
    def ok(self) -> bool:
        """Whether it exited 0."""
        return self.exit_status == 0


class Shell(Protocol):
    """A connection to one host. ``SSHShell`` is the real one; tests use ``homelab_kit.remote.fake.FakeShell``."""

    async def run(self, command: str, *, sudo: bool = False, input: str | None = None,
                  on_output: OutputHandler | None = None, timeout: float | None = None) -> CommandResult:
        """Run ``command`` with ``sh -c``; stream its output lines to ``on_output``."""
        ...

    async def write_file(self, path: str, content: str, *, mode: str = "0644", owner: str = "root",
                         group: str | None = None) -> None:
        """Write ``content`` to ``path`` as root, atomically, with this mode and owner."""
        ...

    async def close(self) -> None:
        """Close the connection."""
        ...


class Redactor:
    """Replaces known secret values with ``***``."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        """Start with these secrets (empty and very short values are ignored)."""
        self.secrets: set[str] = set()
        self.add(*secrets)

    def add(self, *values: str | None) -> None:
        """Hide these values too."""
        for value in values:
            if value and len(value) >= 3:
                self.secrets.add(value)

    def __call__(self, text: str) -> str:
        """``text`` with every secret replaced, longest first."""
        for secret in sorted(self.secrets, key=len, reverse=True):
            text = text.replace(secret, "***")
        return text


def install_command(temp: str, path: str, *, mode: str, owner: str, group: str | None) -> str:
    """Move an uploaded temporary file into place (creating folders), then remove the temporary copy."""
    parts = ["install", "-D", "-m", mode, "-o", owner]
    if group:
        parts += ["-g", group]
    parts += [temp, path]
    return f"{shlex.join(parts)}; status=$?; rm -f {shlex.quote(temp)}; exit $status"


def wrap(command: str, sudo_mode: str, *, sudo: bool) -> str:
    """The command line that runs ``command`` in ``sh -c``, as root when ``sudo`` (see the module docstring)."""
    inner = f"sh -c {shlex.quote(command)}"
    if not sudo or sudo_mode == "root":
        return inner
    if sudo_mode == "nopasswd":
        return f"sudo -n -- {inner}"
    return f"sudo -k -S -p '' -- {inner}"


@dataclass
class SSHShell:
    """A ``Shell`` over an asyncssh connection."""

    connection: asyncssh.SSHClientConnection
    sudo_mode: str = "password"            # root | nopasswd | password: see ``detect_sudo``
    sudo_password: str | None = field(default=None, repr=False)
    redact: Redactor = field(default_factory=Redactor)

    async def detect_sudo(self) -> str:
        """Work out how to become root on this host, and remember it."""
        uid = await self.connection.run("id -u", check=False)
        if str(uid.stdout).strip() == "0":
            self.sudo_mode = "root"
        else:
            probe = await self.connection.run("sudo -n true", check=False)
            self.sudo_mode = "nopasswd" if probe.exit_status == 0 else "password"
        return self.sudo_mode

    async def run(self, command: str, *, sudo: bool = False, input: str | None = None,
                  on_output: OutputHandler | None = None, timeout: float | None = None) -> CommandResult:
        """Run one command; see ``Shell.run``."""
        line = wrap(command, self.sudo_mode, sudo=sudo)
        stdin = input or ""
        if sudo and self.sudo_mode == "password":
            if not self.sudo_password:
                raise ShellError("This host needs a sudo password. Save the host's password first.")
            stdin = f"{self.sudo_password}\n{stdin}"
        lines: list[str] = []

        async def pump() -> int:
            async with self.connection.create_process(line, stderr=asyncssh.STDOUT) as process:
                if stdin:
                    process.stdin.write(stdin)
                process.stdin.write_eof()
                async for raw in process.stdout:
                    text = self.redact(str(raw).rstrip("\r\n"))
                    lines.append(text)
                    if on_output:
                        on_output(text)
                finished = await process.wait(check=False)
                return finished.exit_status if finished.exit_status is not None else 255

        try:
            status = await asyncio.wait_for(pump(), timeout) if timeout else await pump()
        except TimeoutError as exc:
            raise ShellError(f"Timed out after {timeout:.0f}s: {self.redact(command)}") from exc
        except (OSError, asyncssh.Error) as exc:
            raise ShellError(f"Lost the connection: {exc}") from exc
        return CommandResult(status, "\n".join(lines))

    async def write_file(self, path: str, content: str, *, mode: str = "0644", owner: str = "root",
                         group: str | None = None) -> None:
        """Upload to a private temporary file over SFTP, then move it into place as root."""
        temp = f"/tmp/.homelab-kit-{secrets.token_hex(8)}"
        try:
            async with self.connection.start_sftp_client() as sftp:
                async with sftp.open(temp, "w", attrs=asyncssh.SFTPAttrs(permissions=0o600)) as handle:
                    await handle.write(content)
        except (OSError, asyncssh.Error) as exc:
            raise ShellError(f"Could not upload {path}: {exc}") from exc
        result = await self.run(install_command(temp, path, mode=mode, owner=owner, group=group), sudo=True)
        if not result.ok:
            raise ShellError(f"Could not write {path}: {result.output}")

    async def close(self) -> None:
        """Close the SSH connection."""
        self.connection.close()
        try:
            await asyncio.wait_for(self.connection.wait_closed(), 5)
        except TimeoutError:
            pass


@dataclass(frozen=True)
class Target:
    """Where and how to connect. Secrets are filled in from the secret store just before connecting."""

    address: str
    port: int = 22
    username: str = "root"
    host_key: str | None = None            # the trusted server key, OpenSSH public-key format
    password: str | None = field(default=None, repr=False)
    private_key: str | None = field(default=None, repr=False)   # OpenSSH private key text
    key_path: str | None = None
    use_agent: bool = False
    sudo_password: str | None = field(default=None, repr=False)


def fingerprint(key_line: str) -> str:
    """The SHA256 fingerprint of an OpenSSH public key line, as ``ssh-keygen -l`` shows it."""
    return asyncssh.import_public_key(key_line).get_fingerprint("sha256")


HOST_KEY_PREFERENCE = ("ssh-ed25519", "ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521")


async def scan_host_key(address: str, port: int = 22, timeout: float = 10) -> str:
    """The server's host key (OpenSSH public-key line), fetched without trusting or signing in."""
    key = None
    # Ask for the key type people check by hand first (ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub), then any.
    for algorithms in (HOST_KEY_PREFERENCE, ()):
        try:
            options = {"server_host_key_algs": list(algorithms)} if algorithms else {}
            key = await asyncio.wait_for(asyncssh.get_server_host_key(address, port, **options), timeout)
            break
        except asyncssh.KeyExchangeFailed:
            continue          # the server has none of the preferred types
        except (OSError, asyncssh.Error, TimeoutError) as exc:
            raise ShellError(f"Could not reach {address}:{port}: {exc or 'timed out'}") from exc
    if key is None:
        raise ShellError(f"{address}:{port} sent no host key")
    return key.export_public_key("openssh").decode().strip()


async def connect(target: Target, timeout: float = 15) -> SSHShell:
    """Open an ``SSHShell``. The host key must already be trusted (``scan_host_key``, then save it)."""
    if not target.host_key:
        raise ShellError("This host's key isn't trusted yet. Check its fingerprint and trust it first.")
    options: dict = {
        "port": target.port,
        "username": target.username,
        "known_hosts": ([asyncssh.import_public_key(target.host_key)], [], []),
        "connect_timeout": timeout,
        "agent_path": None,
        "client_keys": None,
        "password": None,
        "preferred_auth": "publickey,keyboard-interactive,password",
    }
    keys = []
    if target.private_key:
        keys.append(asyncssh.import_private_key(target.private_key))
    if target.key_path:
        keys.append(target.key_path)
    if keys:
        options["client_keys"] = keys
    if target.use_agent:
        options.pop("agent_path")
    if target.password:
        options["password"] = target.password
    try:
        connection = await asyncssh.connect(target.address, **options)
    except asyncssh.HostKeyNotVerifiable as exc:
        raise ShellError("The host key changed since you trusted it. If you rebuilt the server, trust its new "
                         "key; otherwise someone may be in the middle.") from exc
    except asyncssh.PermissionDenied as exc:
        raise ShellError("Sign-in was refused. Check the user name, key or password.") from exc
    except (OSError, asyncssh.Error, TimeoutError) as exc:
        raise ShellError(f"Could not connect to {target.address}:{target.port}: {exc or 'timed out'}") from exc
    shell = SSHShell(connection, sudo_password=target.sudo_password or target.password,
                     redact=Redactor([target.password or "", target.sudo_password or ""]))
    await shell.detect_sudo()
    return shell


def generate_key(comment: str = "homelab-kit") -> tuple[str, str]:
    """A new ed25519 key pair: (OpenSSH private key text, public key line)."""
    key = asyncssh.generate_private_key("ssh-ed25519", comment=comment)
    return key.export_private_key("openssh").decode(), key.export_public_key("openssh").decode().strip()


def public_key_of(private_key: str) -> str:
    """The public key line for an OpenSSH private key."""
    return asyncssh.import_private_key(private_key).export_public_key("openssh").decode().strip()
