"""The setup wizard's API: the code, the rate limits, the steps, the race and the lock after setup."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from homelab_kit.core.config import load_config
from homelab_kit.features.setup import code
from homelab_kit.features.setup import routes as setup_routes
from homelab_kit.features.setup.steps import SetupStep, StepError, StepField
from homelab_kit.features.users import routes as users_routes
from homelab_kit_api.main import create_app

PASSWORD = "correct horse battery"
BROWSER = {"X-Requested-With": "homelab_kit"}
BASICS = {"app_name": "Our App", "timezone": "Europe/London", "signup_mode": "invite"}


def make_client(tmp_path: Path) -> TestClient:
    """A test client for a new install rooted in ``tmp_path``."""
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir(exist_ok=True)
    return TestClient(create_app(load_config(tmp_path, use_local=False)))


def tmdb_step() -> SetupStep:
    """An app's integration step: a required secret checked by a validator."""

    def validate(values: dict[str, Any]) -> dict[str, Any]:
        """Accept only the one good key."""
        if values["api_key"] != "good-key":
            raise StepError("TMDB didn't accept that key", "api_key")
        return values

    return SetupStep(id="tmdb", title="TMDB", description="Film data.", validate=validate,
                     fields=(StepField(name="api_key", label="TMDB API key", kind="password", required=True),))


@pytest.fixture(autouse=True)
def fresh_limits() -> Iterator[None]:
    """Every test starts with empty rate limits (they live in the process)."""
    for limit in (setup_routes.REQUESTS, setup_routes.WRONG_CODES, setup_routes.WRONG_ANYWHERE,
                  users_routes.SIGNUPS):
        limit.reset()
    yield


@pytest.fixture
def fresh(tmp_path: Path) -> Iterator[TestClient]:
    """A new install: no users, setup needed, with the TMDB step added the way an app would."""
    with make_client(tmp_path) as started:
        started.app.dependency_overrides[setup_routes.setup_steps] = lambda: [tmdb_step()]
        yield started


def the_code(client: TestClient) -> str:
    """The code the server printed (read from its file, as an operator would)."""
    found = code.read(client.app.state.app.cfg)
    assert found
    return code.pretty(found)


def body(client: TestClient, **changes: Any) -> dict[str, Any]:
    """A complete, valid finish request."""
    data = {"code": the_code(client), "admin": {"username": "ada", "password": PASSWORD}, "basics": BASICS,
            "steps": {"tmdb": {"api_key": "good-key"}}}
    return data | changes


def test_info_lists_the_steps_while_setup_is_needed(fresh: TestClient) -> None:
    """GET is open: the defaults, the password minimum and each step's schema, with no secret or code."""
    info = fresh.get("/api/setup").json()
    assert info["needed"] is True and info["min_password"] == 8
    assert info["defaults"] == {"app_name": "Homelab Kit", "timezone": "America/Chicago", "signup_mode": "invite"}
    assert info["signup_modes"] == ["open", "invite", "off"]
    assert [step["id"] for step in info["steps"]] == ["tmdb"]
    assert info["steps"][0]["fields"][0] | {} == {
        "name": "api_key", "label": "TMDB API key", "kind": "password", "required": True, "help": "",
        "placeholder": "", "options": [], "secret": True}
    assert code.normalize(the_code(fresh)) not in fresh.get("/api/setup").text


def test_the_template_offers_its_notifications_step(tmp_path: Path) -> None:
    """Without overrides the template's own step (notification links) is listed."""
    with make_client(tmp_path) as started:
        assert [step["id"] for step in started.get("/api/setup").json()["steps"]] == ["notifications"]


def test_the_code_is_checked_and_never_echoed(fresh: TestClient) -> None:
    """Wrong code: 403 with directions, never the code; right code (any case or spacing): 200, no old accounts."""
    wrong = fresh.post("/api/setup/code", headers=BROWSER, json={"code": "AAAA-AAAA-AAAA"})
    assert wrong.status_code == 403 and "server's log" in wrong.json()["detail"]
    assert code.normalize(the_code(fresh)) not in wrong.text
    right = fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh).lower().replace("-", " ")})
    assert right.status_code == 200 and right.json() == {"takeover": []}


def test_writes_need_the_browser_header(fresh: TestClient) -> None:
    """Like every cookie write, setup writes need X-Requested-With (a page on another site can't send it)."""
    assert fresh.post("/api/setup/code", json={"code": the_code(fresh)}).status_code == 403
    assert fresh.post("/api/setup", json=body(fresh)).status_code == 403
    assert fresh.get("/api/setup").json()["needed"] is True


