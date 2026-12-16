"""Who is calling: the FastAPI dependencies every protected route uses.

    from homelab_kit.features.users.auth import ADMIN, CURRENT_USER

    router = APIRouter(prefix="/api/things", dependencies=[CURRENT_USER])   # any signed-in user
    @router.delete("/{id}", dependencies=[ADMIN])                            # admins only
    def remove(..., user: User = CURRENT_USER): ...                          # the user, when the route needs it
    def change(..., actor: Actor = CURRENT_ACTOR): ...                       # who, for a service that audits

A caller proves who they are with ``Authorization: Bearer <token>`` (a ``tok_`` personal API token, or a ``ses_``
session token from a mobile app's sign-in), or with the HttpOnly session cookie the web UI gets at sign-in. A request
that relies on the cookie and changes something (anything but GET, HEAD, OPTIONS) must also send
``X-Requested-With: homelab_kit``: a page on another site can't add that header, so it can't act with the user's cookie.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.users.service import User, UsersService

SESSION_COOKIE = "homelab_kit_session"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "homelab_kit"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def bearer(request: Request) -> str | None:
    """The token in ``Authorization: Bearer ...``, if any."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def require_browser_header(request: Request) -> None:
    """Refuse a state-changing cookie request without ``X-Requested-With: homelab_kit``, or from a page on another site
    (CSRF protection). Works over plain http on any address the app is reached by (localhost, a tailnet name)."""
    if request.method in SAFE_METHODS:
        return
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(status_code=403, detail=f"Missing the {CSRF_HEADER}: {CSRF_VALUE} header")
    origin = request.headers.get("origin")
    if origin is not None and not trusted_origin(request, origin):
        raise HTTPException(status_code=403, detail=f"Requests from {origin} aren't allowed: open the app at its own "
                                                    "address, or add that origin to cors_origins")


def trusted_origin(request: Request, origin: str) -> bool:
    """Whether a browser's ``Origin`` is the app itself (same host and port as the request, whatever the scheme, so
    a TLS proxy in front still matches), or one the config names (``cors_origins``, ``notifications.public_url``)."""
    if urlsplit(origin).netloc.lower() == request.headers.get("host", "").lower():
        return True
    cfg = current_app(request).cfg
    named = {*cfg.cors_origins, cfg.notifications.public_url or ""}
    return origin.rstrip("/").lower() in {entry.rstrip("/").lower() for entry in named if entry}


def credential(request: Request) -> str | None:
    """The token this request signs in with: a bearer token, else the session cookie (CSRF-checked)."""
    token = bearer(request)
    if token:
        return token
    cookie = request.cookies.get(SESSION_COOKIE)
    if cookie:
        require_browser_header(request)
    return cookie


def users_service(session: Session = DATABASE, app: App = Depends(current_app)) -> UsersService:
    """A UsersService on this request's session, with the app's auth settings."""
    return UsersService(session, app.cfg.auth)


def current_user(request: Request, users: UsersService = Depends(users_service)) -> User:
    """The signed-in user, or 401."""
    token = credential(request)
    user = users.user_for(token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in first", headers={"WWW-Authenticate": "Bearer"})
    request.state.token = token
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    """The signed-in user if they are an admin, else 403."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admins only")
    return user


def current_actor(request: Request, user: User = Depends(current_user)) -> Actor:
    """The signed-in user as an ``Actor``: via "web" (the cookie), "app" (a bearer session) or "token <prefix>"."""
    token: str = request.state.token
    if token.startswith("tok_"):
        via = f"token {token[:12]}"
    else:
        via = "app" if bearer(request) else "web"
    return Actor(user_id=user.id, name=user.username, via=via)


def acting_users(session: Session = DATABASE, app: App = Depends(current_app),
                 actor: Actor = Depends(current_actor)) -> UsersService:
    """A UsersService that records its changes as the signed-in user."""
    return UsersService(session, app.cfg.auth, actor)


CURRENT_USER = Depends(current_user)
CURRENT_ACTOR = Depends(current_actor)
ADMIN = Depends(require_admin)
