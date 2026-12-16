"""Extra wizard steps that features add: integrations such as an API key for an outside service.

A feature adds steps by having a ``setup_steps.py`` with a list ``STEPS``; nothing central changes:

    # features/movies/setup_steps.py
    from homelab_kit.features.setup.steps import SetupStep, StepError, StepField

    def check_tmdb(values: dict) -> dict:
        if not tmdb_key_works(values["api_key"]):
            raise StepError("TMDB didn't accept that key", field="api_key")
        return values

    STEPS = [SetupStep(
        id="tmdb", title="TMDB", description="Film data and posters come from TMDB.",
        fields=(StepField(name="api_key", label="TMDB API key", kind="password", required=True),),
        validate=check_tmdb)]

Each step has:

- a **schema**: its ``fields``, which the web UI draws as a form (text, password, url, email, number, select,
  checkbox or textarea). ``component`` names a custom web renderer instead (see ``apps/web/src/setup/steps.ts``).
- a **validator**: the built-in checks (required, kind, options, length), then ``validate(values)``, which returns
  the cleaned values or raises ``StepError``. The wizard checks each step as you leave it, and the server checks
  every step again when setup finishes.
- an **apply**: what happens to the values when setup finishes, in the same transaction as the first admin.
  Without one, each value is stored as instance setting ``<step id>.<field>`` (read it with
  ``InstanceSettings(session, cfg).values("<step id>")``).

Steps are optional by default (the wizard offers Skip); ``optional=False`` makes the wizard require them.
Secret values (``kind="password"`` or ``secret=True``) are never sent back to the browser.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from homelab_kit.core.config import AppConfig
from homelab_kit.features.instance.service import InstanceSettings

FieldKind = Literal["text", "password", "url", "email", "number", "select", "checkbox", "textarea"]
STEP_ID = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
RESERVED_IDS = frozenset({"welcome", "admin", "basics", "integrations", "done", "code"})
MAX_VALUE = 2000


class StepError(ValueError):
    """A step's values are wrong: ``field`` names the field when it's one of them."""

    def __init__(self, message: str, field: str | None = None):
        """Say what is wrong, and with which field."""
        super().__init__(message)
        self.field = field


class Option(BaseModel):
    """One choice of a ``select`` field."""

    value: str
    label: str


class StepField(BaseModel):
    """One input of a step, as the web UI draws it."""

    name: str
    label: str
    kind: FieldKind = "text"
    required: bool = False
    help: str = ""
    placeholder: str = ""
    options: list[Option] = []
    default: str | bool | None = None
    secret: bool = False

    @property
    def hidden(self) -> bool:
        """Whether the value is a secret that never goes back to the browser."""
        return self.secret or self.kind == "password"


Validator = Callable[[dict[str, Any]], dict[str, Any]]
Applier = Callable[[Session, AppConfig, dict[str, Any]], None]


@dataclass(frozen=True)
class SetupStep:
    """A wizard step a feature adds. See the module docstring."""

    id: str
    title: str
    description: str = ""
    fields: tuple[StepField, ...] = ()
    validate: Validator | None = None
    apply: Applier | None = None
    optional: bool = True
    component: str | None = None
    order: int = 100
    extra: dict[str, Any] = field(default_factory=dict)  # anything the custom component needs, sent as-is

    def schema(self) -> dict[str, Any]:
        """What the web UI needs to draw the step (never a stored value)."""
        return {"id": self.id, "title": self.title, "description": self.description, "optional": self.optional,
                "component": self.component, "extra": self.extra,
                "fields": [f.model_dump(exclude={"secret"}) | {"secret": f.hidden} for f in self.fields]}

    def check(self, values: dict[str, Any]) -> dict[str, Any]:
        """The cleaned values, or StepError for the first problem."""
        clean = check_fields(self.fields, values)
        return self.validate(clean) if self.validate else clean

    def store(self, session: Session, cfg: AppConfig, values: dict[str, Any]) -> None:
        """Apply checked values when setup finishes (the caller commits)."""
        if self.apply:
            self.apply(session, cfg, values)
            return
        settings = InstanceSettings(session, cfg)
        for name, value in values.items():
            settings.set(f"{self.id}.{name}", value)


def blank(value: Any) -> bool:
    """Whether a value counts as not filled in."""
    return value is None or (isinstance(value, str) and not value.strip())


def check_value(spec: StepField, value: Any) -> Any:
    """One field's value, cleaned for its kind, or StepError."""
    if spec.kind == "checkbox":
        if not isinstance(value, bool):
            raise StepError(f"{spec.label}: choose yes or no", spec.name)
        return value
    if spec.kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise StepError(f"{spec.label}: enter a number", spec.name) from None
        return int(number) if number.is_integer() else number
    if not isinstance(value, str):
        raise StepError(f"{spec.label}: enter text", spec.name)
    text = value if spec.kind in {"password", "textarea"} else value.strip()
    if len(text) > MAX_VALUE:
        raise StepError(f"{spec.label}: at most {MAX_VALUE} characters", spec.name)
    if spec.kind == "url" and not re.match(r"^https?://[^\s/]+", text):
        raise StepError(f"{spec.label}: enter a web address starting with http:// or https://", spec.name)
    if spec.kind == "email" and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text):
        raise StepError(f"{spec.label}: enter an email address", spec.name)
    if spec.kind == "select" and text not in {option.value for option in spec.options}:
        raise StepError(f"{spec.label}: pick one of the choices", spec.name)
    return text


def check_fields(fields: tuple[StepField, ...], values: dict[str, Any]) -> dict[str, Any]:
    """Every declared field's cleaned value (unknown ones dropped), or StepError for the first problem."""
    clean: dict[str, Any] = {}
    for spec in fields:
        value = values.get(spec.name, spec.default)
        if blank(value):
            if spec.required:
                raise StepError(f"{spec.label} is required", spec.name)
            continue
        clean[spec.name] = check_value(spec, value)
    return clean


def discover() -> list[SetupStep]:
    """Every feature's steps, in ``order`` then id. ValueError on a bad or repeated id."""
    from homelab_kit.features import feature_modules

    found: list[SetupStep] = []
    for module in feature_modules("setup_steps"):
        found.extend(module.STEPS)
    return checked(found)


def checked(steps: list[SetupStep]) -> list[SetupStep]:
    """``steps`` sorted, after checking every id is well formed and used once."""
    seen: set[str] = set()
    for step in steps:
        if not STEP_ID.match(step.id) or step.id in RESERVED_IDS:
            raise ValueError(f"setup step id {step.id!r} must be lowercase letters, digits and hyphens, "
                             f"and not one of {sorted(RESERVED_IDS)}")
        if step.id in seen:
            raise ValueError(f"two setup steps share the id {step.id!r}")
        seen.add(step.id)
    return sorted(steps, key=lambda step: (step.order, step.id))
