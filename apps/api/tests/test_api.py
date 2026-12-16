"""The API end to end on a temporary root."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from homelab_kit.core.config import load_config
from homelab_kit.core.lifecycle import shutdown, startup
from homelab_kit.features.users.service import UsersService
from homelab_kit.testing import Outbox
from homelab_kit_api.main import create_app

PASSWORD = "correct horse battery"
BROWSER = {"X-Requested-With": "homelab_kit"}


def make_client(tmp_path: Path, **overrides: object) -> TestClient:
    """A test client for an app rooted in ``tmp_path``."""
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir(exist_ok=True)
    cfg = load_config(tmp_path, use_local=False, **overrides)
    return TestClient(create_app(cfg))


def add_user(client: TestClient, username: str, role: str = "staff") -> None:
    """Create a user directly in the running app's database."""
    running = client.app.state.app
    with running.session() as session:
        UsersService(session, running.cfg.auth).create(username, PASSWORD, role)


def sign_in(client: TestClient, username: str, password: str = PASSWORD) -> dict[str, str]:
    """Sign in the way the mobile apps do and return the bearer header."""
    response = client.post("/api/auth/login", headers=BROWSER,
                           json={"username": username, "password": password, "bearer": True})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    """A started client signed in as an admin (a bearer session token on every request)."""
    with make_client(tmp_path) as started:
        add_user(started, "admin", "admin")
        started.headers.update(sign_in(started, "admin"))
        yield started


@pytest.fixture
def anonymous(tmp_path: Path) -> Iterator[TestClient]:
    """A started client that isn't signed in, on an app with an admin and a staff user."""
    with make_client(tmp_path) as started:
        add_user(started, "admin", "admin")
        add_user(started, "staff")
        yield started


def test_livez_and_health(client: TestClient) -> None:
    """Both answer; health sees the database and the notes feature."""
    assert client.get("/livez").json() == {"ok": True}
    health = client.get("/health").json()
    assert health["ok"] and health["database"] == "ok"
    assert "notes.count" in health["jobs"]


def test_notes_crud(client: TestClient) -> None:
    """Add, list, get and delete through HTTP."""
    created = client.post("/api/notes", json={"title": "Hi", "body": "There"})
    assert created.status_code == 201
    note_id = created.json()["id"]
    assert [n["title"] for n in client.get("/api/notes").json()["items"]] == ["Hi"]
    assert client.get(f"/api/notes/{note_id}").json()["body"] == "There"
    assert client.delete(f"/api/notes/{note_id}").status_code == 204
    assert client.get(f"/api/notes/{note_id}").status_code == 404
    assert client.post("/api/notes", json={"title": " "}).status_code == 422


def test_sign_in_is_required(anonymous: TestClient) -> None:
    """Without a sign-in, health and feature routes answer 401; livez and the sign-in status don't need one."""
    assert anonymous.get("/livez").status_code == 200
    assert anonymous.get("/api/auth/status").json() == {"users": True, "setup": False, "app_name": "Homelab Kit",
                                                         "signup": "invite", "min_password": 12}
    for path in ("/health", "/api/notes", "/api/auth/me", "/api/users"):
        assert anonymous.get(path).status_code == 401, path
    for header in ("Bearer nope", "Bearer ses_nope", "Bearer tok_nope", "Basic YWRtaW46eA=="):
        assert anonymous.get("/api/notes", headers={"Authorization": header}).status_code == 401
    anonymous.cookies.set("homelab_kit_session", "ses_nope")
    assert anonymous.get("/api/notes").status_code == 401


def test_status_says_when_nobody_can_sign_in(tmp_path: Path) -> None:
    """A new app has no users and needs setup: the web UI opens the setup wizard."""
    with make_client(tmp_path) as started:
        assert started.get("/api/auth/status").json() == {"users": False, "setup": True, "app_name": "Homelab Kit",
                                                          "signup": "invite", "min_password": 12}


def test_cookie_sign_in_and_the_csrf_header(anonymous: TestClient) -> None:
    """The web UI's flow: an HttpOnly SameSite cookie; changes made with it need X-Requested-With."""
    login = {"username": "staff", "password": PASSWORD}
    assert anonymous.post("/api/auth/login", json=login).status_code == 403
    response = anonymous.post("/api/auth/login", json=login, headers=BROWSER)
    assert response.status_code == 200 and response.json() == {"user": response.json()["user"], "token": None}
    cookie = response.headers["set-cookie"]
    assert "homelab_kit_session=ses_" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Secure" not in cookie  # plain http here; https requests get Secure

    assert anonymous.get("/api/auth/me").json()["username"] == "staff"
    assert anonymous.get("/api/notes").status_code == 200
    assert anonymous.post("/api/notes", json={"title": "Hi"}).status_code == 403
    assert anonymous.post("/api/notes", json={"title": "Hi"}, headers=BROWSER).status_code == 201

    assert anonymous.post("/api/auth/logout", headers=BROWSER).status_code == 204
    assert anonymous.get("/api/auth/me").status_code == 401


