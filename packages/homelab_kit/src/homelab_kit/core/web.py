"""Shared FastAPI pieces: the running app and a database session per request (``DATABASE``).

Who is calling is decided in ``homelab_kit.features.users.auth`` (``CURRENT_USER``, ``ADMIN``)."""

from __future__ import annotations

from collections.abc import AsyncIterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from homelab_kit.core.db import POOL_LIMIT
from homelab_kit.core.lifecycle import App


def client_key(request: Request) -> str:
    """Who is calling, for rate limits: the client's address (every caller behind one proxy shares it)."""
    return request.client.host if request.client else "unknown"


def current_app(request: Request) -> App:
    """The ``App`` that ``startup`` built for this process."""
    return request.app.state.app


async def database(app: App = Depends(current_app)) -> AsyncIterator[Session]:
    """A session for this request only. Use it through ``DATABASE``, never ``Depends(database)``."""
    with app.session() as session:
        yield session


# Every route takes its session as ``session: Session = DATABASE``; this one shared object carries the settings.
# - scope="function": the session closes as soon as the route function returns, not after the response is built
#   (for sync routes that needs another worker thread, and the connection would be held while waiting for one).
# - max_concurrency: at most as many sessions as the pool has connections. The rest wait without holding a worker
#   thread, so no thread ever blocks on the pool and finished requests can always give their connection back.
# Async, so opening and closing run on the event loop and never wait for a thread either.
DATABASE = Depends(database, scope="function", max_concurrency=POOL_LIMIT)

