"""Setup, launch and CI scripts: dry runs have no side effects, settings survive, deleted apps drop out."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).parents[1]
REPO = SCRIPTS.parent


def load(relative: str) -> ModuleType:
    """Import a script by path, the way it runs."""
    spec = importlib.util.spec_from_file_location(relative.replace("/", "_")[:-3], SCRIPTS / relative)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


common = load("_common.py")
bootstrap = load("dev/bootstrap.py")
check = load("ci/check.py")


def node_tree(root: Path, *folders: str) -> None:
    """Create empty npm packages at ``folders``."""
    for folder in folders:
        (root / folder).mkdir(parents=True)
        (root / folder / "package.json").write_text("{}", encoding="utf-8")


def test_node_packages_ui_kit_first_and_only_present_ones(tmp_path: Path) -> None:
    """ui-kit comes first; an app without package.json, or deleted, is not listed."""
    node_tree(tmp_path, "apps/web", "apps/desktop", "packages/ui-kit")
    (tmp_path / "apps/api").mkdir()
    assert [p.relative_to(tmp_path).as_posix() for p in common.node_packages(tmp_path)] == [
        "packages/ui-kit", "apps/desktop", "apps/web"]
    assert common.node_packages(tmp_path / "missing") == []


def test_bootstrap_steps(tmp_path: Path) -> None:
    """uv sync always; with --web, ui-kit is installed and built before the apps."""
    assert bootstrap.steps(tmp_path, web=False) == [(["uv", "sync", "--locked", "--all-packages"], tmp_path)]
    node_tree(tmp_path, "apps/web", "packages/ui-kit")
    commands = [(c, p.relative_to(tmp_path).as_posix()) for c, p in bootstrap.steps(tmp_path, web=True)[1:]]
    assert commands == [(["npm", "ci"], "packages/ui-kit"), (["npm", "run", "build"], "packages/ui-kit"),
                        (["npm", "ci"], "apps/web")]
    # --e2e implies --web and installs the browser last, once the packages are in place
    e2e = [(c, p.relative_to(tmp_path).as_posix()) for c, p in bootstrap.steps(tmp_path, web=False, e2e=True)[1:]]
    assert e2e == [*commands, (["npm", "run", "e2e:install"], "apps/web")]


def test_local_config_is_created_once_and_never_overwritten(tmp_path: Path) -> None:
    """The example is copied when the local file is absent; an existing file is kept byte for byte."""
    example = tmp_path / bootstrap.EXAMPLE
    example.parent.mkdir(parents=True)
    example.write_text("example\n", encoding="utf-8")
    target = tmp_path / bootstrap.LOCAL
    bootstrap.create_local_config(tmp_path, dry_run=True)
    assert not target.exists()
    bootstrap.create_local_config(tmp_path, dry_run=False)
    assert target.read_text() == "example\n"
    target.write_text("mine\n", encoding="utf-8")
    bootstrap.create_local_config(tmp_path, dry_run=False)
    assert target.read_text() == "mine\n"


def test_check_plan(tmp_path: Path) -> None:
    """The full plan covers Python and each Node package; --scripts-only and --no-node narrow it."""
    node_tree(tmp_path, "apps/web", "apps/desktop")
    labels = [label for label, _, _ in check.plan(tmp_path, scripts_only=False, node=True)]
    assert labels == ["bots", "lint", "contracts", "content", "tests",
                      "apps/desktop check", "apps/web check", "apps/web build"]
    assert [label for label, _, _ in check.plan(tmp_path, False, node=True, e2e=True)][-1] == "apps/web e2e"
    assert [label for label, _, _ in check.plan(tmp_path, False, node=False, e2e=True)][-1] == "tests"
    on_postgres = check.plan(tmp_path, False, node=False, postgres=True)
    assert on_postgres[-1][0] == "tests on postgres" and on_postgres[-1][1][-1] == "--postgres"
    assert [label for label, _, _ in check.plan(tmp_path, False, node=False)][-1] == "tests"
    scripts = check.plan(tmp_path, scripts_only=True, node=True)
    assert [label for label, _, _ in scripts] == ["bots", "lint", "contracts", "tests"]
    assert all("packages" not in command for _, command, _ in scripts)


@pytest.mark.parametrize("command", [
    ["dev/bootstrap.py", "--web", "--dry-run"],
    ["dev/serve.py", "--dry-run", "api", "--", "--log-level", "debug; echo hi"],
    ["ci/check.py", "--dry-run"],
])
def test_dry_runs_start_nothing(command: list[str], tmp_path: Path) -> None:
    """Dry runs exit 0 from another directory, print the commands, and leave the repository unchanged."""
    local = REPO / bootstrap.LOCAL
    existed = local.exists()
    result = subprocess.run([sys.executable, str(SCRIPTS / command[0]), *command[1:]],
                            capture_output=True, text=True, cwd=tmp_path, check=False)
    assert result.returncode == 0, result.stderr
    assert local.exists() == existed
    if "serve.py" in command[0]:
        assert "homelab_kit_api.main:app" in result.stderr
        assert '"debug; echo hi"' in result.stderr  # forwarded as one argument, not run by a shell


def test_failures_propagate(tmp_path: Path) -> None:
    """A missing program is exit 127, and run_steps stops at the first failure."""
    assert common.run(["definitely-not-a-program-xyz"], tmp_path) == 127
    assert common.run_steps([(["definitely-not-a-program-xyz"], tmp_path), ([sys.executable, "-c", "x"], tmp_path)]) == 127
