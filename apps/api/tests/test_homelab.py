"""Hosts, runs and network tools through HTTP, with SSH replaced by a FakeShell (no network)."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from homelab_kit.core.config import load_config
from homelab_kit.features.hosts import access
from homelab_kit.features.tasks.runner import runner
from homelab_kit.features.users.service import UsersService
from homelab_kit.remote import shell as ssh
from homelab_kit.remote.fake import FakeShell
from homelab_kit_api.main import create_app

PASSWORD = "correct horse battery"
BROWSER = {"X-Requested-With": "homelab_kit"}


def make_client(tmp_path: Path) -> TestClient:
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir(exist_ok=True)
    return TestClient(create_app(load_config(tmp_path, use_local=False)))


def add_user(client: TestClient, username: str, role: str = "staff") -> None:
    running = client.app.state.app
    with running.session() as session:
        UsersService(session, running.cfg.auth).create(username, PASSWORD, role)


def sign_in(client: TestClient, username: str) -> dict[str, str]:
    response = client.post("/api/auth/login", headers=BROWSER,
                           json={"username": username, "password": PASSWORD, "bearer": True})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}

UBUNTU = ("os_id=ubuntu\nos_like=debian\nos_version=24.04\ncodename=noble\nos_name=Ubuntu 24.04 LTS\narch=amd64\n"
          "kernel=6.8\nhas_apt-get=1\nhas_systemctl=1\nhas_ufw=1\nsystemd_running=1\nuid=1000\n")
_, SERVER_KEY = ssh.generate_key("server")


class Lab:
    """The fake network: every connection gets a new FakeShell from ``make``; ``targets`` records who asked."""

    def __init__(self) -> None:
        self.targets: list[ssh.Target] = []
        self.shells: list[FakeShell] = []
        self.probe = UBUNTU
        self.fail: str | None = None

    def make(self) -> FakeShell:
        shell = FakeShell(default=1)
        shell.on(r"apt-get|systemctl (enable|start|daemon-reload)|ufw allow|smbcontrol|testparm|useradd|groupadd"
                 r"|install -d|usermod|smbpasswd|mkdir -p ~/.ssh", 0)
        shell.on(r"os-release", 0, self.probe)      # later rules win: the probe mentions apt-get too
        return shell

    async def connect(self, target: ssh.Target) -> ssh.Shell:
        self.targets.append(target)
        if self.fail:
            raise ssh.ShellError(self.fail)
        shell = self.make()
        self.shells.append(shell)
        return shell

    async def scan(self, address: str, port: int) -> str:
        return SERVER_KEY


@pytest.fixture
def lab(monkeypatch: pytest.MonkeyPatch) -> Lab:
    fake = Lab()
    monkeypatch.setitem(access.CONNECT, "fn", fake.connect)
    monkeypatch.setitem(access.SCAN, "fn", fake.scan)
    return fake


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    with make_client(tmp_path) as started:
        add_user(started, "admin", "admin")
        add_user(started, "viewer")
        started.headers.update(sign_in(started, "admin"))
        yield started


def add_trusted_host(client: TestClient, **extra: object) -> dict:
    created = client.post("/api/hosts", json={"name": "nas", "address": "192.168.1.20", "username": "pi", **extra})
    assert created.status_code == 201, created.text
    host = created.json()
    assert not host["trusted"]
    scan = client.post(f"/api/hosts/{host['id']}/scan").json()
    trusted = client.post(f"/api/hosts/{host['id']}/trust", json={"fingerprint": scan["fingerprint"]})
    assert trusted.status_code == 200, trusted.text
    return trusted.json()


def wait_for(client: TestClient, run_id: int) -> dict:
    app = client.app.state.app
    client.portal.call(runner(app).wait, run_id)  # type: ignore[union-attr]
    return client.get(f"/api/runs/{run_id}").json()


def test_hosts_crud_and_secrets(client: TestClient, lab: Lab) -> None:
    created = client.post("/api/hosts", json={"name": "pi", "address": "pi.local", "username": "pi",
                                              "auth": "password", "password": "hunter22"})
    assert created.status_code == 201, created.text
    host = created.json()
    assert host["has_password"] and "hunter22" not in created.text
    store = access.secret_store(client.app.state.app)
    assert store.get(f"host:{host['id']}:password") == "hunter22"
    assert client.post("/api/hosts", json={"name": "pi", "address": "x", "username": "pi"}).status_code == 422
    assert client.post("/api/hosts", json={"name": "x", "address": "x", "username": "pi",
                                           "auth": "password"}).status_code == 422
    changed = client.patch(f"/api/hosts/{host['id']}", json={"notes": "rack 2", "password": ""}).status_code
    assert changed == 422   # auth "password" with the password cleared
    assert client.patch(f"/api/hosts/{host['id']}", json={"auth": "app-key", "password": ""}).status_code == 200
    assert store.get(f"host:{host['id']}:password") is None
    assert client.delete(f"/api/hosts/{host['id']}").status_code == 204
    assert client.get("/api/hosts").json() == []


def test_trust_needs_the_fingerprint_and_a_new_address_forgets_it(client: TestClient, lab: Lab) -> None:
    host = client.post("/api/hosts", json={"name": "nas", "address": "10.0.0.5", "username": "root"}).json()
    assert client.post(f"/api/hosts/{host['id']}/trust", json={"fingerprint": "SHA256:wrong"}).status_code == 409
    assert client.post(f"/api/hosts/{host['id']}/check").json()["check"]["ok"] is False   # untrusted: refused
    scan = client.post(f"/api/hosts/{host['id']}/scan").json()
    assert scan["fingerprint"] == ssh.fingerprint(SERVER_KEY) and scan["matches_trusted"] is None
    assert client.post(f"/api/hosts/{host['id']}/trust", json={"fingerprint": scan["fingerprint"]}).json()["trusted"]
    moved = client.patch(f"/api/hosts/{host['id']}", json={"address": "10.0.0.6"}).json()
    assert not moved["trusted"]


def test_check_records_facts_and_errors(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    checked = client.post(f"/api/hosts/{host['id']}/check").json()
    assert checked["check"]["ok"] and checked["check"]["os_name"] == "Ubuntu 24.04 LTS"
    assert lab.targets[-1].private_key and lab.targets[-1].host_key == SERVER_KEY   # app key, pinned host key
    lab.fail = "Could not connect"
    failed = client.post(f"/api/hosts/{host['id']}/check").json()
    assert failed["check"] == {"ok": False, "error": "Could not connect"}


def test_install_app_key(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    public = client.get("/api/hosts/app-key").json()["public_key"]
    done = client.post(f"/api/hosts/{host['id']}/install-key", json={"password": "pw-123", "keep_for_sudo": True})
    assert done.status_code == 200, done.text
    assert lab.targets[-2].password == "pw-123"                       # signed in once with the password
    assert any(public in c for c in lab.shells[-2].commands)          # added the key
    assert lab.targets[-1].private_key and not lab.targets[-1].password   # then proved the key works
    assert lab.targets[-1].sudo_password == "pw-123"


def test_import_from_ssh_config(client: TestClient, lab: Lab) -> None:
    text = ("Host *\n  ServerAliveInterval 30\nHost nas media\n  HostName 192.168.1.20\n  User pi\n"
            "  IdentityFile ~/.ssh/id_nas\nHost backup\n  HostName backup.lan\n  Port 2222\n")
    added = client.post("/api/hosts/import", json={"text": text}).json()
    assert sorted(h["name"] for h in added) == ["backup", "media", "nas"]
    nas = next(h for h in added if h["name"] == "nas")
    assert nas["auth"] == "key-file" and nas["key_path"] == "~/.ssh/id_nas" and nas["username"] == "pi"
    backup = next(h for h in added if h["name"] == "backup")
    assert backup["port"] == 2222 and backup["username"] == "root" and backup["auth"] == "app-key"
    assert client.post("/api/hosts/import", json={"text": text}).json() == []      # no duplicates


def test_catalog(client: TestClient) -> None:
    tasks = client.get("/api/tasks").json()
    assert tasks[0]["group"] == "System" and len(tasks) == 20
    samba = client.get("/api/tasks/samba-share").json()
    users = samba["actions"][0]["params"]
    assert users["required"] == ["users"]


def test_dry_run_changes_nothing_and_hides_secrets(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    started = client.post("/api/runs", json={"host_id": host["id"], "task_id": "samba-share",
                                             "params": {"users": [{"name": "alice", "password": "pw-alice-9"}]}})
    assert started.status_code == 201, started.text
    run = wait_for(client, started.json()["id"])
    assert run["status"] == "succeeded", (run["error"], client.get(f"/api/runs/{run['id']}/log").json()[-6:])
    assert run["dry_run"] and "to change" in run["summary"]
    assert "pw-alice-9" not in str(run["params"])
    log = client.get(f"/api/runs/{run['id']}/log").json()
    text = "\n".join(line["text"] for line in log)
    assert "Dry run" in text and "would:" in text and "pw-alice-9" not in text
    shell = lab.shells[-1]
    assert not shell.files and not shell.ran("apt-get install") and not shell.ran("smbpasswd")


def test_real_runs_need_confirmation(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    body = {"host_id": host["id"], "task_id": "python", "dry_run": False}
    assert client.post("/api/runs", json=body).status_code == 409
    started = client.post("/api/runs", json={**body, "confirm": "yes"})
    assert started.status_code == 201
    run = wait_for(client, started.json()["id"])
    assert run["status"] == "succeeded", (run["error"], client.get(f"/api/runs/{run['id']}/log").json()[-6:])
    assert lab.shells[-1].ran("apt-get install -y --no-install-recommends python3")
    delete = {"host_id": host["id"], "task_id": "jellyfin", "action": "uninstall", "dry_run": False,
              "delete_data": True, "confirm": "yes"}
    assert client.post("/api/runs", json=delete).status_code == 409
    assert client.post("/api/runs", json={**delete, "confirm": "nas"}).status_code == 201
    audit = client.get("/api/audit").json()["items"]
    assert any(entry["entity"] == "run" for entry in audit)


def test_bad_params_and_unsupported_hosts(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    bad = client.post("/api/runs", json={"host_id": host["id"], "task_id": "samba-share",
                                         "params": {"path": "/", "users": [{"name": "a"}]}})
    assert bad.status_code == 422 and "system folder" in bad.json()["detail"]
    assert client.post("/api/runs", json={"host_id": host["id"], "task_id": "nope"}).status_code == 404
    lab.probe = "os_id=fedora\nos_name=Fedora 41\nhas_apt-get=0\n"
    run = wait_for(client, client.post("/api/runs", json={"host_id": host["id"], "task_id": "python"}).json()["id"])
    assert run["status"] == "failed" and "Ubuntu or Debian" in run["error"]


def test_only_admins_change_things(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    client.headers.update(sign_in(client, "viewer"))
    assert client.get("/api/hosts").status_code == 200
    assert client.post("/api/hosts", json={"name": "x", "address": "x", "username": "x"}).status_code == 403
    assert client.post("/api/runs", json={"host_id": host["id"], "task_id": "python"}).status_code == 403


def test_status_of_every_task(client: TestClient, lab: Lab) -> None:
    host = add_trusted_host(client)
    status = client.get(f"/api/tasks/status/{host['id']}").json()
    assert status["facts"]["codename"] == "noble"
    assert len(status["tasks"]) == 20 and all(t["error"] is None for t in status["tasks"])


def test_network_tools(client: TestClient) -> None:
    assert client.get("/api/network/where").json()["os"]
    assert client.post("/api/network/ports", json={"target": "8.8.8.8", "ports": "53"}).status_code == 422
    assert client.post("/api/network/ports", json={"target": "127.0.0.1", "ports": "1-70000"}).status_code == 422
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    try:
        found = client.post("/api/network/ports", json={"target": "127.0.0.1", "ports": f"{port}"}).json()
    finally:
        listener.close()
    assert [p["port"] for p in found["open"]] == [port]
    assert client.post("/api/network/ping", json={"target": "bad host;rm"}).status_code == 422


def test_cancel(client: TestClient, lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    host = add_trusted_host(client)

    async def slow(target: ssh.Target) -> ssh.Shell:
        await asyncio.sleep(30)
        raise AssertionError("not reached")

    monkeypatch.setitem(access.CONNECT, "fn", slow)
    run_id = client.post("/api/runs", json={"host_id": host["id"], "task_id": "python"}).json()["id"]
    assert client.post(f"/api/runs/{run_id}/cancel").json()["cancelled"]
    assert wait_for(client, run_id)["status"] == "cancelled"


def test_page_links_open_the_ui(tmp_path: Path) -> None:
    dist = tmp_path / "apps" / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    with make_client(tmp_path) as started:
        assert "id=root" in started.get("/hosts/3").text
        assert "id=root" in started.get("/sign-in?next=/").text
        assert started.get("/api/nope").status_code == 404
        assert started.get("/missing.js").status_code == 404
