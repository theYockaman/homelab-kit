"""First-run setup, on a database session. No FastAPI.

Setup is needed while no active admin exists and setup was never finished. Finishing it (``claim``) makes the first
admin, stores the app's basics and every step's values, and writes the single ``setup_state`` row, all in one
transaction. The row's fixed primary key is the lock: of two claims at the same moment only one can insert it, and
once it exists setup stays locked for good, even if the admins change later. ``homelab_kit users create-admin`` locks it
the same way (``finish``).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from homelab_kit.core.actor import Actor
from homelab_kit.core.config import AppConfig
from homelab_kit.core.logging import get_logger
from homelab_kit.features.instance.service import Basics, InstanceSettings, check_basics
from homelab_kit.features.setup import code
from homelab_kit.features.setup.models import SetupStateRow
from homelab_kit.features.setup.steps import SetupStep, StepError
from homelab_kit.features.users.service import User, UsersService, check_password, check_username

log = get_logger("setup")

# One claim at a time in this process; the setup_state row guards across processes.
CLAIM_LOCK = threading.Lock()


class SetupDone(Exception):
    """Setup has been finished: the wizard is locked."""


class AdminIn(BaseModel):
    """The first admin's account."""

    username: str
    password: str


@dataclass
class Problem(Exception):
    """A value the wizard sent is wrong: ``step`` and ``field`` say where."""

    step: str
    message: str
    field: str | None = None

    def __str__(self) -> str:
        """The message as the API shows it."""
        return self.message


class SetupService:
    """Whether setup is needed, and finishing it."""

    def __init__(self, session: Session, cfg: AppConfig):
        """Use the caller's session and the app's settings."""
        self.session = session
        self.cfg = cfg

    def finished(self) -> bool:
        """Whether setup was ever finished (the wizard is locked for good)."""
        return self.session.scalar(select(SetupStateRow.id)) is not None

    def needed(self) -> bool:
        """Whether the wizard is open: never finished, and no active admin (one made another way counts)."""
        if self.finished():
            return False
        return UsersService(self.session, self.cfg.auth).count(role="admin", active_only=True) == 0

    def check_admin(self, admin: AdminIn) -> AdminIn:
        """The account with a clean username and a long enough password, or Problem."""
        try:
            name = check_username(admin.username)
        except ValueError as error:
            raise Problem("admin", str(error).capitalize(), "username") from None
        try:
            check_password(admin.password, self.cfg.auth.min_password_length)
        except ValueError as error:
            raise Problem("admin", str(error).capitalize(), "password") from None
        return AdminIn(username=name, password=admin.password)

    def check_basics(self, basics: Basics) -> Basics:
        """Clean basics, or Problem."""
        try:
            return check_basics(basics)
        except ValueError as error:
            raise Problem("basics", str(error).capitalize()) from None

    def check_step(self, step: SetupStep, values: dict[str, Any]) -> dict[str, Any]:
        """A step's cleaned values, or Problem."""
        try:
            return step.check(values)
        except StepError as error:
            raise Problem(step.id, f"{step.title}: {error}", error.field) from None

    def check_steps(self, steps: list[SetupStep], sent: dict[str, dict[str, Any] | None]) -> dict[str, dict]:
        """Every step's cleaned values, skipped optional ones left out, or Problem."""
        known = {step.id for step in steps}
        unknown = sorted(set(sent) - known)
        if unknown:
            raise Problem(unknown[0], f"No setup step called {unknown[0]!r}")
        clean: dict[str, dict[str, Any]] = {}
        for step in steps:
            values = sent.get(step.id)
            if values is None:
                if not step.optional:
                    raise Problem(step.id, f"{step.title} is required")
                continue
            clean[step.id] = self.check_step(step, values)
        return clean

    def claim(self, admin: AdminIn, basics: Basics, steps: list[SetupStep],
              sent: dict[str, dict[str, Any] | None]) -> User:
        """Finish setup: make the first admin and store everything, at most once ever.

        Raises SetupDone when setup is already finished (or another claim wins the race), and Problem when a value
        is wrong (nothing is stored then). The setup code is deleted on success."""
        with CLAIM_LOCK:
            if not self.needed():
                raise SetupDone
            account = self.check_admin(admin)
            clean_basics = self.check_basics(basics)
            values = self.check_steps(steps, sent)
            try:
                self.session.add(SetupStateRow(id=1, via="web", admin=account.username))
                self.session.flush()  # a concurrent claim in another process collides here
                InstanceSettings(self.session, self.cfg).set_basics(clean_basics)
                for step in steps:
                    if step.id in values:
                        step.store(self.session, self.cfg, values[step.id])
                users = UsersService(self.session, self.cfg.auth, Actor.system("setup"))
                user = users.create(account.username, account.password, "admin")  # commits everything
            except (IntegrityError, OperationalError):
                self.session.rollback()
                if self.finished():
                    raise SetupDone from None
                raise
            except Exception:
                self.session.rollback()
                raise
        code.clear(self.cfg)
        log.info("setup.finished", admin=user.username, steps=sorted(values))
        return user

    def finish(self, via: str, admin: str = "") -> None:
        """Lock the wizard because an admin was made another way (``homelab_kit users create-admin``)."""
        if not self.finished():
            self.session.add(SetupStateRow(id=1, via=via, admin=admin))
            try:
                self.session.commit()
            except IntegrityError:
                self.session.rollback()
        code.clear(self.cfg)


def prepare(session: Session, cfg: AppConfig) -> str | None:
    """At API startup: when setup is needed, make (or keep) the code, print it, and return it; otherwise delete
    any old code and return None."""
    if not SetupService(session, cfg).needed():
        code.clear(cfg)
        return None
    current = code.ensure(cfg)
    code.announce(cfg, current)
    log.warning("setup.waiting", code_file=str(code.code_file(cfg)))  # the code itself stays out of the log file
    return current
