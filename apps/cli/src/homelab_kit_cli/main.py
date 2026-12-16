"""``homelab-kit-cli``: call homelab-kit-api from a terminal. ``HOMELAB_KIT_URL`` picks the server, ``HOMELAB_KIT_TOKEN`` signs you in.

Make the token in the web UI (Account, API tokens). It acts as you, so keep it out of shell history and files you
share."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import httpx


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """An HTTP client for the configured server."""
    headers = {}
    if os.environ.get("HOMELAB_KIT_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['HOMELAB_KIT_TOKEN']}"
    return httpx.Client(base_url=os.environ.get("HOMELAB_KIT_URL", "http://127.0.0.1:8150"),
                        headers=headers, timeout=30, transport=transport)


def call(http: httpx.Client, args: argparse.Namespace) -> Any:
    """Run one subcommand and return the decoded response."""
    if args.command == "health":
        response = http.get("/health")
    elif args.notes == "add":
        response = http.post("/api/notes", json={"title": args.title, "body": args.body})
    else:
        params = {"limit": args.limit, "q": args.search, "sort": args.sort}
        response = http.get("/api/notes", params={k: v for k, v in params.items() if v})
        response.raise_for_status()
        return response.json()["items"]
    response.raise_for_status()
    return response.json()


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    """Parse arguments, call the API and print JSON."""
    parser = argparse.ArgumentParser(prog="homelab-kit-cli", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("health", help="Server health")
    notes = commands.add_parser("notes", help="Notes").add_subparsers(dest="notes", required=True)
    add = notes.add_parser("add", help="Add a note")
    add.add_argument("title")
    add.add_argument("--body", default="")
    listing = notes.add_parser("list", help="List notes")
    listing.add_argument("--limit", type=int, default=20)
    listing.add_argument("--search", help="only notes whose title or body contains this")
    listing.add_argument("--sort", help="title, -title, created_at or -created_at (default: newest first)")
    args = parser.parse_args(argv)
    try:
        with client(transport) as http:
            print(json.dumps(call(http, args), indent=2))
    except httpx.HTTPError as exc:
        print(f"homelab-kit-cli: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
