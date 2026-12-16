"""The setup wizard's API under ``/api/setup``. The wizard itself is the web UI's ``/setup`` page (served like any
other page), the address the install scripts print.

Open to anyone (nobody can sign in yet), so every write is guarded:

- the one-time setup code from the server's console (``code.py``), checked on every write;
- rate limits per client address on every write and on wrong codes, plus one on wrong codes from everywhere;
- ``X-Requested-With: homelab_kit``, as for any browser write;
- the lock: once setup is finished every write answers 409, and ``GET`` says only ``{"needed": false}``.

The code is never in a response. Neither is any value a step stores. After ``homelab_kit setup reset --keep-data`` the
old accounts the new admin can take over are listed only once the code is right (``POST /api/setup/code``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from homelab_kit.core.lifecycle import App
from homelab_kit.core.ratelimit import RateLimit
from homelab_kit.core.web import DATABASE, client_key, current_app
from homelab_kit.features.instance.service import SIGNUP_MODES, Basics, InstanceSettings
from homelab_kit.features.setup import code
from homelab_kit.features.setup.service import AdminIn, Problem, SetupDone, SetupService, Takeover
from homelab_kit.features.setup.steps import SetupStep, discover
from homelab_kit.features.users.auth import require_browser_header
from homelab_kit.features.users.routes import LoginOut, start_session
from homelab_kit.features.users.service import FLOOR_PASSWORD, UsersService

api = APIRouter(prefix="/api/setup", tags=["setup"])
routers = [api]

WINDOW = 15 * 60
REQUESTS = RateLimit(limit=60, window=WINDOW)       # any write, per client address
WRONG_CODES = RateLimit(limit=10, window=WINDOW)    # wrong codes, per client address
WRONG_ANYWHERE = RateLimit(limit=50, window=WINDOW)  # wrong codes from every address together
EVERYWHERE = "*"


class Field(BaseModel):
    """A field of a step, as the wizard draws it."""

    name: str
    label: str
    kind: str
    required: bool
    help: str
    placeholder: str
    options: list[dict[str, str]]
    default: str | bool | None
    secret: bool


class Step(BaseModel):
    """A step a feature added (see ``steps.py``)."""

    id: str
    title: str
    description: str
    optional: bool
    component: str | None
    extra: dict[str, Any]
    fields: list[Field]


class SetupInfo(BaseModel):
    """What the wizard needs to draw itself. When setup is done, only ``needed: false``."""

    needed: bool
    min_password: int | None = None
    defaults: Basics | None = None
    signup_modes: list[str] | None = None
    steps: list[Step] | None = None


class CodeIn(BaseModel):
    """The setup code, as typed."""

    code: str


class CodeOk(BaseModel):
    """The code is right. ``takeover``: old accounts the new admin can become (empty on a new install)."""

    takeover: list[Takeover]


class StepCheck(BaseModel):
    """One step's values to check, with the setup code."""

    code: str
    values: dict[str, Any] = {}


class StepResult(BaseModel):
    """Whether a step's values are fine; when not, the message and the field it's about."""

    ok: bool
    message: str = ""
    field: str | None = None


class SetupIn(BaseModel):
    """Everything the wizard collected. ``steps`` maps a step id to its values, or null when skipped."""

    code: str
    admin: AdminIn
    basics: Basics
    steps: dict[str, dict[str, Any] | None] = {}


def setup_steps() -> list[SetupStep]:
    """The steps features add (a dependency, so tests can swap them)."""
    return discover()


