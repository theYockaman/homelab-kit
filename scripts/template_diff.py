"""What changed in AppTemplate since this app was made from it, as a patch for this app.

Run it in an app made from the template (it stays in every app, unlike the rename script):

    python3 scripts/template_diff.py                      # from TEMPLATE_VERSION to the latest release, to stdout
    python3 scripts/template_diff.py --to v0.3.0 -o template.patch
    git apply --3way template.patch                       # then fix any conflicts, run the checks, and
    echo 0.3.0 > TEMPLATE_VERSION                         # record the version you are now on

It fetches the template at the app's ``TEMPLATE_VERSION`` tag and at the newer one, renames both copies to this
app's name with each copy's own rename script (so they read like this app), and diffs them. Left out, and listed
on stderr: what the app owns (``CHANGELOG.md``, ``.kanbn/``, ``TEMPLATE_VERSION``, the README's ``## Status``
section) and every file or folder the template had that this app has removed (say, ``apps/ios``).

Needs git and network access to the template (or ``--repo`` pointing at a local clone). Standard library only.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_REPO = "https://github.com/theYockaman/AppTemplate.git"
SHARED_PACKAGE = "utilities-kit"
# What the app owns: never part of the patch.
APP_OWNED = ("CHANGELOG.md", ".kanbn", "TEMPLATE_VERSION")
STATUS = re.compile(r"^## Status\n.*?(?=^## |\Z)", re.MULTILINE | re.DOTALL)
TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
# Never compared: git data, installs, runtime output, caches.
SKIP_DIRS = frozenset({".git", ".venv", "node_modules", "var", "__pycache__", ".pytest_cache", ".ruff_cache",
                       ".mypy_cache", "dist", "build", "www"})
IDENTITY = ["-c", "user.name=template-diff", "-c", "user.email=template-diff@example.invalid",
            "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]


def git(*args: str, cwd: Path | None = None) -> str:
    """Run git and return its output; CalledProcessError (with git's message) if it fails."""
    done = subprocess.run(["git", *IDENTITY, *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout


def app_name(root: Path) -> str:
    """The app's kebab-case name, from its one package beside utilities-kit (``packages/task_tracker``)."""
    packages = root / "packages"
    names = sorted(p.name for p in packages.iterdir() if p.is_dir() and p.name != SHARED_PACKAGE) \
        if packages.is_dir() else []
    if len(names) != 1:
        raise ValueError(f"can't tell the app's name from packages/ ({', '.join(names) or 'empty'}): pass --name")
    return names[0].replace("_", "-")


def started_from(root: Path) -> str:
    """The tag of the template version in ``TEMPLATE_VERSION`` (``0.1.0`` -> ``v0.1.0``)."""
    stamp = root / "TEMPLATE_VERSION"
    if not stamp.is_file():
        raise ValueError("no TEMPLATE_VERSION here: run this in an app made from the template, or pass --from")
    version = stamp.read_text(encoding="utf-8").strip()
    return version if version.startswith("v") else f"v{version}"


def latest_tag(repo: str) -> str:
    """The highest ``vX.Y.Z`` tag in the template repository."""
    tags = [line.rsplit("refs/tags/", 1)[-1] for line in git("ls-remote", "--tags", "--refs", repo).splitlines()]
    versions = sorted((tuple(int(n) for n in m.groups()), tag) for tag in tags if (m := TAG.match(tag)))
    if not versions:
        raise ValueError(f"{repo} has no vX.Y.Z tags: pass --to")
    return versions[-1][1]


def source(repo: str) -> str:
    """A clone URL; local folders become ``file://`` so a shallow clone works."""
    path = Path(repo).expanduser()
    return path.resolve().as_uri() if path.exists() else repo


def fetch(repo: str, ref: str, into: Path, name: str) -> Path:
    """The template at ``ref`` (a tag or branch) in ``into``, renamed to ``name`` by its own rename script."""
    git("clone", "--quiet", "--depth", "1", "--branch", ref, source(repo), str(into))
    shutil.rmtree(into / ".git")
    rename = into / "scripts" / "new_app.py"
    if not rename.is_file():
        raise ValueError(f"the template at {ref} has no scripts/new_app.py")
    subprocess.run([sys.executable, str(rename), name, "--root", str(into)], check=True, capture_output=True,
                   text=True)
    return into


def files(root: Path) -> set[Path]:
    """Every file under ``root`` (relative), skipping git data, installs, runtime output and caches."""
    found: set[Path] = set()
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts):
            continue
        if path.is_file() or path.is_symlink():
            found.add(rel)
    return found


def leave_out(old: Path, new: Path, app: Path) -> list[str]:
    """Remove from both copies what the app owns or has removed. Returns what was left out, for the summary."""
    left: list[str] = []
    for owned in APP_OWNED:
        for copy in (old, new):
            target = copy / owned
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
        left.append(f"{owned} (the app's own)")
    for copy in (old, new):
        readme = copy / "README.md"
        if readme.is_file():
            readme.write_text(STATUS.sub("", readme.read_text(encoding="utf-8")), encoding="utf-8")
    left.append("README.md ## Status (the app's own)")

    # What the template had and this app removed: a whole top folder (apps/ios), or single files.
    folders = {Path(*rel.parts[:2]) for rel in files(old) if len(rel.parts) > 2}  # apps/ios, packages/x, ...
    removed_dirs = sorted((folder for folder in folders if not (app / folder).exists()), key=str)
    for rel in removed_dirs:
        for copy in (old, new):
            shutil.rmtree(copy / rel, ignore_errors=True)
        left.append(f"{rel.as_posix()}/ (removed from this app)")
    for rel in sorted(files(old), key=str):
        if not (app / rel).exists():
            for copy in (old, new):
                (copy / rel).unlink(missing_ok=True)
            left.append(f"{rel.as_posix()} (removed from this app)")
    return left


def diff(old: Path, new: Path, work: Path) -> str:
    """A git patch (renames detected, binaries included) that turns ``old`` into ``new``."""
    work.mkdir()
    git("init", "--quiet", cwd=work)
    for rel in files(old):
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(old / rel, work / rel, follow_symlinks=False)
    git("add", "--all", "--force", cwd=work)
    git("commit", "--quiet", "--allow-empty", "-m", "old", cwd=work)
    for rel in files(work):
        (work / rel).unlink()
    for rel in files(new):
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(new / rel, work / rel, follow_symlinks=False)
    git("add", "--all", "--force", cwd=work)
    return git("diff", "--cached", "--binary", "--find-renames", cwd=work)


def template_diff(app: Path, repo: str, old_ref: str, new_ref: str, name: str) -> tuple[str, list[str]]:
    """The patch from ``old_ref`` to ``new_ref`` for the app at ``app``, and what was left out."""
    with tempfile.TemporaryDirectory(prefix="template-diff-") as tmp:
        old = fetch(repo, old_ref, Path(tmp) / "old", name)
        new = fetch(repo, new_ref, Path(tmp) / "new", name)
        left = leave_out(old, new, app)
        return diff(old, new, Path(tmp) / "work"), left


def say(line: str = "") -> None:
    """Print a line of the summary to stderr, so stdout carries only the patch."""
    print(line, file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Work out the versions and the name, make the patch, and say what to do with it."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--to", help="the template version to update to: a tag like v0.3.0, or a branch "
                                     "(default: the latest vX.Y.Z tag)")
    parser.add_argument("--from", dest="from_ref", help="the version the app is on (default: TEMPLATE_VERSION)")
    parser.add_argument("--name", help="the app's kebab-case name (default: from packages/)")
    parser.add_argument("--repo", default=TEMPLATE_REPO, help="the template repository (a URL or a local clone)")
    parser.add_argument("-o", "--output", type=Path, help="write the patch here instead of to stdout")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    app = args.root.resolve()
    try:
        old_ref = args.from_ref or started_from(app)
        new_ref = args.to or latest_tag(args.repo)
        name = args.name or app_name(app)
        patch, left = template_diff(app, args.repo, old_ref, new_ref, name)
    except (ValueError, OSError) as exc:
        print(f"template_diff: {exc}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        step = exc.cmd[len(IDENTITY) + 1] if exc.cmd[0] == "git" else Path(exc.cmd[1]).name  # clone, or new_app.py
        print(f"template_diff: {'git ' if exc.cmd[0] == 'git' else ''}{step} failed: {(exc.stderr or '').strip()}",
              file=sys.stderr)
        return 1

    changed = len(re.findall(r"^diff --git ", patch, re.MULTILINE))
    say(f"Template {old_ref} -> {new_ref}, renamed to {name}: {changed} file(s) changed.")
    say("Left out:")
    for item in left:
        say(f"  {item}")
    if not changed:
        say("Nothing to apply.")
        return 0
    if args.output:
        args.output.write_text(patch, encoding="utf-8")
        target = args.output
    else:
        sys.stdout.write(patch)
        target = Path("<the patch>")
    bump = (f"echo {new_ref.removeprefix('v')} > TEMPLATE_VERSION" if TAG.match(new_ref)
            else f"set TEMPLATE_VERSION once {new_ref} is released as a version")
    say()
    say(f"Next: git apply --3way {target} (or --reject to keep going past a failed hunk), fix any conflicts, run")
    say(f"uv run python scripts/ci/check.py --e2e, then {bump}, and commit.")
    say("The template's CHANGELOG.md says what each version changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
