"""Notifications: making them, reading them, delivering by email and push with retries, and the two integrations.

Nothing is sent: the test plugin's ``outbox`` replaces the senders, and the integration tests fake ``smtplib`` and
``urlopen``.
"""

from __future__ import annotations

import base64
from email.message import EmailMessage
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from homelab_kit.core.config import EmailSettings, NotificationSettings, PushSettings, load_config
from homelab_kit.core.lifecycle import App
from homelab_kit.features.notifications.models import DeliveryRow
from homelab_kit.features.notifications.service import NotificationsService, Preferences
from homelab_kit.features.users.service import UsersService
from homelab_kit.integrations import email, ntfy
from homelab_kit.testing import Outbox

PASSWORD = "correct horse battery"
SET_UP = NotificationSettings(
    public_url="https://homelab-kit.example.com/",
    email=EmailSettings(host="smtp.example.com", from_address="Homelab Kit <app@example.com>"),
    push=PushSettings(server="https://ntfy.example.com"),
)


@pytest.fixture
def people(session: Session) -> dict[str, int]:
    """Three users: ada (admin), sam and kim (staff)."""
    users = UsersService(session)
    return {name: users.create(name, PASSWORD, role).id
            for name, role in (("ada", "admin"), ("sam", "staff"), ("kim", "staff"))}


@pytest.fixture
def notices(session: Session) -> NotificationsService:
    """A NotificationsService with email and push set up."""
    return NotificationsService(session, SET_UP)


def due_now(session: Session) -> None:
    """Make every pending retry due."""
    session.execute(update(DeliveryRow).where(DeliveryRow.status == "pending")
                    .values(next_attempt_at="2000-01-01T00:00:00Z"))
    session.commit()


def test_preferences_are_checked(notices: NotificationsService, people: dict[str, int]) -> None:
    """Off by default; email needs an address and push a topic; bad ones are refused; blanks become None."""
    sam = people["sam"]
    assert notices.preferences(sam) == Preferences()
    for bad in (Preferences(email=True), Preferences(push=True), Preferences(email_address="not-an-address"),
                Preferences(ntfy_topic="has spaces"), Preferences(ntfy_topic="x" * 65)):
        with pytest.raises(ValueError):
            notices.set_preferences(sam, bad)
    saved = notices.set_preferences(sam, Preferences(email=True, email_address=" sam@example.com ", ntfy_topic=" "))
    assert saved == Preferences(email=True, email_address="sam@example.com", push=False, ntfy_topic=None)
    assert notices.preferences(sam) == saved


def test_notify_fans_out_to_others_and_their_channels(notices: NotificationsService,
                                                       people: dict[str, int], outbox: Outbox) -> None:
    """Everyone but the author gets one; a delivery per channel they turned on; nothing is sent until delivered."""
    notices.set_preferences(people["sam"], Preferences(email=True, email_address="sam@example.com",
                                                       push=True, ntfy_topic="sam-private-topic"))
    assert notices.others(people["ada"]) == [people["sam"], people["kim"]]
    notices.notify(notices.others(people["ada"]), "note.added", "ada added a note", "Groceries", link="#/notes/7")
    assert notices.unread(people["sam"]) == notices.unread(people["kim"]) == 1
    assert notices.unread(people["ada"]) == 0
    sam = notices.list(people["sam"])[0]
    assert (sam.title, sam.body, sam.link) == ("ada added a note", "Groceries", "#/notes/7")
    assert [(d.channel, d.status) for d in sam.deliveries] == [("email", "pending"), ("push", "pending")]
    assert notices.list(people["kim"])[0].deliveries == []  # in-app only
    assert outbox.sent == []

    assert notices.deliver_due() == {"sent": 2, "failed": 0, "retrying": 0, "skipped": 0}
    by_channel = {out.channel: out for out in outbox.sent}
    assert by_channel["email"].to == "sam@example.com" and by_channel["push"].to == "sam-private-topic"
    assert by_channel["email"].url == "https://homelab-kit.example.com/#/notes/7"
    assert {d.status for d in notices.list(people["sam"])[0].deliveries} == {"sent"}
    assert notices.deliver_due() == {"sent": 0, "failed": 0, "retrying": 0, "skipped": 0}


