"""The app's MCP tools, through a real server and a real MCP client."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from homelab_kit.core.cli import mcp_command
from homelab_kit.core.config import load_config
from homelab_kit.core.mcp import collect_tools, token_store
from homelab_kit.features.hosts import access
from homelab_kit.features.hosts.access import hosts
from homelab_kit.features.hosts.service import HostIn
from homelab_kit.features.network import probes
from homelab_kit.features.users.service import UsersService
from homelab_kit.remote import shell as ssh
from homelab_kit.remote.fake import FakeShell
from homelab_kit_api.main import create_app
from tool_kit import TokenFile, connect
from tool_kit.mcp.client.import_tools import import_tools
from tool_kit.registry.execution import ToolExecutor
from tool_kit.testing.mcp_check import check_server

PASSWORD = "correct horse battery"
UBUNTU = ("os_id=ubuntu\nos_like=debian\nos_version=24.04\ncodename=noble\nos_name=Ubuntu 24.04 LTS\narch=amd64\n"
          "kernel=6.8\nhas_apt-get=1\nhas_systemctl=1\nhas_ufw=1\nsystemd_running=1\nuid=1000\n")
_, SERVER_KEY = ssh.generate_key("server")


class Server:
    """The running API, with a user and their MCP tokens."""

    def __init__(self, app: FastAPI, url: str):
        """Add an admin and a staff user, and make the staff user's tokens."""
        self.app, self.url = app, url
        self.running = app.state.app
        with self.running.session() as session:
            users = UsersService(session)
            self.admin = users.create("admin", PASSWORD, "admin")
            self.user = users.create("sam", PASSWORD)
        self.tokens: TokenFile = token_store(self.running.cfg, lambda: self.running)
        self.read, _ = self.tokens.create("reader", user_id=self.user.id)
        self.write, self.write_row = self.tokens.create("writer", user_id=self.user.id, write=True)


@pytest.fixture
def server(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Server]:
    """The API on a free port, with MCP on (or as ``request.param`` says)."""
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir()
    app = create_app(load_config(tmp_path, use_local=False, mcp={"enabled": getattr(request, "param", True)}))
    api = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=api.run, daemon=True)
    thread.start()
    while not api.started:
        assert thread.is_alive(), "the API did not start"
        time.sleep(0.05)
    port = api.servers[0].sockets[0].getsockname()[1]
    yield Server(app, f"http://127.0.0.1:{port}")
    api.should_exit = True
    thread.join(10)


def bearer(token: str) -> dict[str, str]:
    """The sign-in header."""
    return {"Authorization": f"Bearer {token}"}


async def test_the_shared_rules(server: Server) -> None:
    """Sign-in, refusals, names, and approval for changes: the check every app passes."""
    old, row = server.tokens.create("old", user_id=server.user.id)
    server.tokens.revoke(row.id)
    checks = await check_server(f"{server.url}/mcp", server.read, write_token=server.write, revoked_token=old)
    assert [c for c in checks if not c.ok] == []


@pytest.mark.parametrize("server", [False], indirect=True)
def test_off_by_default(server: Server) -> None:
    """Without ``[mcp] enabled`` there is nothing at /mcp, even for a good token."""
    assert httpx.post(f"{server.url}/mcp", json={}, headers=bearer(server.write)).status_code == 404
    assert load_config(server.running.cfg.root, use_local=False).mcp.enabled is False


class Lab:
    """SSH replaced by FakeShells that answer like an Ubuntu server (as in test_homelab.py)."""

    def __init__(self) -> None:
        self.shells: list[FakeShell] = []

    async def connect(self, target: ssh.Target) -> ssh.Shell:
        shell = FakeShell(default=1).on(r"os-release", 0, UBUNTU)
        self.shells.append(shell)
        return shell


def add_host(server: Server, *, trusted: bool = True) -> int:
    """A host in the app, its key trusted unless asked otherwise."""
    with server.running.session() as session:
        found = hosts(server.running, session)
        host = found.add(HostIn(name="nas" if trusted else "new", address="192.168.1.20", username="pi"))
        if trusted:
            found.trust(host.id, SERVER_KEY)
            found.record_check(host.id, error="timed out")
    return host.id