def test_wrong_codes_are_rate_limited(fresh: TestClient) -> None:
    """Ten wrong codes from one address block it (even the right code) with 429 and Retry-After."""
    for _ in range(10):
        assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": "nope"}).status_code == 403
    blocked = fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh)})
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    assert fresh.post("/api/setup", headers=BROWSER, json=body(fresh)).status_code == 429


def test_every_write_is_rate_limited(fresh: TestClient) -> None:
    """Sixty writes of any kind per address per window, right code or not."""
    for _ in range(60):
        assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh)}).status_code == 200
    assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh)}).status_code == 429


def test_wrong_codes_from_everywhere_are_limited_too(fresh: TestClient) -> None:
    """Fifty wrong codes across all addresses block everyone, so many addresses can't share the guessing."""
    for _ in range(50):
        setup_routes.WRONG_ANYWHERE.hit(setup_routes.EVERYWHERE)
    assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh)}).status_code == 429


@pytest.mark.parametrize(("step", "values", "ok", "field"), [
    ("admin", {"username": "ada", "password": PASSWORD}, True, None),
    ("admin", {"username": "a", "password": PASSWORD}, False, "username"),
    ("admin", {"username": "ada", "password": "short"}, False, "password"),
    ("basics", BASICS, True, None),
    ("basics", BASICS | {"timezone": "Mars/Base"}, False, None),
    ("basics", BASICS | {"signup_mode": "maybe"}, False, None),
    ("tmdb", {"api_key": "good-key"}, True, None),
    ("tmdb", {"api_key": "bad-key"}, False, "api_key"),
    ("tmdb", {}, False, "api_key"),
])
def test_each_step_is_checked_as_the_wizard_leaves_it(fresh: TestClient, step: str, values: dict, ok: bool,
                                                      field: str | None) -> None:
    """``/api/setup/steps/<id>`` answers ok, or the message and field, without storing anything."""
    result = fresh.post(f"/api/setup/steps/{step}", headers=BROWSER, json={"code": the_code(fresh), "values": values})
    assert result.status_code == 200
    assert (result.json()["ok"], result.json()["field"]) == (ok, field)
    assert fresh.get("/api/setup").json()["needed"] is True


def test_checking_a_step_needs_the_code_and_a_real_step(fresh: TestClient) -> None:
    """A wrong code is 403 here too; an unknown step 404."""
    assert fresh.post("/api/setup/steps/admin", headers=BROWSER, json={"code": "x", "values": {}}).status_code == 403
    missing = fresh.post("/api/setup/steps/nope", headers=BROWSER, json={"code": the_code(fresh), "values": {}})
    assert missing.status_code == 404


def test_finishing_signs_the_admin_in_and_locks_setup(fresh: TestClient) -> None:
    """201 with the admin and a session cookie; then every setup write is 409 and GET says only needed: false."""
    secret = the_code(fresh)
    done = fresh.post("/api/setup", headers=BROWSER, json=body(fresh))
    assert done.status_code == 201, done.text
    assert done.json() == {"user": done.json()["user"], "token": None}
    assert (done.json()["user"]["username"], done.json()["user"]["role"]) == ("ada", "admin")
    assert "homelab_kit_session=ses_" in done.headers["set-cookie"]
    assert "good-key" not in done.text and code.normalize(secret) not in done.text
    assert fresh.get("/api/auth/me").json()["username"] == "ada"
    assert fresh.get("/api/auth/status").json() | {} == {"users": True, "setup": False, "app_name": "Our App",
                                                          "signup": "invite", "min_password": 8}

    assert fresh.get("/api/setup").json() == {"needed": False}
    assert code.read(fresh.app.state.app.cfg) is None
    again = {"code": secret, "admin": {"username": "eve", "password": PASSWORD}, "basics": BASICS, "steps": {}}
    assert fresh.post("/api/setup", headers=BROWSER, json=again).status_code == 409
    assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": secret}).status_code == 409
    assert fresh.post("/api/setup/steps/admin", headers=BROWSER,
                      json={"code": secret, "values": again["admin"]}).status_code == 409
    fresh.cookies.clear()
    assert fresh.post("/api/auth/login", headers=BROWSER,
                      json={"username": "eve", "password": PASSWORD}).status_code == 401


def test_a_wrong_value_on_finish_keeps_nothing(fresh: TestClient) -> None:
    """422 with the problem; setup stays open and the code still works."""
    bad = fresh.post("/api/setup", headers=BROWSER, json=body(fresh, steps={"tmdb": {"api_key": "bad-key"}}))
    assert bad.status_code == 422 and "TMDB" in bad.json()["detail"]
    short = fresh.post("/api/setup", headers=BROWSER,
                       json=body(fresh, admin={"username": "ada", "password": "short"}))
    assert short.status_code == 422 and "8 to 256" in short.json()["detail"]
    assert fresh.get("/api/setup").json()["needed"] is True
    assert fresh.post("/api/setup", headers=BROWSER, json=body(fresh)).status_code == 201