def test_wrong_passwords_look_alike_and_lock_out(anonymous: TestClient) -> None:
    """Unknown user, wrong password and a locked name all get the same 401; the lockout holds the right password."""
    def attempt(username: str, password: str) -> httpx.Response:
        """One sign-in attempt."""
        return anonymous.post("/api/auth/login", headers=BROWSER, json={"username": username, "password": password})

    first = attempt("nobody", PASSWORD)
    assert first.status_code == 401 and first.json() == {"detail": "Wrong username or password"}
    for _ in range(5):
        assert attempt("staff", "wrong password").json() == first.json()
    locked = attempt("staff", PASSWORD)
    assert locked.status_code == 401 and locked.json() == first.json()
    assert attempt("admin", PASSWORD).status_code == 200


def test_bearer_sessions_and_personal_tokens(anonymous: TestClient) -> None:
    """Mobile sign-in returns a ses_ token and no cookie; a tok_ token works until revoked; neither needs the
    browser header."""
    response = anonymous.post("/api/auth/login", headers=BROWSER,
                              json={"username": "staff", "password": PASSWORD, "bearer": True})
    session = {"Authorization": f"Bearer {response.json()['token']}"}
    assert response.json()["token"].startswith("ses_") and "set-cookie" not in response.headers
    assert anonymous.post("/api/notes", json={"title": "From the app"}, headers=session).status_code == 201

    created = anonymous.post("/api/auth/tokens", json={"name": "laptop"}, headers=session).json()
    token = {"Authorization": f"Bearer {created['token']}"}
    assert anonymous.get("/api/notes", headers=token).status_code == 200
    listed = anonymous.get("/api/auth/tokens", headers=session).json()
    assert [t["name"] for t in listed] == ["laptop"] and "token" not in listed[0]

    assert anonymous.post("/api/auth/logout", headers=token).status_code == 204  # a token isn't a session
    assert anonymous.get("/api/notes", headers=token).status_code == 200
    assert anonymous.delete(f"/api/auth/tokens/{created['info']['id']}", headers=session).status_code == 200
    assert anonymous.get("/api/notes", headers=token).status_code == 401
    assert anonymous.post("/api/auth/logout", headers=session).status_code == 204
    assert anonymous.get("/api/notes", headers=session).status_code == 401


def test_changing_your_password_signs_out_your_other_sessions(anonymous: TestClient) -> None:
    """The session that changed it stays signed in; the others end; the current password must be right."""
    here, elsewhere = sign_in(anonymous, "staff"), sign_in(anonymous, "staff")
    wrong = anonymous.post("/api/auth/password", headers=here, json={"current": "nope", "new": "a new password!"})
    assert wrong.status_code == 422
    short = anonymous.post("/api/auth/password", headers=here, json={"current": PASSWORD, "new": "short"})
    assert short.status_code == 422
    changed = anonymous.post("/api/auth/password", headers=here, json={"current": PASSWORD, "new": "a new password!"})
    assert changed.status_code == 204
    assert anonymous.get("/api/auth/me", headers=here).status_code == 200
    assert anonymous.get("/api/auth/me", headers=elsewhere).status_code == 401
    assert sign_in(anonymous, "staff", "a new password!")


def test_only_admins_manage_users(anonymous: TestClient) -> None:
    """Staff get 403 on /api/users; an admin adds, promotes, deactivates and resets; the last admin stays."""
    staff, admin = sign_in(anonymous, "staff"), sign_in(anonymous, "admin")
    assert anonymous.get("/api/users", headers=staff).status_code == 403
    assert anonymous.post("/api/users", headers=staff, json={"username": "x", "password": PASSWORD}).status_code == 403

    assert [u["username"] for u in anonymous.get("/api/users", headers=admin).json()] == ["admin", "staff"]
    added = anonymous.post("/api/users", headers=admin, json={"username": "Dana", "password": PASSWORD})
    assert added.status_code == 201 and added.json()["role"] == "staff"
    dana = added.json()["id"]
    assert anonymous.post("/api/users", headers=admin, json={"username": "dana", "password": PASSWORD}).status_code == 422
    dana_session = sign_in(anonymous, "dana")
    assert anonymous.patch(f"/api/users/{dana}", headers=admin, json={"active": False}).json()["active"] is False
    assert anonymous.get("/api/auth/me", headers=dana_session).status_code == 401
    assert anonymous.patch("/api/users/999", headers=admin, json={"active": False}).status_code == 404

    admin_id = anonymous.get("/api/auth/me", headers=admin).json()["id"]
    assert anonymous.patch(f"/api/users/{admin_id}", headers=admin, json={"role": "staff"}).status_code == 422
    reset = anonymous.post(f"/api/users/{dana}/password", headers=admin, json={"password": "reset by admin!"})
    assert reset.status_code == 204


