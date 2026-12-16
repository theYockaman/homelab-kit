"""First-run setup: the one-time code, the rate limit, step schemas and checks, and the claim that happens once."""

from __future__ import annotations

import io
import os
import sys
import threading
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from homelab_kit.core import cli
from homelab_kit.core import db as database
from homelab_kit.core.config import AppConfig
from homelab_kit.core.lifecycle import App
from homelab_kit.core.ratelimit import RateLimit
from homelab_kit.features.instance.service import Basics, InstanceSettings, check_timezone
from homelab_kit.features.notifications.service import settings_for
from homelab_kit.features.setup import code
from homelab_kit.features.setup.service import AdminIn, Problem, SetupDone, SetupService, prepare
from homelab_kit.features.setup.steps import SetupStep, StepError, StepField, checked, discover
from homelab_kit.features.users.service import UsersService

PASSWORD = "correct horse battery"
BASICS = Basics(app_name="Our App", timezone="Europe/London", signup_mode="invite")
ADMIN = AdminIn(username="Ada", password=PASSWORD)


def tmdb_step(**changes: Any) -> SetupStep:
    """A feature's step with a required secret and a validator, like Movie Guru's TMDB key."""

    def validate(values: dict[str, Any]) -> dict[str, Any]:
        """Reject the key named "rejected"."""
        if values["api_key"] == "rejected":
            raise StepError("TMDB didn't accept that key", "api_key")
        return values

    fields = (StepField(name="api_key", label="TMDB API key", kind="password", required=True),
              StepField(name="region", label="Region", kind="select", default="US",
                        options=[{"value": "US", "label": "US"}, {"value": "GB", "label": "UK"}]))
    return SetupStep(id="tmdb", title="TMDB", fields=fields, validate=validate, **changes)


# The code


def test_a_code_is_made_once_kept_across_restarts_and_owner_only(cfg: AppConfig) -> None:
    """``ensure`` writes one code and keeps it; it reads back however it's typed; ``clear`` ends it."""
    first = code.ensure(cfg)
    assert len(first) == code.LENGTH and set(first) <= set(code.ALPHABET)
    assert code.ensure(cfg) == first
    assert code.code_file(cfg).read_text(encoding="utf-8").strip() == code.pretty(first)
    if os.name == "posix":
        assert code.code_file(cfg).stat().st_mode & 0o777 == 0o600
    typed = " " + code.pretty(first).lower() + " "
    assert code.matches(cfg, typed)
    assert not code.matches(cfg, "")
    assert not code.matches(cfg, first[:-1] + ("A" if first[-1] != "A" else "B"))
    code.clear(cfg)
    assert code.read(cfg) is None and not code.matches(cfg, first)


