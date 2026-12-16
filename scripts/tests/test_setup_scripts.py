"""install, update and compose (.sh, and .ps1 for Windows) call Docker in the right order and stop safely.

A fake ``docker`` records each call and answers ``db current`` and ``users list`` from environment variables, so
these tests need no Docker. They check the promises the scripts make: a backup before anything can migrate, no
second admin, no infra/.env overwritten, and the old version back up when an update's backup or migration fails.
Every test runs both flavours with the same expectations; the PowerShell ones need ``pwsh`` and skip without it.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
NAMES = ("install", "update", "compose")
PWSH = shutil.which("pwsh")

# The fake docker is a shell script, so these run on macOS and Linux (PowerShell 7 included), not on Windows.
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake docker is a POSIX shell script")
FLAVOURS = ["sh", pytest.param("ps1", marks=pytest.mark.skipif(PWSH is None, reason="needs pwsh"))]

FAKE_DOCKER = """#!/bin/sh
echo "$*" >> "$FAKE_LOG"
case " $* " in *"$FAKE_FAIL"*) [ -n "$FAKE_FAIL" ] && exit 1 ;; esac
case "$*" in
  *"db current"*) echo "database at ${FAKE_REVISION:-None}, latest is 0004" ;;
  *"users list"*) printf "%b" "${FAKE_USERS:-}" ;;
esac
exit 0
"""

ADMIN = "   1  ada                              admin\\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A folder with the scripts and an empty infra/compose.yaml, like the repository root."""
    for name in NAMES:
        for suffix in ("sh", "ps1"):
            shutil.copy2(ROOT / f"{name}.{suffix}", tmp_path / f"{name}.{suffix}")
    (tmp_path / "infra").mkdir()
    (tmp_path / "infra" / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    return tmp_path


@pytest.fixture(params=FLAVOURS)
def flavour(request: pytest.FixtureRequest) -> str:
    """``sh`` or ``ps1``: which version of the scripts a test runs."""
    return request.param


def run(repo: Path, flavour: str, name: str, *args: str, stdin: str = "",
        **fake: str) -> tuple[int, str, list[str]]:
    """Run install, update or compose with the fake docker first on PATH; return its exit code, output and calls."""
    bin_dir = repo / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(0o755)
    log = repo / "docker.log"
    log.write_text("", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("HOMELAB_KIT_", "COMPOSE_"))}
    env.update({"PATH": f"{bin_dir}{os.pathsep}{env['PATH']}", "FAKE_LOG": str(log), "FAKE_FAIL": ""}, **fake)
    script = repo / f"{name}.{flavour}"
    command = [str(script)] if flavour == "sh" else [str(PWSH), "-NoProfile", "-File", str(script)]
    done = subprocess.run([*command, *args], input=stdin, capture_output=True, text=True, env=env,
                          check=False, timeout=120)
    calls = [line.split(" -f ", 1)[-1].split(" ", 1)[-1] for line in log.read_text().splitlines()]
    return done.returncode, done.stdout + done.stderr, calls


def steps(calls: list[str]) -> list[str]:
    """The calls that change something, in order, with the CLI prefix dropped."""
    wanted = ("build", "run", "stop", "start", "up")
    cli = "api python -m homelab_kit.core.cli "
    return [call.replace(cli, "") for call in calls if call.split(" ", 1)[0] in wanted
            or call.startswith("--profile")]


def test_the_scripts_are_executable() -> None:
    """They run as ./install.sh and friends, as the READMEs say."""
    for name in NAMES:
        assert (ROOT / f"{name}.sh").stat().st_mode & stat.S_IXUSR, f"{name}.sh is not executable"
        assert b"\r" not in (ROOT / f"{name}.sh").read_bytes(), f"{name}.sh has Windows line endings"
    assert "*.sh text eol=lf" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_a_new_app_gets_its_own_name_everywhere_in_them() -> None:
    """scripts/new_app.py renames homelab_kit only as a word of its own: nothing may hide it (like PowerShell's `nMYAPP)."""
    spec = importlib.util.spec_from_file_location("new_app", ROOT / "scripts" / "new_app.py")
    assert spec and spec.loader
    new_app = sys.modules.setdefault("new_app", importlib.util.module_from_spec(spec))
    spec.loader.exec_module(new_app)  # registered first: its dataclass looks itself up in sys.modules
    forms = new_app.Forms.of("task-tracker")
    for name in NAMES:
        for suffix in ("sh", "ps1"):
            renamed = new_app.rename_text((ROOT / f"{name}.{suffix}").read_text(encoding="utf-8"), forms)
            left = re.findall(r".{0,20}homelab_kit.{0,20}", renamed, flags=re.IGNORECASE)
            assert not left, f"{name}.{suffix} keeps the template's name after renaming: {left}"


