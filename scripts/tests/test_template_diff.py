"""The template diff script on a small synthetic template repository (offline, and still valid in a renamed app).

The fake template has its own tiny rename script and placeholder (``sampleapp``), so this test never depends on
the real template's files or name, which an app made from it no longer has.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "template_diff.py"
SPEC = importlib.util.spec_from_file_location("template_diff", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
template_diff = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(template_diff)

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "init.defaultBranch=main"]

# A stand-in for scripts/new_app.py: renames "sampleapp" (contents and paths) and deletes itself.
RENAME = '''
import sys
from pathlib import Path

name, root = sys.argv[1], Path(sys.argv[sys.argv.index("--root") + 1])
snake = name.replace("-", "_")
for path in sorted(root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
    if ".git" in path.relative_to(root).parts:
        continue
    if path.is_file() and path.suffix != ".bin" and path.name != "new_app.py":
        path.write_text(path.read_text().replace("sampleapp", snake))
    if "sampleapp" in path.name:
        path.rename(path.with_name(path.name.replace("sampleapp", snake)))
(root / "scripts" / "new_app.py").unlink()
'''

README = "# sampleapp\n\nWhat it is.\n\n## Status\n\n{status}\n\n## Versions\n\n{versions}\n"


def write(root: Path, files: dict[str, str | bytes]) -> None:
    """Write ``files`` (relative path -> text or bytes) under ``root``."""
    for relative, content in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")


def commit(root: Path, message: str, tag: str | None = None) -> None:
    """Commit everything in ``root`` (and tag it)."""
    subprocess.run([*GIT, "add", "--all"], cwd=root, check=True)
    subprocess.run([*GIT, "commit", "--quiet", "-m", message], cwd=root, check=True)
    if tag:
        subprocess.run([*GIT, "tag", tag], cwd=root, check=True)


@pytest.fixture
def template(tmp_path: Path) -> Path:
    """A template repository tagged v0.1.0, v0.2.0 and v0.10.0 (the latest, despite sorting as text)."""
    root = tmp_path / "template"
    root.mkdir()
    subprocess.run([*GIT, "init", "--quiet"], cwd=root, check=True)
    write(root, {
        "scripts/new_app.py": RENAME,
        "packages/sampleapp/core.py": "NAME = 'sampleapp'\nVALUE = 1\n",
        "packages/utilities-kit/text.py": "def shout(s): return s.upper()\n",
        "apps/ios/README.md": "iOS shell for sampleapp\n",
        "apps/web/logo.bin": b"\x89PNG\x00\x01",
        "README.md": README.format(status="Template.", versions="0.1.0"),
        "CHANGELOG.md": "# Changelog\n\n## 0.1.0\n",
        "TEMPLATE_VERSION": "0.1.0\n",
        ".kanbn/plan.md": "plan 1\n",
    })
    commit(root, "0.1.0", "v0.1.0")
    write(root, {
        "packages/sampleapp/core.py": "NAME = 'sampleapp'\nVALUE = 2\n",
        "packages/sampleapp/features/audit.py": "# audit for sampleapp\n",
        "apps/ios/README.md": "iOS shell for sampleapp, updated\n",
        "apps/web/logo.bin": b"\x89PNG\x00\x02",
        "README.md": README.format(status="Template, still.", versions="0.1.0, 0.2.0"),
        "CHANGELOG.md": "# Changelog\n\n## 0.2.0\n\n## 0.1.0\n",
        "TEMPLATE_VERSION": "0.2.0\n",
        ".kanbn/plan.md": "plan 2\n",
    })
    commit(root, "0.2.0", "v0.2.0")
    write(root, {"packages/utilities-kit/text.py": "def shout(s: str) -> str: return s.upper()\n"})
    commit(root, "0.10.0", "v0.10.0")
    return root


@pytest.fixture
def app(tmp_path: Path, template: Path) -> Path:
    """An app made from v0.1.0 and renamed task-tracker, with its own status and changelog, and no iOS app."""
    root = tmp_path / "task-tracker"
    subprocess.run([*GIT, "clone", "--quiet", "--branch", "v0.1.0", template.as_uri(), str(root)], check=True,
                   capture_output=True)
    subprocess.run([*GIT, "remote", "remove", "origin"], cwd=root, check=True)
    subprocess.run([sys.executable, "scripts/new_app.py", "task-tracker", "--root", str(root)], cwd=root,
                   check=True)
    write(root, {"README.md": README.format(status="Tracks tasks. Next: due dates.", versions="0.1.0"),
                 "CHANGELOG.md": "# Changelog\n\n- Started from AppTemplate 0.1.0.\n"})
    subprocess.run(["rm", "-rf", str(root / "apps" / "ios")], check=True)
    commit(root, "our app")
    return root


def run(app: Path, template: Path, *args: str) -> tuple[int, str]:
    """Run the script for ``app`` against ``template``, writing the patch to a file; return (exit code, patch)."""
    patch = app.parent / "template.patch"
    patch.unlink(missing_ok=True)  # a run with nothing to apply writes no file
    code = template_diff.main(["--repo", str(template), "--root", str(app), "-o", str(patch), *args])
    return code, patch.read_text(encoding="utf-8") if patch.exists() else ""


def test_the_patch_is_renamed_and_leaves_out_what_the_app_owns(app: Path, template: Path,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    """From TEMPLATE_VERSION to the latest tag: renamed paths and text, new and binary files, nothing app-owned."""
    code, patch = run(app, template)
    assert code == 0
    changed = {line.split(" b/")[-1] for line in patch.splitlines() if line.startswith("diff --git ")}
    assert changed == {"packages/task_tracker/core.py", "packages/task_tracker/features/audit.py",
                       "packages/utilities-kit/text.py", "apps/web/logo.bin", "README.md"}
    assert "+# audit for task_tracker" in patch and "-VALUE = 1" in patch and "+VALUE = 2" in patch
    assert "sampleapp" not in patch  # everything reads like the app
    assert "GIT binary patch" in patch
    assert "Status" not in patch and "Tracks tasks" not in patch and "Template, still" not in patch
    assert "+0.1.0, 0.2.0" in patch  # the rest of the README still updates
    summary = capsys.readouterr().err
    assert "v0.1.0 -> v0.10.0, renamed to task-tracker: 5 file(s) changed" in summary
    for left in ("CHANGELOG.md", ".kanbn", "TEMPLATE_VERSION", "README.md ## Status", "apps/ios/"):
        assert left in summary
    assert "echo 0.10.0 > TEMPLATE_VERSION" in summary


def test_the_patch_applies_to_the_app(app: Path, template: Path) -> None:
    """``git apply --3way`` takes it cleanly, and the app's own files are untouched."""
    code, _ = run(app, template, "--to", "v0.2.0")
    assert code == 0
    subprocess.run([*GIT, "apply", "--3way", str(app.parent / "template.patch")], cwd=app, check=True,
                   capture_output=True)
    assert (app / "packages/task_tracker/core.py").read_text() == "NAME = 'task_tracker'\nVALUE = 2\n"
    assert (app / "apps/web/logo.bin").read_bytes() == b"\x89PNG\x00\x02"
    assert "Tracks tasks. Next: due dates." in (app / "README.md").read_text()
    assert (app / "CHANGELOG.md").read_text().startswith("# Changelog\n\n- Started from")
    assert (app / "TEMPLATE_VERSION").read_text() == "0.1.0\n"  # the user bumps it after checking
    assert not (app / "apps/ios").exists()