def test_failures_retry_then_give_up(session: Session, people: dict[str, int], outbox: Outbox) -> None:
    """A failed send waits and retries; after max_attempts it is failed for good, with the error kept."""
    notices = NotificationsService(session, SET_UP.model_copy(update={"max_attempts": 3}))
    notices.set_preferences(people["sam"], Preferences(email=True, email_address="sam@example.com"))
    notices.notify([people["sam"]], "test", "Hello")

    outbox.fail("email", times=2)
    assert notices.deliver_due()["retrying"] == 1
    assert notices.deliver_due()["retrying"] == 0  # not due again yet
    due_now(session)
    assert notices.deliver_due()["retrying"] == 1
    due_now(session)
    assert notices.deliver_due()["sent"] == 1
    delivery = notices.list(people["sam"])[0].deliveries[0]
    assert (delivery.status, delivery.attempts, delivery.last_error) == ("sent", 3, None)

    notices.notify([people["sam"]], "test", "Again")
    outbox.fail("email", times=5)
    for _ in range(3):
        due_now(session)
        notices.deliver_due()
    delivery = notices.list(people["sam"])[0].deliveries[0]
    assert (delivery.status, delivery.attempts) == ("failed", 3)
    assert delivery.last_error == "ConnectionError: fake email failure"
    assert [out.title for out in outbox.sent] == ["Hello"]


def test_skipped_deliveries_say_why(session: Session, people: dict[str, int], outbox: Outbox) -> None:
    """A channel the server hasn't set up, a channel turned off since, and a deactivated user are skipped."""
    email_only = NotificationSettings(email=SET_UP.email)
    notices = NotificationsService(session, email_only)
    for name in ("sam", "kim"):
        notices.set_preferences(people[name], Preferences(email=True, email_address=f"{name}@example.com",
                                                          push=True, ntfy_topic=f"{name}-topic"))
    notices.notify([people["sam"], people["kim"]], "test", "Hi")
    sam = {d.channel: d for d in notices.list(people["sam"])[0].deliveries}
    assert sam["push"].status == "skipped" and "push isn't set up" in (sam["push"].last_error or "")

    notices.set_preferences(people["sam"], Preferences())
    UsersService(session).update(people["kim"], active=False)
    assert notices.deliver_due() == {"sent": 0, "failed": 0, "retrying": 0, "skipped": 2}
    reasons = {d.last_error for name in ("sam", "kim") for d in notices.list(people[name])[0].deliveries}
    assert {"sam turned email off", "the user is gone or deactivated"} <= reasons
    assert outbox.sent == []


def test_reading_marks_and_counts(notices: NotificationsService, people: dict[str, int]) -> None:
    """Mark one read, then all; nobody can mark someone else's; unread_only filters."""
    sam, kim = people["sam"], people["kim"]
    first, second = (notices.notify([sam], "test", title)[0] for title in ("one", "two"))
    kims = notices.notify([kim], "test", "kim's")[0]
    assert [n.title for n in notices.list(sam)] == ["two", "one"]
    notices.mark_read(sam, first)
    assert notices.unread(sam) == 1 and [n.id for n in notices.list(sam, unread_only=True)] == [second]
    with pytest.raises(LookupError):
        notices.mark_read(sam, kims)
    assert notices.mark_all_read(sam) == 1 and notices.unread(sam) == 0
    assert notices.unread(kim) == 1


async def test_the_worker_job_delivers(app: App, outbox: Outbox) -> None:
    """``notifications.deliver`` sends what's due on the app's settings."""
    app.cfg = app.cfg.model_copy(update={"notifications": SET_UP})
    with app.session() as session:
        ada = UsersService(session).create("ada", PASSWORD, "admin").id
        notices = NotificationsService(session, SET_UP)
        notices.set_preferences(ada, Preferences(push=True, ntfy_topic="ada-topic"))
        notices.notify([ada], "test", "From the worker")
    assert await app.jobs.run("notifications.deliver") == {"sent": 1, "failed": 0, "retrying": 0, "skipped": 0}
    assert [(o.channel, o.title) for o in outbox.sent] == [("push", "From the worker")]


def test_secrets_are_masked(tmp_path: Any) -> None:
    """The SMTP password and the ntfy token never show in printed settings."""
    cfg = load_config(tmp_path, use_local=False, notifications={"email": {"password": "smtp-secret"},
                                                                 "push": {"token": "ntfy-secret"}})
    shown = str(cfg.public()) + repr(cfg)
    assert "smtp-secret" not in shown and "ntfy-secret" not in shown
    assert cfg.public()["notifications"]["email"]["password"] == "***"