def test_the_powershell_scripts_are_plain_ascii() -> None:
    """Windows PowerShell 5.1 reads a file without a byte order mark as the local code page, not UTF-8."""
    for name in NAMES:
        text = (ROOT / f"{name}.ps1").read_bytes()
        assert text.isascii(), f"{name}.ps1 has non-ASCII characters"


def test_compose_runs_the_stack_file_with_the_arguments(repo: Path, flavour: str) -> None:
    """Any folder works: the stack file is found next to the script, and arguments pass through untouched."""
    code, _, calls = run(repo, flavour, "compose", "logs", "--tail", "5 lines", "api")
    assert code == 0
    log = (repo / "docker.log").read_text().strip()
    assert log == f"compose -f {repo / 'infra' / 'compose.yaml'} logs --tail 5 lines api"
    assert calls == ["logs --tail 5 lines api"]


def test_compose_adds_the_postgres_profile_from_infra_env(repo: Path, flavour: str) -> None:
    """On Postgres every command includes the database; a value set in the shell wins over infra/.env."""
    (repo / "infra" / ".env").write_text('HOMELAB_KIT_DATABASE_URL="postgresql+psycopg://homelab_kit:x@db:5432/homelab_kit"\r\n')
    assert run(repo, flavour, "compose", "ps")[2] == ["--profile postgres ps"]
    assert run(repo, flavour, "compose", "ps", HOMELAB_KIT_DATABASE_URL="")[2] == ["ps"]
    (repo / "infra" / ".env").unlink()
    assert run(repo, flavour, "compose", "ps")[2] == ["ps"]


def test_install_on_a_new_computer_makes_the_admin_and_starts(repo: Path, flavour: str) -> None:
    """No database yet: no backup, the admin it asks for, then start and wait."""
    code, out, calls = run(repo, flavour, "install", stdin="ada\n")
    assert code == 0, out
    assert steps(calls) == [
        "build",
        "run --rm -T db current",
        "run --rm -T users list",
        "run --rm users create-admin ada",
        "up -d --wait",
    ]
    assert "http://127.0.0.1:8150" in out
    assert not (repo / "infra" / ".env").exists()


def test_install_again_backs_up_before_anything_can_migrate(repo: Path, flavour: str) -> None:
    """With a database, the backup comes before `users list` (which migrates), and no second admin is made."""
    code, out, calls = run(repo, flavour, "install", FAKE_REVISION="0004", FAKE_USERS=ADMIN)
    assert code == 0, out
    assert steps(calls) == [
        "build",
        "run --rm -T db current",
        "run --rm -T backup now --label pre-install",
        "run --rm -T users list",
        "up -d --wait",
    ]
    assert "An admin already exists." in out


def test_install_makes_an_admin_when_the_only_one_is_deactivated(repo: Path, flavour: str) -> None:
    """A deactivated admin can't sign in, so it doesn't count."""
    users = "   1  ada                              admin  (deactivated)\\n"
    code, out, calls = run(repo, flavour, "install", stdin="bea\n", FAKE_REVISION="0004", FAKE_USERS=users)
    assert code == 0, out
    assert "run --rm users create-admin bea" in steps(calls)


def test_install_stops_without_a_username(repo: Path, flavour: str) -> None:
    """Nothing starts when no name is typed (the API would refuse to start without an admin anyway)."""
    code, out, calls = run(repo, flavour, "install", stdin="\n")
    assert code == 1
    assert "No username given" in out
    assert not any("create-admin" in c or c.startswith("up") for c in steps(calls))


def test_install_stops_when_the_admin_is_refused(repo: Path, flavour: str) -> None:
    """A refused name or password stops the install before starting, with what to do next."""
    code, out, calls = run(repo, flavour, "install", stdin="ada\n", FAKE_FAIL="create-admin")
    assert code == 1
    assert "No admin was made" in out
    assert not any(c.startswith("up") for c in steps(calls))