def test_a_damaged_code_file_is_replaced(cfg: AppConfig) -> None:
    """A file that doesn't hold a valid code counts as no code."""
    path = code.code_file(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("not-a-code-0O1I", encoding="utf-8")
    assert code.read(cfg) is None
    assert len(code.ensure(cfg)) == code.LENGTH


def test_clear_waits_out_a_reader_holding_the_file(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows a request reading the code blocks its delete for a moment: clear retries instead of failing the
    request that just finished setup."""
    code.ensure(cfg)
    real_unlink = type(code.code_file(cfg)).unlink
    tries: list[int] = []

    def busy_twice(path: os.PathLike, missing_ok: bool = False) -> None:
        """Fail like a file another process has open, twice, then delete."""
        tries.append(1)
        if len(tries) <= 2:
            raise PermissionError(32, "The process cannot access the file")
        real_unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(type(code.code_file(cfg)), "unlink", busy_twice)
    code.clear(cfg)
    assert len(tries) == 3 and code.read(cfg) is None


def test_announce_prints_the_code_and_where_to_use_it(cfg: AppConfig) -> None:
    """The console banner names the address and the file."""
    out = io.StringIO()
    code.announce(cfg, "ABCDEFGHJKLM", out)
    text_out = out.getvalue()
    assert "ABCD-EFGH-JKLM" in text_out
    assert f"http://127.0.0.1:{cfg.api_port}/setup" in text_out
    assert str(code.code_file(cfg)) in text_out
    behind_docker = io.StringIO()
    code.announce(cfg.model_copy(update={"host_port": 8230}), "ABCDEFGHJKLM", behind_docker)
    assert "http://127.0.0.1:8230/setup" in behind_docker.getvalue()  # the host's port, not the container's


async def test_prepare_prints_the_code_to_the_console_but_never_the_log_file(
        app: App, capsys: pytest.CaptureFixture[str]) -> None:
    """At startup with no admin the code goes to stderr and the file; the JSON log only says where it is."""
    with app.session() as session:
        made = prepare(session, app.cfg)
    assert made and code.pretty(made) in capsys.readouterr().err
    log_file = app.cfg.paths.logs / "homelab_kit.jsonl"
    logged = log_file.read_text(encoding="utf-8") if log_file.exists() else ""
    assert made not in logged and code.pretty(made) not in logged
    with app.session() as session:
        UsersService(session).create("ada", PASSWORD, "admin")
        assert prepare(session, app.cfg) is None
    assert code.read(app.cfg) is None


# The rate limit


def test_rate_limit_slides_its_window() -> None:
    """``limit`` hits per key in the window, then a wait that shrinks as old hits age out; keys are separate."""
    now = [100.0]
    limit = RateLimit(limit=2, window=60, clock=lambda: now[0])
    assert limit.take("a") == 0 and limit.take("a") == 0
    assert limit.take("a") == 60 and limit.blocked("a") == 60
    assert limit.blocked("b") == 0
    now[0] += 30
    assert limit.blocked("a") == 30
    now[0] += 30
    assert limit.blocked("a") == 0
    limit.hit("a")
    limit.reset()
    assert limit.blocked("a") == 0
    with pytest.raises(ValueError):
        RateLimit(limit=0, window=1)


# Steps


def test_a_step_schema_hides_secrets_and_its_checks_run_in_order() -> None:
    """Built-in checks first (required, kind, options), then the step's validator; defaults fill gaps."""
    step = tmdb_step()
    schema = step.schema()
    assert [f["name"] for f in schema["fields"]] == ["api_key", "region"]
    assert schema["fields"][0]["secret"] is True and schema["fields"][1]["secret"] is False
    assert step.check({"api_key": "abc"}) == {"api_key": "abc", "region": "US"}
    with pytest.raises(StepError, match="required") as missing:
        step.check({"api_key": "  "})
    assert missing.value.field == "api_key"
    with pytest.raises(StepError, match="pick one"):
        step.check({"api_key": "abc", "region": "FR"})
    with pytest.raises(StepError, match="didn't accept"):
        step.check({"api_key": "rejected"})
    assert "unknown" not in step.check({"api_key": "abc", "unknown": "dropped"})


@pytest.mark.parametrize(("kind", "value", "expected"), [
    ("url", " https://example.com ", "https://example.com"),
    ("url", "ftp://example.com", StepError),
    ("email", "a@b.co", "a@b.co"),
    ("email", "nope", StepError),
    ("number", "3", 3),
    ("number", "2.5", 2.5),
    ("number", "three", StepError),
    ("checkbox", True, True),
    ("checkbox", "yes", StepError),
    ("text", 5, StepError),
    ("text", "x" * 2001, StepError),
    ("password", " spaced ", " spaced "),
])
def test_field_kinds(kind: str, value: Any, expected: Any) -> None:
    """Each kind cleans or refuses its value."""
    step = SetupStep(id="demo", title="Demo", fields=(StepField(name="v", label="V", kind=kind),))
    if expected is StepError:
        with pytest.raises(StepError):
            step.check({"v": value})
    else:
        assert step.check({"v": value}) == {"v": expected}


def test_step_ids_are_checked_and_sorted() -> None:
    """Ids are unique, well formed and not the wizard's own; ``order`` then id decides the order."""
    assert [s.id for s in checked([SetupStep(id="b", title="B"), SetupStep(id="a", title="A", order=200),
                                   SetupStep(id="c", title="C", order=1)])] == ["c", "b", "a"]
    for bad in ("Admin", "admin", "has space", ""):
        with pytest.raises(ValueError, match="setup step id"):
            checked([SetupStep(id=bad, title="X")])
    with pytest.raises(ValueError, match="share the id"):
        checked([SetupStep(id="x", title="X"), SetupStep(id="x", title="Y")])


def test_the_template_ships_the_notifications_step() -> None:
    """``features/notifications/setup_steps.py`` is found, and its validator trims the address."""
    steps = {step.id: step for step in discover()}
    assert "notifications" in steps
    step = steps["notifications"]
    assert step.check({"public_url": "https://app.example.com/"}) == {"public_url": "https://app.example.com"}
    with pytest.raises(StepError, match="just the address"):
        step.check({"public_url": "https://app.example.com/some/page"})


# Instance settings


def test_basics_fall_back_to_the_config_and_are_checked(session: Session, cfg: AppConfig) -> None:
    """Until chosen, the name and time zone come from the config and sign-up is invite-only."""
    settings = InstanceSettings(session, cfg)
    assert settings.basics() == Basics(app_name=cfg.app_name, timezone=cfg.timezone, signup_mode="invite")
    settings.set_basics(Basics(app_name="  Our   App ", timezone="Europe/London", signup_mode="open"))
    session.commit()
    assert settings.basics() == Basics(app_name="Our App", timezone="Europe/London", signup_mode="open")
    with pytest.raises(ValueError, match="time zone"):
        settings.set_basics(BASICS.model_copy(update={"timezone": "Mars/Olympus"}))
    with pytest.raises(ValueError, match="1 to 64"):
        settings.set_basics(BASICS.model_copy(update={"app_name": " "}))
    settings.set("x.y", 1)
    settings.set("x.z", "two")
    assert settings.values("x") == {"y": 1, "z": "two"}
    settings.set("x.y", None)
    settings.set("x.missing", None)
    assert settings.values("x") == {"z": "two"}


def test_time_zones_without_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """A slim container with no time zone data still takes a well-formed name, and refuses junk."""
    monkeypatch.setattr("homelab_kit.features.instance.service.available_timezones", lambda: set())
    assert check_timezone("America/Chicago") == "America/Chicago"
    assert check_timezone("UTC") == "UTC"
    with pytest.raises(ValueError):
        check_timezone("not a zone")


def test_notification_links_use_the_wizard_address_unless_configured(session: Session, cfg: AppConfig) -> None:
    """The stored public URL fills in for a config without one; the config's own value wins."""
    assert settings_for(session, cfg).public_url is None
    InstanceSettings(session, cfg).set("notifications.public_url", "https://app.example.com")
    session.commit()
    assert settings_for(session, cfg).public_url == "https://app.example.com"
    configured = cfg.model_copy(update={"notifications": cfg.notifications.model_copy(
        update={"public_url": "https://configured.example.com"})})
    assert settings_for(session, configured).public_url == "https://configured.example.com"


# Claiming


def test_claim_makes_the_admin_stores_everything_and_locks(session: Session, cfg: AppConfig) -> None:
    """One claim: an admin, the basics, the step's values; the code is gone and a second claim is refused."""
    code.ensure(cfg)
    service = SetupService(session, cfg)
    assert service.needed() and not service.finished()
    user = service.claim(ADMIN, BASICS, [tmdb_step()], {"tmdb": {"api_key": "k-123", "region": "GB"}})
    assert (user.username, user.role) == ("ada", "admin")
    assert service.finished() and not service.needed()
    assert code.read(cfg) is None
    settings = InstanceSettings(session, cfg)
    assert settings.basics() == BASICS
    assert settings.values("tmdb") == {"api_key": "k-123", "region": "GB"}
    with pytest.raises(SetupDone):
        service.claim(AdminIn(username="eve", password=PASSWORD), BASICS, [], {})
    assert UsersService(session).count() == 1


def test_setup_stays_locked_even_if_the_admins_change(session: Session, cfg: AppConfig) -> None:
    """The lock is the setup_state row, not "is there an admin": deactivating every admin doesn't reopen it."""
    SetupService(session, cfg).claim(ADMIN, BASICS, [], {})
    session.execute(text("UPDATE users SET active = false"))
    session.commit()
    assert not SetupService(session, cfg).needed()


@pytest.mark.parametrize(("admin", "basics", "sent", "where"), [
    (AdminIn(username="x", password=PASSWORD), BASICS, {}, ("admin", "username")),
    (AdminIn(username="ada", password="short"), BASICS, {}, ("admin", "password")),
    (ADMIN, BASICS.model_copy(update={"timezone": "Nowhere/Land"}), {}, ("basics", None)),
    (ADMIN, BASICS, {"tmdb": {"api_key": "rejected"}}, ("tmdb", "api_key")),
    (ADMIN, BASICS, {"nope": {}}, ("nope", None)),
])
def test_a_wrong_value_keeps_nothing(session: Session, cfg: AppConfig, admin: AdminIn, basics: Basics,
                                     sent: dict, where: tuple[str, str | None]) -> None:
    """Any problem is reported with its step and field, and nothing is stored: setup stays open."""
    with pytest.raises(Problem) as problem:
        SetupService(session, cfg).claim(admin, basics, [tmdb_step()], sent)
    assert (problem.value.step, problem.value.field) == where
    assert SetupService(session, cfg).needed()
    assert UsersService(session).count() == 0
    assert InstanceSettings(session, cfg).values("tmdb") == {}


def test_required_and_skipped_steps(session: Session, cfg: AppConfig) -> None:
    """An optional step may be skipped (null); a required one may not."""
    required = tmdb_step(optional=False)
    with pytest.raises(Problem, match="TMDB is required"):
        SetupService(session, cfg).claim(ADMIN, BASICS, [required], {"tmdb": None})
    SetupService(session, cfg).claim(ADMIN, BASICS, [tmdb_step()], {"tmdb": None})
    assert InstanceSettings(session, cfg).values("tmdb") == {}


def test_a_step_with_its_own_apply(session: Session, cfg: AppConfig) -> None:
    """``apply`` replaces the default storage, inside the same transaction."""
    seen: list[dict] = []
    step = SetupStep(id="custom", title="Custom", fields=(StepField(name="n", label="N", kind="number"),),
                     apply=lambda _session, _cfg, values: seen.append(values))
    SetupService(session, cfg).claim(ADMIN, BASICS, [step], {"custom": {"n": "4"}})
    assert seen == [{"n": 4}]


def test_a_failing_apply_rolls_everything_back(session: Session, cfg: AppConfig) -> None:
    """If a step's apply fails, there is no admin, no lock and no stored basics."""

    def explode(_session: Session, _cfg: AppConfig, _values: dict) -> None:
        """Fail the way a broken apply would."""
        raise RuntimeError("disk full")

    step = SetupStep(id="boom", title="Boom", apply=explode)
    with pytest.raises(RuntimeError):
        SetupService(session, cfg).claim(ADMIN, BASICS, [step], {"boom": {}})
    assert SetupService(session, cfg).needed()
    assert InstanceSettings(session, cfg).get("app_name") is None


async def test_two_claims_at_once_make_one_admin(app: App) -> None:
    """Racing claims on separate sessions and threads: exactly one wins, the others get SetupDone."""
    barrier = threading.Barrier(4)
    results: list[str] = []

    def claim(name: str) -> None:
        """Wait for the others, then try to finish setup as name."""
        with app.session() as session:
            barrier.wait()
            try:
                SetupService(session, app.cfg).claim(AdminIn(username=name, password=PASSWORD), BASICS, [], {})
                results.append(f"won {name}")
            except SetupDone:
                results.append("done")

    threads = [threading.Thread(target=claim, args=(f"user{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results)[:3] == ["done"] * 3 and sum(r.startswith("won") for r in results) == 1
    with app.session() as session:
        assert UsersService(session).count() == 1


async def test_the_row_lock_holds_across_processes(app: App) -> None:
    """Without the in-process lock (another process), the setup_state primary key still refuses a second claim."""
    with app.session() as first, app.session() as second:
        SetupService(first, app.cfg).claim(ADMIN, BASICS, [], {})
        with pytest.raises(SetupDone):
            SetupService(second, app.cfg).claim(AdminIn(username="eve", password=PASSWORD), BASICS, [], {})


async def test_an_admin_made_another_way_closes_setup(app: App) -> None:
    """An active admin closes the wizard even without the lock row (tests, older tools)."""
    with app.session() as session:
        UsersService(session).create("ada", PASSWORD, "admin")
        assert not SetupService(session, app.cfg).needed()
        SetupService(session, app.cfg).finish("cli", "ada")
        SetupService(session, app.cfg).finish("cli", "ada")  # twice is fine
        assert SetupService(session, app.cfg).finished()


def test_upgrading_an_install_with_an_admin_locks_setup(cfg: AppConfig) -> None:
    """Migration 0005 writes the lock row for a database that already has an active admin."""
    engine = database.make_engine(cfg.db_url)
    try:
        database.upgrade(engine, "0004")
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO users (username, password_hash, role, active, created_at) "
                                    "VALUES ('old', 'x', 'admin', true, '2026-01-01T00:00:00Z')"))
        database.upgrade(engine)
        with engine.connect() as connection:
            row = connection.execute(text("SELECT id, via, admin FROM setup_state")).one()
        assert tuple(row) == (1, "upgrade", "old")
    finally:
        engine.dispose()


def test_a_fresh_database_has_no_lock(cfg: AppConfig) -> None:
    """Migration 0005 on an empty database leaves setup open."""
    engine = database.make_engine(cfg.db_url)
    try:
        database.upgrade(engine)
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM setup_state")).scalar() == 0
    finally:
        engine.dispose()


# The command line


def test_cli_setup_status_and_code(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit setup code`` prints the same code the server uses; after create-admin it says setup is done."""
    monkeypatch.setenv("HOMELAB_KIT_ROOT", str(cfg.paths.root))
    monkeypatch.setenv("HOMELAB_KIT_USE_LOCAL_CONFIG", "false")
    assert cli.main(["setup", "status"]) == 0
    assert "setup is needed" in capsys.readouterr().out
    assert cli.main(["setup", "code"]) == 0
    printed = capsys.readouterr().out.strip()
    assert code.read(cfg) == code.normalize(printed)
    monkeypatch.setattr(sys, "stdin", io.StringIO(PASSWORD + "\n"))
    assert cli.main(["users", "create-admin", "ada", "--password-stdin"]) == 0
    assert code.read(cfg) is None
    capsys.readouterr()
    assert cli.main(["setup", "code"]) == 1
    assert "setup is done" in capsys.readouterr().out
    assert cli.main(["setup", "status"]) == 0


def test_cli_setup_reset_keeps_the_data_and_opens_the_wizard(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    """``homelab_kit setup reset --keep-data`` disables the admin (never deletes it), prints a new code, and offers the
    old admin to take over. Without ``--keep-data`` it refuses."""
    monkeypatch.setenv("HOMELAB_KIT_ROOT", str(cfg.paths.root))
    monkeypatch.setenv("HOMELAB_KIT_USE_LOCAL_CONFIG", "false")
    monkeypatch.setattr(sys, "stdin", io.StringIO(PASSWORD + "\n"))
    assert cli.main(["users", "create-admin", "ada", "--password-stdin"]) == 0
    capsys.readouterr()
    with pytest.raises(SystemExit):
        cli.main(["setup", "reset"])
    assert cli.main(["setup", "status"]) == 0 and "setup is done" in capsys.readouterr().out
    assert cli.main(["setup", "reset", "--keep-data"]) == 0
    printed = capsys.readouterr().out
    assert "disabled 1 account(s) (ada)" in printed and "all content kept" in printed
    assert code.normalize(printed.split("this code: ")[1].splitlines()[0]) == code.read(cfg)
    engine = database.make_engine(cfg.db_url)
    try:
        with App(cfg=cfg, engine=engine).session() as session:
            service = SetupService(session, cfg)
            assert service.needed()
            assert [(o.username, o.role) for o in service.takeover_options()] == [("ada", "admin")]
            assert UsersService(session, cfg.auth).count() == 1
    finally:
        engine.dispose()
