"""Layered TOML loading and environment overrides."""

from pathlib import Path

from utilities_kit.config import deep_merge, env_overrides, load_layers


def write(path: Path, text: str) -> None:
    """Write a TOML file, creating its folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_deep_merge_merges_tables_and_replaces_lists() -> None:
    """Nested tables merge by key; lists replace."""
    merged = deep_merge({"a": {"x": 1, "y": 2}, "l": [1]}, {"a": {"y": 3}, "l": [2]})
    assert merged == {"a": {"x": 1, "y": 3}, "l": [2]}


def test_load_layers_order_and_profile(tmp_path: Path) -> None:
    """Local beats profile beats base, and local picks the profile."""
    write(tmp_path / "base/app.toml", 'port = 1\nname = "base"\n[t]\na = 1\nb = 1\n')
    write(tmp_path / "prod/app.toml", "port = 2\n[t]\nb = 2\n")
    write(tmp_path / "local/app.toml", 'env = "prod"\nname = "local"\n')
    merged = load_layers(tmp_path, "app")
    assert merged == {"port": 2, "name": "local", "t": {"a": 1, "b": 2}, "env": "prod"}


def test_load_layers_skips_local_and_defaults_env(tmp_path: Path) -> None:
    """Without the local file the default profile applies."""
    write(tmp_path / "base/app.toml", "port = 1\n")
    write(tmp_path / "dev/app.toml", "port = 3\n")
    write(tmp_path / "local/app.toml", "port = 9\n")
    assert load_layers(tmp_path, "app", use_local=False) == {"port": 3, "env": "dev"}
    assert load_layers(tmp_path, "app", env="base", use_local=False) == {"port": 1, "env": "base"}


def test_env_overrides_nest_parse_and_exclude() -> None:
    """Double underscores nest, JSON values parse, excluded names are skipped."""
    environ = {"APP_PORT": "8097", "APP_SERVER__WORKERS": "4", "APP_ROOT": "/x", "OTHER": "1"}
    found = env_overrides("APP_", environ, exclude=frozenset({"ROOT"}))
    assert found == {"port": 8097, "server": {"workers": 4}}