def test_exposed_api_starts_without_an_admin_and_waits_for_setup(tmp_path: Path) -> None:
    """On a non-loopback host (Docker) the API starts with no admin: the setup code guards the wizard instead.
    Once an admin exists, a restart deletes the code."""
    with make_client(tmp_path, api_host="0.0.0.0") as started:
        assert started.get("/livez").status_code == 200
        assert started.get("/api/setup").json()["needed"] is True
    assert (tmp_path / "var/data/setup-code.txt").is_file()

    async def add_admin() -> None:
        """Make the first admin the way `homelab_kit users create-admin` does."""
        running = await startup(load_config(tmp_path, use_local=False))
        with running.session() as session:
            UsersService(session).create("admin", PASSWORD, "admin")
        await shutdown(running)

    asyncio.run(add_admin())
    with make_client(tmp_path, api_host="0.0.0.0") as started:
        assert started.get("/api/setup").json() == {"needed": False}
    assert not (tmp_path / "var/data/setup-code.txt").exists()


async def test_concurrent_requests_each_get_their_own_answer(tmp_path: Path) -> None:
    """Many requests at once on the thread pool never see each other's rows or ids (issue #3)."""
    with make_client(tmp_path) as started:
        add_user(started, "admin", "admin")
        transport = httpx.ASGITransport(app=started.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test",
                                     headers=sign_in(started, "admin")) as http:
            seeded = [(await http.post("/api/notes", json={"title": f"seed {i}"})).json() for i in range(20)]

            async def add(i: int) -> tuple[str, httpx.Response]:
                """Add a note and keep the title it was sent with."""
                title = f"note {i}"
                return title, await http.post("/api/notes", json={"title": title, "body": title})

            async def get(note: dict) -> tuple[dict, httpx.Response]:
                """Read one seeded note back."""
                return note, await http.get(f"/api/notes/{note['id']}")

            for _ in range(3):
                adds = [add(i) for i in range(60)]
                gets = [get(note) for note in seeded * 3]
                lists = [http.get("/api/notes", params={"limit": 200}) for _ in range(30)]
                results = await asyncio.gather(*adds, *gets, *lists)
                for title, response in results[:60]:
                    assert response.status_code == 201, response.text
                    assert response.json()["title"] == title
                for note, response in results[60:60 + len(gets)]:
                    assert response.status_code == 200, response.text
                    assert response.json() == note
                for response in results[60 + len(gets):]:
                    assert response.status_code == 200, response.text


def test_a_note_notifies_everyone_else_on_their_channels(tmp_path: Path, outbox: Outbox) -> None:
    """Issue #14: admin adds a note; staff sees it in the app and, after the worker's job, by email and push."""
    channels = {"public_url": "https://homelab-kit.example.com",
                "email": {"host": "smtp.example.com", "from_address": "app@example.com"},
                "push": {"server": "https://ntfy.example.com"}}
    with make_client(tmp_path, notifications=channels) as started:
        add_user(started, "admin", "admin")
        add_user(started, "staff")
        admin, staff = sign_in(started, "admin"), sign_in(started, "staff")
        assert started.get("/api/notifications/preferences", headers=staff).json()["available"] == {
            "email": True, "push": True}
        prefs = {"email": True, "email_address": "staff@example.com", "push": True, "ntfy_topic": "staff-topic"}
        assert started.put("/api/notifications/preferences", headers=staff, json=prefs).status_code == 200
        bad = started.put("/api/notifications/preferences", headers=staff, json={"push": True})
        assert bad.status_code == 422

        note = started.post("/api/notes", headers=admin, json={"title": "Groceries"}).json()
        assert started.get("/api/notifications/unread", headers=admin).json() == {"count": 0}
        assert started.get("/api/notifications/unread", headers=staff).json() == {"count": 1}
        [notice] = started.get("/api/notifications", headers=staff).json()
        assert (notice["title"], notice["body"], notice["link"]) == (
            "admin added a note", "Groceries", f"#/notes/{note['id']}")

        assert asyncio.run(started.app.state.app.jobs.run("notifications.deliver"))["sent"] == 2
        assert sorted((o.channel, o.to) for o in outbox.sent) == [
            ("email", "staff@example.com"), ("push", "staff-topic")]
        assert {o.url for o in outbox.sent} == {f"https://homelab-kit.example.com/#/notes/{note['id']}"}

        assert started.post(f"/api/notifications/{notice['id']}/read", headers=admin).status_code == 404
        assert started.post(f"/api/notifications/{notice['id']}/read", headers=staff).status_code == 204
        assert started.get("/api/notifications/unread", headers=staff).json() == {"count": 0}
        assert started.get("/api/notifications").status_code == 401


