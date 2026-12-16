"""The CLI against a fake server."""

from __future__ import annotations

import json

import httpx
import pytest
from homelab_kit_cli.main import main


def test_notes_add_posts_json(capsys: pytest.CaptureFixture[str]) -> None:
    """``notes add`` posts the title and body and prints the reply."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        """Record the request and answer like the API."""
        seen.update(path=request.url.path, body=json.loads(request.content))
        return httpx.Response(201, json={"id": 1, "title": "Hi"})

    assert main(["notes", "add", "Hi", "--body", "b"], httpx.MockTransport(handler)) == 0
    assert seen == {"path": "/api/notes", "body": {"title": "Hi", "body": "b"}}
    assert json.loads(capsys.readouterr().out)["id"] == 1


def test_token_is_sent_as_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    """``HOMELAB_KIT_TOKEN`` goes in the Authorization header, and nothing goes without it."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        """Record the Authorization header."""
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"ok": True})

    monkeypatch.delenv("HOMELAB_KIT_TOKEN", raising=False)
    assert main(["health"], httpx.MockTransport(handler)) == 0
    monkeypatch.setenv("HOMELAB_KIT_TOKEN", "tok_abc")
    assert main(["health"], httpx.MockTransport(handler)) == 0
    assert seen == [None, "Bearer tok_abc"]


def test_notes_list_prints_the_page_items(capsys: pytest.CaptureFixture[str]) -> None:
    """``notes list`` asks for one page with the search and sort given, and prints just its notes."""
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        """Record the query and answer with a page."""
        seen.update(request.url.params)
        return httpx.Response(200, json={"items": [{"id": 2, "title": "Milk"}], "total": 1, "limit": 5,
                                         "offset": 0, "sort": "title", "q": "mi"})

    assert main(["notes", "list", "--limit", "5", "--search", "mi", "--sort", "title"],
                httpx.MockTransport(handler)) == 0
    assert seen == {"limit": "5", "q": "mi", "sort": "title"}
    assert json.loads(capsys.readouterr().out) == [{"id": 2, "title": "Milk"}]


def test_server_error_exits_1() -> None:
    """An HTTP error is reported, not raised."""
    assert main(["health"], httpx.MockTransport(lambda _r: httpx.Response(500))) == 1
