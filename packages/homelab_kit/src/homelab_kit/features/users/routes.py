"""Sign-in under ``/api/auth`` (any visitor or signed-in user) and user admin under ``/api/users`` (admins)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from homelab_kit.core.lifecycle import App
from homelab_kit.core.ratelimit import RateLimit
from homelab_kit.core.web import client_key, current_app
from homelab_kit.features.instance.service import InstanceSettings, SignupMode
from homelab_kit.features.setup.service import SetupService
from homelab_kit.features.users.auth import (
    ADMIN,
    CURRENT_USER,
    SESSION_COOKIE,
    acting_users,
    require_browser_header,
    users_service,
)
from homelab_kit.features.users.service import (
    FLOOR_PASSWORD,
    ApiToken,
    LoginFailed,
    Role,
    User,
    UsersService,
)

auth = APIRouter(prefix="/api/auth", tags=["auth"])
admin = APIRouter(prefix="/api/users", tags=["users"], dependencies=[ADMIN])
routers = [auth, admin]

SIGNUPS = RateLimit(limit=10, window=3600)  # self sign-ups per client address per hour


class LoginIn(BaseModel):
    """What the sign-in form sends. ``bearer`` asks for the session token in the response instead of a cookie
    (for the mobile apps, whose page is on another origin)."""

    username: str
    password: str
    bearer: bool = False


class LoginOut(BaseModel):
    """The signed-in user, and the session token when ``bearer`` was asked for."""

    user: User
    token: str | None = None


class Status(BaseModel):
    """What the sign-in page needs before anyone signs in: whether anyone can sign in yet, whether the setup
    wizard is open, the app's name, whether sign-up is open, and the shortest password allowed."""

    users: bool
    setup: bool = False
    app_name: str = "Homelab Kit"
    signup: SignupMode = "invite"
    min_password: int = 12


class PasswordChange(BaseModel):
    """The signed-in user's own password change."""

    current: str
    new: str


class NewToken(BaseModel):
    """A token request: what the token is for."""

    name: str


class CreatedToken(BaseModel):
    """A new token, shown this once."""

    token: str
    info: ApiToken


class NewUser(BaseModel):
    """An admin adding someone."""

    username: str
    password: str
    role: Role = "staff"


class UserChange(BaseModel):
    """An admin changing someone's role or active flag."""

    role: Role | None = None
    active: bool | None = None


class PasswordReset(BaseModel):
    """An admin setting someone's password."""

    password: str


def refuse(error: Exception) -> HTTPException:
    """A ValueError as 422, a LookupError as 404."""
    return HTTPException(status_code=404 if isinstance(error, LookupError) else 422, detail=str(error))


@auth.get("/status")
def status(users: UsersService = Depends(users_service), app: App = Depends(current_app)) -> Status:
    """Whether any user exists and whether setup is needed (the web UI then opens the setup wizard)."""
    basics = InstanceSettings(users.session, app.cfg).basics()
    return Status(users=users.count() > 0, setup=SetupService(users.session, app.cfg).needed(),
                  app_name=basics.app_name, signup=basics.signup_mode,
                  min_password=max(app.cfg.auth.min_password_length, FLOOR_PASSWORD))


@auth.post("/login")
def login(body: LoginIn, request: Request, response: Response, users: UsersService = Depends(users_service),
          app: App = Depends(current_app)) -> LoginOut:
    """Sign in. The same 401 for a wrong username, a wrong password, an inactive or a locked-out user."""
    require_browser_header(request)
    try:
        user = users.authenticate(body.username, body.password)
    except LoginFailed:
        raise HTTPException(status_code=401, detail="Wrong username or password") from None
    return start_session(user, users, request, response, app, bearer=body.bearer)


def start_session(user: User, users: UsersService, request: Request, response: Response, app: App, *,
                  bearer: bool = False) -> LoginOut:
    """Sign ``user`` in: the session cookie, or with ``bearer`` the session token in the response."""
    token, expires = users.start_session(user.id)
    if bearer:
        return LoginOut(user=user, token=token)
    secure = app.cfg.auth.secure_cookie
    response.set_cookie(SESSION_COOKIE, token, max_age=app.cfg.auth.session_days * 86400, expires=expires,
                        httponly=True, samesite="lax", path="/",
                        secure=request.url.scheme == "https" if secure is None else secure)
    return LoginOut(user=user)