async def test_reads_and_dry_runs(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """Members read hosts, tasks and runs; only an admin's dry run reaches a server, and it changes nothing."""
    lab = Lab()
    monkeypatch.setitem(access.CONNECT, "fn", lab.connect)
    nas, new = add_host(server), add_host(server, trusted=False)
    admin, _ = server.tokens.create("admin", user_id=server.admin.id, write=True)
    async with connect(f"{server.url}/mcp", headers=bearer(server.write)) as session:
        member = ToolExecutor(await import_tools(session, confirm="writes"), authorize=lambda *_: True)
        listed = (await member.call("list_hosts", {})).structured_content["hosts"]
        assert [(h["name"], h["trusted"], h["reachable"], h["check_error"]) for h in listed] == [
            ("nas", True, False, "timed out"), ("new", False, None, None)]
        assert "password" not in str(listed) and "key_path" not in listed[0]
        assert (await member.call("get_host", {"host_id": nas})).structured_content["facts"]["error"] == "timed out"
        assert "Use list_hosts" in (await member.call("get_host", {"host_id": 99})).text
        tasks = (await member.call("list_tasks", {})).structured_content["tasks"]
        assert {"python", "samba-share"} <= {t["id"] for t in tasks}
        assert "Only an admin" in (await member.call("dry_run_task", {"host_id": nas, "task_id": "python"})).text
    async with connect(f"{server.url}/mcp", headers=bearer(admin)) as session:
        tools = await import_tools(session, confirm="writes")
        assert (await ToolExecutor(tools).call("dry_run_task", {"host_id": nas, "task_id": "python"})).pending_approval
        person = ToolExecutor(tools, authorize=lambda *_: True)
        assert "isn't trusted" in (await person.call("dry_run_task", {"host_id": new, "task_id": "python"})).text
        assert "Use list_tasks" in (await person.call("dry_run_task", {"host_id": nas, "task_id": "nope"})).text
        assert "has no action" in (await person.call("dry_run_task", {"host_id": nas, "task_id": "python",
                                                                      "action": "explode"})).text
        started = (await person.call("dry_run_task", {"host_id": nas, "task_id": "python"})).structured_content
        assert started["dry_run"] is True
        for _ in range(100):
            runs = (await person.call("list_runs", {"host_id": nas})).structured_content["runs"]
            if runs[0]["status"] in ("succeeded", "failed"):
                break
            await asyncio.sleep(0.05)
        assert (runs[0]["id"], runs[0]["dry_run"], runs[0]["status"]) == (started["run_id"], True, "succeeded")
        log = (await person.call("read_run_log", {"run_id": started["run_id"]})).structured_content["lines"]
        assert any("Dry run" in line for line in log)
    changed = [c for shell in lab.shells for c in shell.commands if c.startswith(("apt-get install", "sudo apt-get install"))]
    assert changed == []


async def test_network_lookups(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ping and DNS answer through the app's own probes, and bad input comes back as a message."""
    async def answer(target: str, count: int = 4) -> probes.PingResult:
        return probes.summarize(target, "icmp", [1.0] * count)

    monkeypatch.setattr(probes, "ping", answer)
    async with connect(f"{server.url}/mcp", headers=bearer(server.read)) as session:
        reader = ToolExecutor(await import_tools(session, confirm="writes"))
        assert (await reader.call("ping_host", {"target": "nas.local", "count": 2})).structured_content["target"] == "nas.local"
        assert (await reader.call("look_up_dns", {"name": "bad name!"})).is_error


async def test_tokens_stay_in_their_lane(server: Server) -> None:
    """An MCP token doesn't open the REST API, an API token doesn't open /mcp, and deactivating the user stops both."""
    with server.running.session() as session:
        api_token, _ = UsersService(session).create_token(server.user.id, "script")
    async with httpx.AsyncClient(base_url=server.url) as http:

        async def mcp_status(token: str) -> int:
            """What /mcp says to a token (400: signed in, but not an MCP message)."""
            return (await http.post("/mcp", json={}, headers=bearer(token))).status_code

        assert (await http.get("/api/hosts", headers=bearer(server.write))).status_code == 401
        assert (await http.get("/api/hosts", headers=bearer(api_token))).status_code == 200
        assert await mcp_status(api_token) == 401
        assert await mcp_status(server.read) not in (401, 403, 404)
        with server.running.session() as session:
            UsersService(session).update(server.user.id, active=False)
        assert await mcp_status(server.read) == 401


def test_token_command(server: Server, capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit mcp create`` prints a token once; ``revoke`` stops it."""
    cfg = server.running.cfg
    assert mcp_command(cfg, ["create", "Winston", "--user", "sam"]) == 0
    token = capsys.readouterr().out.split()[0]
    assert server.tokens.authenticate(token).access == "read"
    assert mcp_command(cfg, ["create", "x", "--user", "nobody"]) == 1
    assert mcp_command(cfg, ["revoke", server.tokens.tokens()[0].id]) == 0
    assert server.tokens.authenticate(token) is None


def test_the_stdio_token_is_not_a_setting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``homelab_kit mcp stdio`` reads its token from HOMELAB_KIT_MCP_TOKEN, so loading settings must leave it alone
    (a setting it didn't know would stop the app, and print the token in the error)."""
    monkeypatch.setenv("HOMELAB_KIT_MCP_TOKEN", "mcp_not_a_setting")
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir()
    assert "not_a_setting" not in str(load_config(tmp_path, use_local=False).model_dump())


def test_every_tool_is_described() -> None:
    """Arguments a model has to fill in are explained or plainly named."""
    assert [t.name for t in collect_tools() if not t.description] == []