def test_a_wrong_code_on_finish_makes_nothing(fresh: TestClient) -> None:
    """Without the code there is no admin, however good the rest is."""
    assert fresh.post("/api/setup", headers=BROWSER, json=body(fresh, code="WRONG")).status_code == 403
    assert fresh.get("/api/auth/status").json()["users"] is False


async def test_racing_claims_make_exactly_one_admin(tmp_path: Path) -> None:
    """Twelve finish requests at once, each with the right code and its own username: one 201, the rest 409."""
    with make_client(tmp_path) as started:
        secret = the_code(started)
        transport = httpx.ASGITransport(app=started.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", headers=BROWSER) as client:

            async def claim(i: int) -> int:
                """Try to finish setup as racer i and return the status code."""
                data = {"code": secret, "admin": {"username": f"racer{i}", "password": PASSWORD},
                        "basics": BASICS, "steps": {}}
                return (await client.post("/api/setup", json=data)).status_code

            statuses = await asyncio.gather(*(claim(i) for i in range(12)))
        assert sorted(statuses) == [201] + [409] * 11
        running = started.app.state.app
        with running.session() as session:
            from homelab_kit.features.users.service import UsersService

            assert UsersService(session).count() == 1


def test_setup_opens_the_web_ui(tmp_path: Path) -> None:
    """``/setup`` (what the install scripts print) is the web UI's own page, not a redirect."""
    dist = tmp_path / "apps" / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    with make_client(tmp_path) as started:
        response = started.get("/setup", follow_redirects=False)
        assert response.status_code == 200 and "id=root" in response.text


def test_signup_follows_the_mode_chosen_in_setup(tmp_path: Path) -> None:
    """Invite-only (the default) and off refuse self sign-up; open makes a staff user and signs them in."""
    with make_client(tmp_path) as started:
        started.app.dependency_overrides[setup_routes.setup_steps] = lambda: []  # noqa: PIE807 - FastAPI calls overrides with keyword arguments
        new = {"username": "sam", "password": PASSWORD}
        assert started.post("/api/auth/signup", headers=BROWSER, json=new).status_code == 403
        data = {"code": the_code(started), "admin": {"username": "ada", "password": PASSWORD},
                "basics": BASICS | {"signup_mode": "open"}, "steps": {}}
        assert started.post("/api/setup", headers=BROWSER, json=data).status_code == 201
        started.cookies.clear()
        assert started.post("/api/auth/signup", json=new).status_code == 403  # the browser header
        made = started.post("/api/auth/signup", headers=BROWSER, json=new)
        assert made.status_code == 201 and made.json()["user"]["role"] == "staff"
        assert started.get("/api/auth/me").json()["username"] == "sam"
        assert started.post("/api/auth/signup", headers=BROWSER, json=new).status_code == 422  # taken
        for _ in range(8):
            started.post("/api/auth/signup", headers=BROWSER, json={"username": "x", "password": "y"})
        assert started.post("/api/auth/signup", headers=BROWSER, json=new).status_code == 429


def reset_setup(client: TestClient) -> None:
    """``homelab_kit setup reset --keep-data``, as the operator runs it on the server."""
    from homelab_kit.core.actor import Actor
    from homelab_kit.features.setup.service import SetupService

    app = client.app.state.app
    with app.session() as session:
        SetupService(session, app.cfg).reset(Actor.system("cli"))


def test_a_reset_install_is_set_up_again_and_the_new_admin_takes_over_the_old_one(fresh: TestClient) -> None:
    """After a reset the data stays, old sign-ins stop working, the old accounts are listed only behind the code,
    and taking one over keeps its id (so everything it owned is the new admin's)."""
    assert fresh.post("/api/setup", headers=BROWSER, json=body(fresh)).status_code == 201
    old_id = fresh.get("/api/auth/me").json()["id"]
    token = fresh.post("/api/auth/tokens", headers=BROWSER, json={"name": "script"}).json()["token"]
    assert fresh.post("/api/users", headers=BROWSER,
                      json={"username": "bob", "password": PASSWORD, "role": "staff"}).status_code == 201
    assert fresh.post("/api/notes", headers=BROWSER, json={"title": "Kept", "body": "data"}).status_code == 201

    reset_setup(fresh)
    assert fresh.get("/api/auth/me").status_code == 401  # the old session ended
    assert fresh.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    info = fresh.get("/api/setup").json()
    assert info["needed"] is True and "takeover" not in info and "ada" not in str(info)
    assert fresh.post("/api/setup/code", headers=BROWSER, json={"code": "WRONG-CODE-0000"}).status_code == 403
    listed = fresh.post("/api/setup/code", headers=BROWSER, json={"code": the_code(fresh)}).json()["takeover"]
    assert [(o["username"], o["role"]) for o in listed] == [("ada", "admin"), ("bob", "staff")]

    taken = body(fresh, admin={"username": "bob", "password": PASSWORD, "takeover": old_id})
    clash = fresh.post("/api/setup/steps/admin", headers=BROWSER, json={"code": taken["code"], "values": taken["admin"]})
    assert clash.json()["ok"] is False and "take that account over" in clash.json()["message"]
    fresh_name = body(fresh, admin={"username": "bob", "password": PASSWORD})
    assert fresh.post("/api/setup", headers=BROWSER, json=fresh_name).status_code == 422
    done = fresh.post("/api/setup", headers=BROWSER,
                      json=body(fresh, admin={"username": "grace", "password": PASSWORD, "takeover": old_id}))
    assert done.status_code == 201, done.text
    assert done.json()["user"] | {} == {"id": old_id, "username": "grace", "role": "admin", "active": True} | {
        key: value for key, value in done.json()["user"].items() if key not in {"id", "username", "role", "active"}}
    assert [note["title"] for note in fresh.get("/api/notes").json()["items"]] == ["Kept"]
    users = {user["username"]: user["active"] for user in fresh.get("/api/users").json()}
    assert users == {"grace": True, "bob": False}
    assert fresh.get("/api/setup").json() == {"needed": False}


def test_only_accounts_the_reset_disabled_can_be_taken_over(fresh: TestClient) -> None:
    """A made-up id, or a new install with no reset, is refused with the field it's about."""
    check = fresh.post("/api/setup/steps/admin", headers=BROWSER,
                       json={"code": the_code(fresh), "values": {"username": "ada", "password": PASSWORD,
                                                                 "takeover": 99}})
    assert check.json() == {"ok": False, "message": "That old account can't be taken over", "field": "takeover"}


def tailnet_client(tmp_path: Path, **settings: Any) -> TestClient:
    """The app as the user reaches it over Tailscale: plain http at the machine's tailnet name."""
    for folder in ("content", "packages"):
        (tmp_path / folder).mkdir(exist_ok=True)
    return TestClient(create_app(load_config(tmp_path, use_local=False, **settings)), base_url="http://nathan-pc:8140")


def test_setup_and_sign_in_work_over_plain_http_at_a_tailnet_name(tmp_path: Path) -> None:
    """Host nathan-pc:8140 with the page's own Origin: the wizard finishes, the cookie isn't Secure-only (plain http
    would drop it), and the session works. A page on another site is refused, even with the browser header."""
    page = {**BROWSER, "Origin": "http://nathan-pc:8140"}
    with tailnet_client(tmp_path) as client:
        assert client.post("/api/setup/code", headers=page, json={"code": the_code(client)}).status_code == 200
        done = client.post("/api/setup", headers=page, json={"code": the_code(client), "basics": BASICS, "steps": {},
                                                             "admin": {"username": "ada", "password": PASSWORD}})
        assert done.status_code == 201, done.text
        cookie = done.headers["set-cookie"].lower()
        assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
        assert client.get("/api/auth/me").json()["username"] == "ada"
        note = client.post("/api/notes", headers=page, json={"title": "Over the tailnet", "body": ""})
        assert note.status_code == 201, note.text

        evil = {**BROWSER, "Origin": "http://evil.example"}
        refused = client.post("/api/notes", headers=evil, json={"title": "Forged", "body": ""})
        assert refused.status_code == 403 and "evil.example" in refused.json()["detail"]
        client.cookies.clear()
        login = client.post("/api/auth/login", headers=page, json={"username": "ada", "password": PASSWORD})
        assert login.status_code == 200


def test_allowed_hosts_limits_the_names_the_app_answers_to(tmp_path: Path) -> None:
    """With allowed_hosts set, a listed tailnet name and localhost work and any other Host gets 400."""
    with tailnet_client(tmp_path, allowed_hosts=["nathan-pc", "*.ts.net"]) as client:
        assert client.get("/livez").status_code == 200
        assert client.get("/livez", headers={"Host": "nathan-pc.tail1234.ts.net:8140"}).status_code == 200
        assert client.get("/livez", headers={"Host": "127.0.0.1:8140"}).status_code == 200
        assert client.get("/livez", headers={"Host": "rebound.example:8140"}).status_code == 400
