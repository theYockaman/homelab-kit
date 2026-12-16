"""The content folder is well formed, and the scripts and content READMEs link only to files that exist."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CONTENT = REPO / "content"
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


@pytest.mark.parametrize("path", sorted(CONTENT.rglob("*.toml")), ids=lambda p: p.relative_to(CONTENT).as_posix())
def test_toml_parses(path: Path) -> None:
    """Every TOML file in content/ parses."""
    tomllib.loads(path.read_text(encoding="utf-8"))


def test_schedules_shape() -> None:
    """Each schedule has a unique name, a job kind and a positive interval."""
    schedules = tomllib.loads((CONTENT / "schedules.toml").read_text(encoding="utf-8")).get("schedules", [])
    names = [s["name"] for s in schedules]
    assert len(names) == len(set(names))
    for schedule in schedules:
        assert set(schedule) == {"name", "job", "every_minutes"}, schedule
        assert isinstance(schedule["every_minutes"], int) and schedule["every_minutes"] > 0


@pytest.mark.parametrize("readme", sorted([*CONTENT.rglob("README.md"), *(REPO / "scripts").rglob("README.md")]),
                         ids=lambda p: p.relative_to(REPO).as_posix())
def test_readme_links_exist(readme: Path) -> None:
    """Local links in the content and scripts READMEs point at files or folders that exist."""
    text = FENCE.sub("", readme.read_text(encoding="utf-8"))
    for target in LINK.findall(text):
        if re.match(r"[a-z]+:", target) or target.startswith("#"):
            continue
        path = target.split("#")[0]
        assert (readme.parent / path).exists(), f"{readme.relative_to(REPO)}: broken link {target}"