def test_install_postgres_writes_a_private_random_password(repo: Path, flavour: str) -> None:
    """--postgres on a new computer: a 64-hex password in infra/.env (mode 600), used by the URL and the profile."""
    env_file = repo / "infra" / ".env"
    env_file.write_text("HOMELAB_KIT_API_PORT=8100")  # no newline at the end: the new lines must not join it
    code, out, calls = run(repo, flavour, "install", "--postgres", stdin="ada\n")
    assert code == 0, out
    lines = env_file.read_text().splitlines()
    assert lines[0] == "HOMELAB_KIT_API_PORT=8100"
    password = lines[1].removeprefix("HOMELAB_KIT_DB_PASSWORD=")
    assert len(password) == 64 and all(c in "0123456789abcdef" for c in password)
    assert lines[2] == f"HOMELAB_KIT_DATABASE_URL=postgresql+psycopg://homelab_kit:{password}@db:5432/homelab_kit"
    assert env_file.stat().st_mode & 0o077 == 0, "only the owner may read infra/.env"
    after = steps(calls)[2:]  # build and db current ran before the file was written
    assert after and all(c.startswith("--profile postgres") for c in after)
    assert "http://127.0.0.1:8100" in out


def test_install_postgres_never_leaves_sqlite_data_behind(repo: Path, flavour: str) -> None:
    """With a SQLite database already there, --postgres refuses and writes nothing."""
    code, out, calls = run(repo, flavour, "install", "--postgres", FAKE_REVISION="0004", FAKE_USERS=ADMIN)
    assert code == 1
    assert "leave its data behind" in out
    assert not (repo / "infra" / ".env").exists()
    assert steps(calls) == ["build", "run --rm -T db current"]


def test_install_postgres_needs_the_password_with_the_url(repo: Path, flavour: str) -> None:
    """A Postgres URL without HOMELAB_KIT_DB_PASSWORD stops before building."""
    (repo / "infra" / ".env").write_text("HOMELAB_KIT_DATABASE_URL=postgresql+psycopg://homelab_kit:x@db:5432/homelab_kit\n")
    code, out, calls = run(repo, flavour, "install")
    assert code == 1
    assert "HOMELAB_KIT_DB_PASSWORD isn't set" in out
    assert steps(calls) == []


def test_install_rejects_an_unknown_option(repo: Path, flavour: str) -> None:
    """Only --postgres is an option; anything else stops before Docker is touched."""
    code, out, calls = run(repo, flavour, "install", "--demo")
    assert code == 1
    assert "Unknown option: --demo" in out
    assert calls == []


def test_update_backs_up_and_migrates_with_the_app_stopped(repo: Path, flavour: str) -> None:
    """Build while the old version runs, then stop, back up, migrate and start the new one."""
    code, out, calls = run(repo, flavour, "update", FAKE_REVISION="0004")
    assert code == 0, out
    assert steps(calls) == [
        "build",
        "run --rm -T db current",
        "stop api worker",
        "run --rm -T backup now --label pre-update",
        "run --rm -T db upgrade",
        "up -d --wait",
    ]


@pytest.mark.parametrize("failing", ["backup now", "db upgrade"])
def test_update_starts_the_old_version_when_backup_or_migration_fails(repo: Path, flavour: str,
                                                                     failing: str) -> None:
    """A failed backup or migration brings the old containers back and never starts the new version."""
    code, out, calls = run(repo, flavour, "update", FAKE_REVISION="0004", FAKE_FAIL=failing)
    assert code == 1
    assert "the old version is starting again" in out
    done = steps(calls)
    assert done[-1] == "start api worker"
    assert not any(c.startswith("up") for c in done)
    if failing == "backup now":
        assert not any("db upgrade" in c for c in done)


def test_update_needs_an_install_first(repo: Path, flavour: str) -> None:
    """With no database there is nothing to update; nothing is stopped."""
    code, out, calls = run(repo, flavour, "update")
    assert code == 1
    assert "isn't installed here yet" in out and f"install.{flavour} first" in out
    assert steps(calls) == ["build", "run --rm -T db current"]
