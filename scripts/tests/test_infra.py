"""The Compose file keeps the promises infra/README.md makes: loopback-only ports and an API that restarts with Docker.

The Tailscale recipe depends on both: ``tailscale serve`` forwards to 127.0.0.1, and the stack comes back on boot.
"""

from __future__ import annotations

from pathlib import Path

COMPOSE = Path(__file__).parents[2] / "infra" / "compose.yaml"


def services(text: str) -> dict[str, list[str]]:
    """Each service's lines (its block under ``services:``), from a Compose file without a YAML parser."""
    found: dict[str, list[str]] = {}
    current: str | None = None
    in_services = False
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            in_services = line.rstrip() == "services:"
            current = None
        elif in_services and indent == 2 and line.rstrip().endswith(":"):
            current = line.strip()[:-1]
            found[current] = []
        elif in_services and current:
            found[current].append(line)
    return found


def ports(lines: list[str]) -> list[str]:
    """The entries of a service's ``ports:`` list, unquoted."""
    entries: list[str] = []
    inside, depth = False, 0
    for line in lines:
        indent = len(line) - len(line.lstrip())
        if line.strip() == "ports:":
            inside, depth = True, indent
        elif inside and indent > depth and line.strip().startswith("- "):
            entries.append(line.strip()[2:].strip().strip("'\""))
        elif inside and indent <= depth:
            inside = False
    return entries


def test_every_published_port_is_on_loopback() -> None:
    """No service publishes a port beyond 127.0.0.1 (Tailscale or a TLS proxy reaches it from there)."""
    found = services(COMPOSE.read_text(encoding="utf-8"))
    assert "api" in found
    published = {name: ports(lines) for name, lines in found.items()}
    assert published["api"], "the api service publishes its port"
    for name, entries in published.items():
        for entry in entries:
            assert entry.startswith("127.0.0.1:"), f"{name} publishes {entry} beyond loopback"


def test_the_api_restarts_with_docker() -> None:
    """The API comes back after a reboot once Docker starts, as the recipe's "Start on boot" step says."""
    api = services(COMPOSE.read_text(encoding="utf-8"))["api"]
    assert "    restart: unless-stopped" in api


def test_the_parser_sees_a_wildcard_port() -> None:
    """The check above would catch a port opened to every interface."""
    text = 'services:\n  api:\n    ports:\n      - "8150:8150"\n      - "127.0.0.1:1:1"\n    restart: always\n'
    assert ports(services(text)["api"]) == ["8150:8150", "127.0.0.1:1:1"]