@auth.post("/signup", status_code=201)
def signup(body: LoginIn, request: Request, response: Response, users: UsersService = Depends(users_service),
           app: App = Depends(current_app)) -> LoginOut:
    """Make your own staff account and sign in, when sign-up is open (set in setup). Otherwise 403: an admin adds
    people on the Users page."""
    require_browser_header(request)
    wait = SIGNUPS.take(client_key(request))
    if wait:
        raise HTTPException(status_code=429, detail=f"Too many sign-ups: try again in {wait} seconds",
                            headers={"Retry-After": str(wait)})
    if InstanceSettings(users.session, app.cfg).basics().signup_mode != "open":
        raise HTTPException(status_code=403, detail="Sign-up is closed: ask an admin to add you")
    try:
        user = users.create(body.username, body.password, "staff")
    except ValueError as error:
        raise refuse(error) from error
    return start_session(user, users, request, response, app, bearer=body.bearer)


@auth.post("/logout", status_code=204)
def logout(request: Request, response: Response, users: UsersService = Depends(users_service),
           _user: User = CURRENT_USER) -> None:
    """Sign this session out (an API token stays valid: revoke it instead)."""
    token = request.state.token
    if token.startswith("ses_"):
        users.end_session(token)
    response.delete_cookie(SESSION_COOKIE, path="/")


@auth.get("/me")
def me(user: User = CURRENT_USER) -> User:
    """The signed-in user."""
    return user


@auth.post("/password", status_code=204)
def change_password(body: PasswordChange, request: Request, users: UsersService = Depends(acting_users),
                    user: User = CURRENT_USER) -> None:
    """Change your own password; every other session of yours is signed out."""
    try:
        users.change_password(user.id, body.current, body.new, keep_session=request.state.token)
    except ValueError as error:
        raise refuse(error) from error


@auth.get("/tokens")
def list_tokens(users: UsersService = Depends(users_service), user: User = CURRENT_USER) -> list[ApiToken]:
    """Your personal API tokens."""
    return users.tokens(user.id)


@auth.post("/tokens", status_code=201)
def create_token(body: NewToken, users: UsersService = Depends(acting_users),
                 user: User = CURRENT_USER) -> CreatedToken:
    """A new personal API token for the CLI or a script. The token is in this response only."""
    try:
        token, info = users.create_token(user.id, body.name)
    except ValueError as error:
        raise refuse(error) from error
    return CreatedToken(token=token, info=info)


@auth.delete("/tokens/{token_id}")
def revoke_token(token_id: int, users: UsersService = Depends(acting_users),
                 user: User = CURRENT_USER) -> ApiToken:
    """Revoke one of your tokens."""
    try:
        return users.revoke_token(user.id, token_id)
    except LookupError as error:
        raise refuse(error) from error


@admin.get("")
def list_users(users: UsersService = Depends(users_service)) -> list[User]:
    """Everyone, by username."""
    return users.list()


@admin.post("", status_code=201)
def create_user(body: NewUser, users: UsersService = Depends(acting_users)) -> User:
    """Add a user. There is no public sign-up: admins add everyone."""
    try:
        return users.create(body.username, body.password, body.role)
    except ValueError as error:
        raise refuse(error) from error


@admin.patch("/{user_id}")
def update_user(user_id: int, body: UserChange, users: UsersService = Depends(acting_users)) -> User:
    """Change someone's role or deactivate them (which signs them out everywhere)."""
    try:
        return users.update(user_id, role=body.role, active=body.active)
    except (ValueError, LookupError) as error:
        raise refuse(error) from error


@admin.post("/{user_id}/password", status_code=204)
def reset_password(user_id: int, body: PasswordReset, users: UsersService = Depends(acting_users)) -> None:
    """Set someone's password: signs them out everywhere and lifts a lockout."""
    try:
        users.set_password(user_id, body.password)
    except (ValueError, LookupError) as error:
        raise refuse(error) from error
