"""What a setup task is: typed parameters, the steps for each action, and a status check.

A task never runs commands itself. ``steps(action, params, facts)`` returns the idempotent steps
(``homelab_kit.remote.steps``) and the run executes them, so every task gets dry runs, logs and re-runs for free.
"""

from __future__ import annotations

import shlex
from collections.abc import Sequence
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, SecretStr

from homelab_kit.remote.facts import Facts
from homelab_kit.remote.steps import Context, Step


class NoParams(BaseModel):
    """A task with nothing to fill in."""

    model_config = ConfigDict(extra="forbid")


class Port(BaseModel):
    """A port the installed app listens on."""

    port: int
    protocol: str = "tcp"
    what: str = ""


class TaskStatus(BaseModel):
    """What a task's status check found on a host."""

    installed: bool
    running: bool | None = None
    version: str | None = None
    detail: str = ""


Status = TaskStatus


class Action(BaseModel):
    """One thing a task can do (install, uninstall, back up...)."""

    id: str
    title: str
    params: dict[str, Any]          # JSON schema of the parameters
    changes: bool = True            # False for read-only actions
    can_delete_data: bool = False   # offers a "Delete data" box


class Task:
    """Subclass, set the class attributes, and implement ``steps`` (and ``status`` if it can be checked)."""

    id: ClassVar[str]
    title: ClassVar[str]
    group: ClassVar[str]                     # Media, Files, Network, System
    summary: ClassVar[str]
    ports: ClassVar[Sequence[Port]] = ()
    install_params: ClassVar[type[BaseModel]] = NoParams
    uninstall_params: ClassVar[type[BaseModel]] = NoParams
    extra_actions: ClassVar[dict[str, tuple[str, type[BaseModel]]]] = {}   # id -> (title, params)
    can_uninstall: ClassVar[bool] = True
    deletes_data_on_uninstall: ClassVar[bool] = False
    notes: ClassVar[str] = ""                # shown under the summary: caveats, what isn't verified

    def actions(self) -> list[Action]:
        """Every action this task offers, with its parameter schema."""
        found = [Action(id="install", title="Install", params=schema(self.install_params))]
        if self.can_uninstall:
            found.append(Action(id="uninstall", title="Uninstall", params=schema(self.uninstall_params),
                                can_delete_data=self.deletes_data_on_uninstall))
        for action_id, (title, params) in self.extra_actions.items():
            found.append(Action(id=action_id, title=title, params=schema(params)))
        return found

    def params_model(self, action: str) -> type[BaseModel]:
        """The parameter model for ``action``."""
        if action == "install":
            return self.install_params
        if action == "uninstall" and self.can_uninstall:
            return self.uninstall_params
        if action in self.extra_actions:
            return self.extra_actions[action][1]
        raise KeyError(f"{self.title} has no {action!r} action")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        """The steps for ``action``."""
        raise NotImplementedError

    async def status(self, ctx: Context) -> Status | None:
        """Whether it's installed and running; None when there's nothing to check."""
        return None


def schema(model: type[BaseModel]) -> dict[str, Any]:
    """A parameter model's JSON schema, flattened for the web form: ``$ref`` inlined, optional fields shown as
    their plain type, and secret fields marked ``"secret": true`` with a password input."""
    data = model.model_json_schema()
    defs = data.pop("$defs", {})

    def flat(node: Any) -> Any:
        if isinstance(node, list):
            return [flat(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = dict(defs[node["$ref"].rsplit("/", 1)[-1]])
            target.pop("title", None)
            merged = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
            return flat(merged)
        options = node.get("anyOf")
        if isinstance(options, list):
            kept = [option for option in options if option != {"type": "null"}]
            if len(kept) == 1:
                rest = {k: v for k, v in node.items() if k != "anyOf"}
                if rest.get("default", 0) is None:
                    rest.pop("default")
                return flat({**kept[0], **rest})
        result = {key: flat(value) for key, value in node.items()}
        if result.get("format") == "password":
            result["secret"] = True
            result.pop("writeOnly", None)
            result["x-ui"] = {**result.get("x-ui", {}), "widget": "password", "autoComplete": "new-password"}
        return result

    return flat(data)


def secret(value: SecretStr | None) -> str:
    """The plain value of a secret parameter ("" when not given)."""
    return value.get_secret_value() if value else ""


def secrets_in(params: BaseModel) -> list[str]:
    """Every secret value in ``params`` (to hide from the log), including inside lists of objects."""
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, SecretStr):
            found.append(value.get_secret_value())
        elif isinstance(value, BaseModel):
            for name in type(value).model_fields:
                walk(getattr(value, name))
        elif isinstance(value, list | tuple):
            for item in value:
                walk(item)

    walk(params)
    return [value for value in found if value]


def public_params(params: BaseModel) -> dict[str, Any]:
    """``params`` as JSON with every secret replaced by ``"***"`` (what the run record keeps)."""
    return params.model_dump(mode="json")   # pydantic already dumps SecretStr as "**********"


async def service_status(ctx: Context, unit: str, package: str | None = None, path: str | None = None,
                         version_command: str | None = None) -> Status:
    """A status from a systemd unit and either a package or a file that shows it's installed."""
    if package:
        state = await ctx.read(f"dpkg-query -W -f='${{Status}} ${{Version}}' {shlex.quote(package)} 2>/dev/null",
                               sudo=False)
        installed = "install ok installed" in state
        version = state.split()[-1] if installed else None
    else:
        installed = await ctx.test(f"test -e {shlex.quote(path or '')}", sudo=False)
        version = None
    if installed and version_command:
        version = (await ctx.read(version_command, sudo=False)).strip().splitlines()[0:1]
        version = version[0] if version else None
    running = None
    if installed:
        running = await ctx.test(f"systemctl is-active --quiet {shlex.quote(unit)}", sudo=False)
    return Status(installed=installed, running=running, version=version)