class FakeSMTP:
    """Stands in for smtplib.SMTP / SMTP_SSL and records what happened."""

    log: list[Any] = []

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        """Record the connection."""
        FakeSMTP.log.append(("connect", type(self).__name__, host, port))

    def __enter__(self) -> FakeSMTP:
        """Open."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close."""

    def starttls(self, context: Any = None) -> None:
        """Record STARTTLS."""
        FakeSMTP.log.append(("starttls",))

    def login(self, user: str, password: str) -> None:
        """Record the login."""
        FakeSMTP.log.append(("login", user))

    def send_message(self, message: EmailMessage) -> None:
        """Record the message."""
        FakeSMTP.log.append(("send", message))


class FakeSMTPSSL(FakeSMTP):
    """The SSL variant."""


def test_email_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    """A text body with an escaped HTML part; STARTTLS and login by default; SSL when asked; refuses unset up."""
    monkeypatch.setattr("smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("smtplib.SMTP_SSL", FakeSMTPSSL)
    FakeSMTP.log = []
    settings = EmailSettings(host="smtp.example.com", username="app", password="pw",
                             from_address="Homelab Kit <app@example.com>")
    message = email.build(settings, "sam@example.com", "Hi <b>", "plain", "<p>&lt;b&gt;</p>")
    email.send(settings, message)
    assert [entry[0] for entry in FakeSMTP.log] == ["connect", "starttls", "login", "send"]
    sent = FakeSMTP.log[-1][1]
    assert sent["To"] == "sam@example.com" and sent["Subject"] == "Hi <b>"
    assert sent.get_body(("plain",)).get_content().strip() == "plain"
    assert "&lt;b&gt;" in sent.get_body(("html",)).get_content()

    FakeSMTP.log = []
    email.send(settings.model_copy(update={"security": "ssl", "port": 465, "username": None}), message)
    assert FakeSMTP.log[0] == ("connect", "FakeSMTPSSL", "smtp.example.com", 465)
    assert [entry[0] for entry in FakeSMTP.log] == ["connect", "send"]
    with pytest.raises(RuntimeError, match="not set up"):
        email.send(EmailSettings(), message)


def test_email_sender_escapes_the_html_part(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real email sender (not the test fake) puts the link in both parts and escapes the HTML one."""
    from homelab_kit.features.notifications import channels

    sent: list[EmailMessage] = []
    monkeypatch.setattr(email, "send", lambda _settings, message: sent.append(message))
    channels.send_email(SET_UP, channels.Outgoing("email", "sam@example.com", "<script>", "a & b",
                                                  "https://homelab-kit.example.com/#/notes/1"))
    assert "Open: https://homelab-kit.example.com/#/notes/1" in sent[0].get_body(("plain",)).get_content()
    page = sent[0].get_body(("html",)).get_content()
    assert "&lt;script&gt;" in page and "a &amp; b" in page and "<script>" not in page


def test_ntfy_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    """POST to <server>/<topic> with the title, click link and token; non-ASCII titles are encoded; bad topics and
    an unset server are refused."""
    seen: list[Any] = []

    class Response:
        """A context manager standing in for the HTTP response."""

        def __enter__(self) -> Response:
            """Open."""
            return self

        def __exit__(self, *exc: object) -> None:
            """Close."""

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: seen.append(req) or Response())
    settings = PushSettings(server="https://ntfy.example.com/", token="tk")
    ntfy.publish(settings, "sam-topic", "Hello", "body", click="https://x.example/#/a")
    request = seen[0]
    assert request.full_url == "https://ntfy.example.com/sam-topic" and request.get_method() == "POST"
    assert request.data == b"body"
    assert request.get_header("Title") == "Hello" and request.get_header("Click") == "https://x.example/#/a"
    assert request.get_header("Authorization") == "Bearer tk"

    encoded = ntfy.request(PushSettings(server="https://ntfy.sh"), "t", "Café ☕", "x").get_header("Title")
    assert encoded == "=?UTF-8?B?" + base64.b64encode("Café ☕".encode()).decode() + "?="
    with pytest.raises(ValueError):
        ntfy.request(settings, "bad topic", "t", "x")
    with pytest.raises(RuntimeError, match="not set up"):
        ntfy.publish(PushSettings(), "t", "t", "x")
