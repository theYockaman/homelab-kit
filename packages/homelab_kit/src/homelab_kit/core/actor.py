"""Who is doing something: a signed-in user (through the web UI, an app or a token) or the system (a command or
a job). Services that change data take one, so the audit log can say who did it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    """``name`` is the username (or "system"); ``via`` says how: "web", "app", "token tok_ab12cd34", "cli",
    "job notes.count"."""

    user_id: int | None
    name: str
    via: str

    @classmethod
    def system(cls, via: str) -> Actor:
        """The app itself, from a command (``via="cli"``) or a job (``via="job <kind>"``)."""
        return cls(user_id=None, name="system", via=via)