def test_a_branch_target_and_nothing_to_do(app: Path, template: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``--to`` a branch works (no version bump suggested); the same version gives an empty patch."""
    code, patch = run(app, template, "--to", "main")
    assert code == 0 and "packages/utilities-kit/text.py" in patch
    assert "once main is released" in capsys.readouterr().err
    code, patch = run(app, template, "--to", "v0.1.0")
    assert code == 0 and patch == "" and "Nothing to apply." in capsys.readouterr().err


def test_names_versions_and_refusals(app: Path, template: Path, tmp_path: Path,
                                     capsys: pytest.CaptureFixture[str]) -> None:
    """The name comes from packages/, the start from TEMPLATE_VERSION; missing ones are explained."""
    assert template_diff.app_name(app) == "task-tracker"
    assert template_diff.started_from(app) == "v0.1.0"
    assert template_diff.latest_tag(str(template)) == "v0.10.0"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert template_diff.main(["--repo", str(template), "--root", str(empty), "--to", "v0.2.0"]) == 1
    assert "no TEMPLATE_VERSION here" in capsys.readouterr().err
    (empty / "TEMPLATE_VERSION").write_text("0.1.0\n")
    assert template_diff.main(["--repo", str(template), "--root", str(empty), "--to", "v0.2.0"]) == 1
    assert "pass --name" in capsys.readouterr().err
    assert template_diff.main(["--repo", str(template), "--root", str(app), "--to", "v9.9.9"]) == 1
    assert "git clone failed" in capsys.readouterr().err
