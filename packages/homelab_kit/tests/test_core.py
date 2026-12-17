"""Config layering, paths, startup and jobs."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import text as sql

from homelab_kit.core.config import AppConfig, load_config
from homelab_kit.core.lifecycle import App


def test_layers_env_and_arguments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Base < profile < local < HOMELAB_KIT_* < arguments."""
    configs = tmp_path / "configs"
    for folder, text in (("base", "api_port = 1\nlog_level = 'INFO'\n"), ("prod", "api_port = 2\n"),
                         ("local", "env = 'prod'\napp_name = 'Mine'\n")):
        (configs / folder).mkdir(parents=True)
        (configs / folder / "homelab_kit.toml").write_text(text, encoding="utf-8")
    monkeypatch.delenv("HOMELAB_KIT_ENV", raising=False)
    monkeypatch.setenv("HOMELAB_KIT_LOG_LEVEL", "DEBUG")
    cfg = load_config(tmp_path, timezone="UTC")
    assert (cfg.env, cfg.api_port, cfg.app_name) == ("prod", 2, "Mine")
    assert (cfg.log_level, cfg.timezone) == ("DEBUG", "UTC")


def test_unknown_setting_fails(tmp_path: Path) -> None:
    """A typo in a setting is an error, not a silent default."""
    with pytest.raises(ValidationError):
        load_config(tmp_path, use_local=False, api_prot=1)


def test_docker_variables_are_not_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Compose sets HOMELAB_KIT_SECRET_KEY and the image HOMELAB_KIT_IN_DOCKER; neither is a setting."""
    monkeypatch.setenv("HOMELAB_KIT_SECRET_KEY", "")
    monkeypatch.setenv("HOMELAB_KIT_IN_DOCKER", "1")
    assert load_config(tmp_path, use_local=False).api_port == 8150


async def test_startup_creates_var_and_collects_features(app: App) -> None:
    """Startup makes the database (a SQLite file by default), migrates, and registers every feature's jobs."""
    assert app.cfg.paths.db.is_file() or app.engine.dialect.name != "sqlite"
    assert "notes.count" in app.jobs.kinds()


async def test_each_session_is_its_own_and_gives_back_its_connection(app: App) -> None:
    """Every ``session`` is separate, sees what others committed, and returns its connection when done."""
    with app.session() as first, app.session() as second:
        assert first is not second
        first.execute(sql("INSERT INTO notes (title, created_at) VALUES ('shared', 'now')"))
        first.commit()
        assert second.execute(sql("SELECT title FROM notes")).scalar_one() == "shared"
    assert app.engine.pool.checkedout() == 0


async def test_unknown_job_kind_raises(app: App) -> None:
    """Running a kind nobody handles is an error."""
    with pytest.raises(KeyError):
        await app.jobs.run("nope")


def test_database_url_defaults_to_sqlite_and_hides_its_password(cfg: AppConfig,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """No (or a blank) ``database_url`` means SQLite in var/data; a set one is used, with its password masked."""
    monkeypatch.delenv("HOMELAB_KIT_DATABASE_URL", raising=False)  # set by --postgres runs
    default = load_config(cfg.root, use_local=False)
    assert default.database_url is None and default.db_url == f"sqlite:///{default.paths.db}"
    assert load_config(cfg.root, use_local=False, database_url="  ").database_url is None
    pg = load_config(cfg.root, use_local=False, database_url="postgresql+psycopg://me:secret@db:5432/homelab_kit")
    assert pg.db_url == "postgresql+psycopg://me:secret@db:5432/homelab_kit"
    assert pg.public()["database_url"] == "postgresql+psycopg://me:***@db:5432/homelab_kit"
    assert "secret" not in repr(pg)


def test_test_server_variable_is_not_a_setting(cfg: AppConfig, monkeypatch: pytest.MonkeyPatch) -> None:
    """``HOMELAB_KIT_TEST_DATABASE_URL`` steers the test plugin and never reaches the config (unknown keys fail)."""
    monkeypatch.setenv("HOMELAB_KIT_TEST_DATABASE_URL", "postgresql+psycopg://postgres:test@127.0.0.1:55432/postgres")
    assert load_config(cfg.root, use_local=False).env == "dev"
