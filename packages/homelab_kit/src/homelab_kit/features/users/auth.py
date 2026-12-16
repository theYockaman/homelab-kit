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

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.config import NAME
from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.users.service import User, UsersService

SESSION_COOKIE = "homelab_kit_session"
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "homelab_kit"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def check_exposure(app: App) -> None:
    """Refuse to listen beyond this machine until an active admin exists (nobody could manage it otherwise).

    Raises RuntimeError, which makes the API's startup fail with this message."""
    if app.cfg.api_host in LOOPBACK:
        return
    with app.session() as session:
        admins = UsersService(session).count(role="admin", active_only=True)
    if not admins:
        raise RuntimeError(f"{NAME}: api_host={app.cfg.api_host} needs an admin first: "
                         f"run `{NAME} users create-admin <username>` on this machine")


def bearer(request: Request) -> str | None:
    """The token in ``Authorization: Bearer ...``, if any."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def require_browser_header(request: Request) -> None:
    """Refuse a state-changing cookie request without ``X-Requested-With: homelab_kit`` (CSRF protection)."""
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(status_code=403, detail=f"Missing the {CSRF_HEADER}: {CSRF_VALUE} header")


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
