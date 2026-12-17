"""The notifications feature's setup wizard step: the address people open the app at, for links in email and push.

It shows how a feature adds a step (``homelab_kit.features.setup.steps``). The value is stored as instance setting
``notifications.public_url`` and used when ``[notifications] public_url`` isn't set in the config.
"""

from __future__ import annotations

from typing import Any

from homelab_kit.features.setup.steps import SetupStep, StepError, StepField


def check(values: dict[str, Any]) -> dict[str, Any]:
    """The address without a trailing slash; StepError when it has a path, query or fragment."""
    url = values.get("public_url")
    if url is None:
        return values
    base = url.rstrip("/")
    if "?" in base or "#" in base or base.count("/") > 2:
        raise StepError("Notification links: use just the address, like https://homelab-kit.example.com",
                        "public_url")
    return {"public_url": base}


STEPS = [
    SetupStep(
        id="notifications",
        title="Notification links",
        description="Email and push notifications link back to the app. Enter the address people open it at, "
                    "or skip this and they get the text without a link.",
        fields=(StepField(name="public_url", label="App address", kind="url", required=True,
                          placeholder="https://homelab-kit.example.com",
                          help="The address in your browser's address bar when you use the app."),),
        validate=check,
        order=50,
    ),
]
