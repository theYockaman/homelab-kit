"""Dependabot covers the uv workspace and every Node app, weekly, with grouped minor and patch updates."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / ".github" / "dependabot.yml"


def updates() -> list[str]:
    """The config's ``updates`` entries, each as its block of text."""
    text = CONFIG.read_text()
    return re.split(r"\n  - (?=package-ecosystem:)", text.split("updates:", 1)[1])[1:]


def entry(ecosystem: str) -> str:
    """The one update entry for ``ecosystem``."""
    found = [block for block in updates() if f'package-ecosystem: "{ecosystem}"' in block]
    assert len(found) == 1, f"expected one {ecosystem} entry"
    return found[0]


def test_every_node_app_and_the_uv_workspace_are_covered() -> None:
    """Each folder with a package-lock.json is listed for npm; the root uv.lock is covered by uv."""
    locks = sorted(f"/{p.parent.relative_to(ROOT).as_posix()}" for p in ROOT.glob("apps/*/package-lock.json"))
    locks += sorted(f"/{p.parent.relative_to(ROOT).as_posix()}" for p in ROOT.glob("packages/*/package-lock.json"))
    assert locks, "no Node apps found"
    assert sorted(re.findall(r'^\s+- "(/[^"]+)"', entry("npm"), re.MULTILINE)) == sorted(locks)
    assert (ROOT / "uv.lock").is_file() and 'directory: "/"' in entry("uv")


def test_weekly_grouped_and_limited() -> None:
    """Every entry is weekly, groups minor and patch bumps, and opens at most a few PRs."""
    assert "\nversion: 2\n" in CONFIG.read_text()
    blocks = updates()
    assert len(blocks) == 2
    for block in blocks:
        assert 'interval: "weekly"' in block
        assert 'update-types: ["minor", "patch"]' in block
        limit = re.search(r"open-pull-requests-limit: (\d+)", block)
        assert limit and 1 <= int(limit.group(1)) <= 5