def guard(request: Request, session: Session, app: App, given: str) -> None:
    """Every write's checks, in order: rate limit, browser header, the lock, then the code. Raises HTTPException."""
    key = client_key(request)
    wait = REQUESTS.take(key)
    if wait:
        raise too_many(wait)
    require_browser_header(request)
    done = HTTPException(status_code=409, detail="Setup is already done: sign in instead")
    if not SetupService(session, app.cfg).needed():
        raise done
    wait = max(WRONG_CODES.blocked(key), WRONG_ANYWHERE.blocked(EVERYWHERE))
    if wait:
        raise too_many(wait)
    if not code.matches(app.cfg, given):
        # Another request may have finished setup (and removed the code) since the check above.
        session.rollback()
        if not SetupService(session, app.cfg).needed():
            raise done
        WRONG_CODES.hit(key)
        WRONG_ANYWHERE.hit(EVERYWHERE)
        raise HTTPException(status_code=403, detail="That setup code is wrong. Copy it from the server's log or "
                                                    f"from {code.FILE_NAME} in its data folder")


def too_many(wait: int) -> HTTPException:
    """429 with how long to wait."""
    return HTTPException(status_code=429, detail=f"Too many tries: wait {wait} seconds and try again",
                         headers={"Retry-After": str(wait)})


@api.get("", response_model_exclude_none=True)
def info(session: Session = DATABASE, app: App = Depends(current_app),
         steps: list[SetupStep] = Depends(setup_steps)) -> SetupInfo:
    """Whether setup is needed and, while it is, the steps and defaults the wizard draws."""
    if not SetupService(session, app.cfg).needed():
        return SetupInfo(needed=False)
    return SetupInfo(needed=True, min_password=max(app.cfg.auth.min_password_length, FLOOR_PASSWORD),
                     defaults=InstanceSettings(session, app.cfg).basics(), signup_modes=list(SIGNUP_MODES),
                     steps=[Step.model_validate(step.schema()) for step in steps])


@api.post("/code")
def check_code(body: CodeIn, request: Request, session: Session = DATABASE, app: App = Depends(current_app)) -> CodeOk:
    """Check the setup code before the wizard goes on (403 when wrong), and list the accounts it can take over."""
    guard(request, session, app, body.code)
    return CodeOk(takeover=SetupService(session, app.cfg).takeover_options())


@api.post("/steps/{step_id}")
def check_step(step_id: str, body: StepCheck, request: Request, session: Session = DATABASE,
               app: App = Depends(current_app), steps: list[SetupStep] = Depends(setup_steps)) -> StepResult:
    """Check one step's values as the wizard leaves it: ``admin``, ``basics`` or a feature's step."""
    guard(request, session, app, body.code)
    service = SetupService(session, app.cfg)
    try:
        if step_id == "admin":
            service.check_admin(AdminIn.model_validate(body.values))
        elif step_id == "basics":
            service.check_basics(Basics.model_validate(body.values))
        else:
            step = next((step for step in steps if step.id == step_id), None)
            if step is None:
                raise HTTPException(status_code=404, detail=f"No setup step called {step_id!r}")
            service.check_step(step, body.values)
    except Problem as problem:
        return StepResult(ok=False, message=problem.message, field=problem.field)
    except ValueError as error:  # pydantic's ValidationError: a value of the wrong type
        return StepResult(ok=False, message=str(error).splitlines()[0])
    return StepResult(ok=True)


@api.post("", status_code=201)
def finish(body: SetupIn, request: Request, response: Response, session: Session = DATABASE,
           app: App = Depends(current_app), steps: list[SetupStep] = Depends(setup_steps)) -> LoginOut:
    """Finish setup: make the first admin, store the basics and the steps, lock the wizard, and sign the admin in.
    409 when setup is done (including a claim that lost a race), 422 when a value is wrong (nothing is kept)."""
    guard(request, session, app, body.code)
    try:
        user = SetupService(session, app.cfg).claim(body.admin, body.basics, steps, body.steps)
    except SetupDone:
        raise HTTPException(status_code=409, detail="Setup is already done: sign in instead") from None
    except Problem as problem:
        raise HTTPException(status_code=422, detail=problem.message) from None
    return start_session(user, UsersService(session, app.cfg.auth), request, response, app)

