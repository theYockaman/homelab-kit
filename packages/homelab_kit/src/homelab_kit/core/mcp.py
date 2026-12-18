"""The app's tools for AI clients, over MCP (Model Context Protocol).

A feature offers tools by listing them as ``TOOLS`` in its ``tools.py``. tool-kit's ``McpApp`` serves them at ``/mcp``
once ``[mcp] enabled`` is on. A client signs in with a token made by ``homelab_kit mcp create``, and acts as that user.

    @tool(read_only=True)
    def search_notes(ctx: ToolContext, words: str) -> dict:
        \"""Find notes by words in the title or body.\"""
        with acting(ctx) as (session, actor):
            ...

A tool that isn't ``read_only`` changes data: clients ask the person first, and a read-only token can't see it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy.orm import Session
from tool_kit import McpApp, TokenFile, Tool, ToolContext, ToolError, caller_of
from tool_kit.middleware.audit import AuditRecord

from homelab_kit.core.actor import Actor
from homelab_kit.core.config import AppConfig
from homelab_kit.core.lifecycle import App
from homelab_kit.core.logging import get_logger
from homelab_kit.features import feature_modules
from homelab_kit.features.users.service import User, UsersService

PATH = "/mcp"
log = get_logger("mcp")


@dataclass(frozen=True)
class Principal:
    """What a tool needs to act as the signed-in user."""

    app: App
    user: User


def collect_tools() -> list[Tool]:
    """Every feature's ``TOOLS``."""
    return [tool for module in feature_modules("tools") for tool in module.TOOLS]


@contextmanager
def acting(ctx: ToolContext) -> Iterator[tuple[Session, Actor]]:
    """A database session and the actor to audit as, for one tool call. A service's refusal (ValueError, LookupError)
    becomes the tool's error message."""
    caller = caller_of(ctx)
    user = caller.principal.user
    try:
        with caller.principal.app.session() as session:
            yield session, Actor(user_id=user.id, name=user.username, via=f"mcp {caller.token_prefix}")
    except (ValueError, LookupError) as exc:
        raise ToolError(str(exc.args[0]) if exc.args else "Not found") from exc


def token_store(cfg: AppConfig, get_app: Callable[[], App]) -> TokenFile:
    """The MCP tokens (hashes only, in ``var/data/mcp-tokens.json``). A deactivated user's tokens stop working."""

    def find_user(user_id: str) -> Principal | None:
        """The active user with this id."""
        app = get_app()
        with app.session() as session:
            user = UsersService(session).get(int(user_id))
        return Principal(app, user) if user and user.active else None

    return TokenFile(cfg.paths.data / "mcp-tokens.json", find_user)


def log_call(record: AuditRecord) -> None:
    """Log who called which tool and how it went; never its arguments or result."""
    log.info("mcp.call", tool=record.tool, user_id=record.user_id, outcome=record.outcome,
             ms=round(record.duration_ms))


def make_mcp(cfg: AppConfig, get_app: Callable[[], App]) -> McpApp:
    """The MCP server over every feature's tools. ``get_app`` returns the running app, once started."""
    return McpApp(cfg.app_name, collect_tools(), authenticate=token_store(cfg, get_app).authenticate,
                  enabled=cfg.mcp.enabled, allowed_origins=cfg.mcp.allowed_origins, path=PATH,
                  instructions=f"The {cfg.app_name} app.", on_call=log_call)