def test_notes_page_through_sort_and_search(client: TestClient) -> None:
    """``/api/notes`` pages, sorts by allowed columns only, and searches titles and bodies literally."""
    for i in range(7):
        client.post("/api/notes", json={"title": f"Item {i}", "body": "100% sure" if i == 3 else ""})
    page = client.get("/api/notes", params={"limit": 3}).json()
    assert (page["total"], page["limit"], page["offset"], page["sort"]) == (7, 3, 0, "-created_at")
    assert [n["title"] for n in page["items"]] == ["Item 6", "Item 5", "Item 4"]
    last = client.get("/api/notes", params={"limit": 3, "offset": 6, "sort": "title"}).json()
    assert [n["title"] for n in last["items"]] == ["Item 6"]
    assert client.get("/api/notes", params={"q": "100%"}).json()["total"] == 1
    assert client.get("/api/notes", params={"q": "%"}).json()["total"] == 1   # a literal %, not "anything"
    assert client.get("/api/notes", params={"sort": "body"}).status_code == 422
    assert client.get("/api/notes", params={"limit": 0}).status_code == 422
    assert client.get("/api/notes", params={"limit": 201}).status_code == 422


def test_editing_a_note_and_its_history(anonymous: TestClient) -> None:
    """PATCH edits a note; any signed-in user sees its history, which names who did it and how; the whole log is
    for admins only."""
    staff = sign_in(anonymous, "staff")
    note = anonymous.post("/api/notes", headers=staff, json={"title": "Milk", "body": "2 litres"}).json()
    assert anonymous.patch(f"/api/notes/{note['id']}", headers=staff, json={"title": " "}).status_code == 422
    assert anonymous.patch("/api/notes/999", headers=staff, json={"title": "x"}).status_code == 404
    edited = anonymous.patch(f"/api/notes/{note['id']}", headers=staff, json={"title": "Oat milk"})
    assert edited.status_code == 200 and edited.json() == {**note, "title": "Oat milk"}

    admin = sign_in(anonymous, "admin")
    token = anonymous.post("/api/auth/tokens", headers=admin, json={"name": "cli"}).json()["token"]
    assert anonymous.delete(f"/api/notes/{note['id']}", headers={"Authorization": f"Bearer {token}"}).status_code == 204

    history = anonymous.get(f"/api/notes/{note['id']}/history", headers=staff).json()
    assert history["total"] == 3 and history["sort"] == "-at"
    assert [(e["action"], e["actor_name"], e["via"]) for e in history["items"]] == [
        ("deleted", "admin", f"token {token[:12]}"), ("changed", "staff", "app"), ("added", "staff", "app")]
    assert history["items"][1]["changes"] == {"title": {"old": "Milk", "new": "Oat milk"}}

    assert anonymous.get("/api/audit", headers=staff).status_code == 403
    log = anonymous.get("/api/audit", headers=admin, params={"entity": "token"}).json()
    assert [(e["action"], e["label"]) for e in log["items"]] == [("added", "cli (admin)")]
    assert token not in anonymous.get("/api/audit", headers=admin, params={"limit": 200}).text
    assert anonymous.get("/api/audit", headers=admin, params={"sort": "changes"}).status_code == 422


def test_a_cookie_session_is_recorded_as_web(anonymous: TestClient) -> None:
    """The web UI's changes say "web"; admin account changes are recorded with old and new values."""
    assert anonymous.post("/api/auth/login", headers=BROWSER,
                          json={"username": "admin", "password": PASSWORD}).status_code == 200
    staff = next(u for u in anonymous.get("/api/users").json() if u["username"] == "staff")
    assert anonymous.patch(f"/api/users/{staff['id']}", headers=BROWSER, json={"role": "admin"}).status_code == 200
    [entry] = anonymous.get("/api/audit", params={"entity": "user", "entity_id": staff["id"],
                                                  "q": "changed"}).json()["items"]
    assert (entry["actor_name"], entry["via"], entry["label"]) == ("admin", "web", "staff")
    assert entry["changes"] == {"role": {"old": "staff", "new": "admin"}}
