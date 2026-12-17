"""Notifications on a database session. No FastAPI.

``notify`` makes one notification per recipient (what the bell shows) and one delivery per extra channel the
recipient turned on (email, push). The worker's ``notifications.deliver`` job calls ``deliver_due``, which sends
pending deliveries through ``channels.SENDERS`` and retries failures with a growing wait, up to
``[notifications] max_attempts``. A channel this server hasn't set up, or a recipient with no address for it, is
recorded as ``skipped`` with the reason, never retried.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from homelab_kit.core.config import AppConfig, NotificationSettings
from homelab_kit.core.db import utc_now
from homelab_kit.core.logging import get_logger
from homelab_kit.features.instance.service import InstanceSettings
from homelab_kit.features.notifications import channels
from homelab_kit.features.notifications.models import DeliveryRow, NotificationRow, PreferenceRow
from homelab_kit.features.users.models import UserRow
from homelab_kit.integrations.ntfy import TOPIC

log = get_logger("notifications")

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BACKOFF_MINUTES = (1, 5, 15, 60)   # the wait after the 1st, 2nd, 3rd and later failures
BATCH = 50

Status = Literal["pending", "sent", "failed", "skipped"]


class Delivery(BaseModel):
    """How sending on one channel went."""

    channel: str
    status: Status
    attempts: int
    last_error: str | None
    sent_at: str | None


class Notification(BaseModel):
    """A notification as the API shows it, with its deliveries."""

    id: int
    kind: str
    title: str
    body: str
    link: str | None
    created_at: str
    read_at: str | None
    deliveries: list[Delivery] = []


class Preferences(BaseModel):
    """Which channels besides the app a user gets, and where. Email needs an address; push needs a topic."""

    email: bool = False
    email_address: str | None = None
    push: bool = False
    ntfy_topic: str | None = None


def clean(preferences: Preferences) -> Preferences:
    """Checked preferences (blank becomes None), or ValueError."""
    address = (preferences.email_address or "").strip() or None
    topic = (preferences.ntfy_topic or "").strip() or None
    if address and not EMAIL.match(address):
        raise ValueError("that email address doesn't look right")
    if topic and not TOPIC.match(topic):
        raise ValueError("an ntfy topic is 1-64 letters, digits, - or _")
    if preferences.email and not address:
        raise ValueError("email needs an address")
    if preferences.push and not topic:
        raise ValueError("push needs an ntfy topic")
    return Preferences(email=preferences.email, email_address=address, push=preferences.push, ntfy_topic=topic)


def settings_for(session: Session, cfg: AppConfig) -> NotificationSettings:
    """The config's channel settings, with the public URL the setup wizard stored when the config has none."""
    settings = cfg.notifications
    if settings.public_url:
        return settings
    chosen = InstanceSettings(session, cfg).get("notifications.public_url")
    return settings.model_copy(update={"public_url": chosen}) if chosen else settings


class NotificationsService:
    """Make, list, read and deliver notifications."""

    def __init__(self, session: Session, settings: NotificationSettings | None = None):
        """Use the caller's session; ``settings`` say which channels this server can send on."""
        self.session = session
        self.settings = settings or NotificationSettings()

    # Preferences

    def preferences(self, user_id: int) -> Preferences:
        """The user's preferences (all off until they save some)."""
        row = self.session.get(PreferenceRow, user_id)
        return Preferences.model_validate(row, from_attributes=True) if row else Preferences()

    def set_preferences(self, user_id: int, preferences: Preferences) -> Preferences:
        """Save the user's preferences; ValueError when they don't add up."""
        checked = clean(preferences)
        row = self.session.get(PreferenceRow, user_id) or PreferenceRow(user_id=user_id)
        for field, value in checked.model_dump().items():
            setattr(row, field, value)
        self.session.add(row)
        self.session.commit()
        return checked

    # Making them

    def others(self, user_id: int) -> list[int]:
        """Every active user except ``user_id``."""
        query = select(UserRow.id).where(UserRow.active.is_(True), UserRow.id != user_id).order_by(UserRow.id)
        return list(self.session.scalars(query))

    def notify(self, user_ids: list[int], kind: str, title: str, body: str = "",
               link: str | None = None) -> list[int]:
        """A notification for each user, plus a delivery for each channel they turned on. Returns the ids."""
        ids = []
        for user_id in user_ids:
            row = NotificationRow(user_id=user_id, kind=kind, title=title, body=body, link=link)
            self.session.add(row)
            self.session.flush()
            wants = self.preferences(user_id)
            for channel in channels.CHANNELS:
                if not getattr(wants, channel):
                    continue
                delivery = DeliveryRow(notification_id=row.id, channel=channel, status="pending", attempts=0,
                                       next_attempt_at=utc_now())
                if not channels.configured(self.settings, channel):
                    delivery.status, delivery.next_attempt_at = "skipped", None
                    delivery.last_error = f"{channel} isn't set up on this server ([notifications.{channel}])"
                self.session.add(delivery)
            ids.append(row.id)
        self.session.commit()
        log.info("notifications.created", kind=kind, recipients=len(ids))
        return ids

    # Reading them

    def list(self, user_id: int, *, limit: int = 50, unread_only: bool = False) -> list[Notification]:
        """The user's notifications, newest first, each with its deliveries."""
        query = select(NotificationRow).where(NotificationRow.user_id == user_id)
        if unread_only:
            query = query.where(NotificationRow.read_at.is_(None))
        rows = list(self.session.scalars(query.order_by(NotificationRow.id.desc()).limit(max(1, min(limit, 200)))))
        sent = self.session.scalars(select(DeliveryRow).where(DeliveryRow.notification_id.in_([r.id for r in rows]))
                                    .order_by(DeliveryRow.id))
        by_notification: dict[int, list[Delivery]] = {}
        for delivery in sent:
            by_notification.setdefault(delivery.notification_id, []).append(
                Delivery.model_validate(delivery, from_attributes=True))
        return [Notification.model_validate(row, from_attributes=True).model_copy(
            update={"deliveries": by_notification.get(row.id, [])}) for row in rows]

    def unread(self, user_id: int) -> int:
        """How many of the user's notifications are unread."""
        return self.session.scalar(select(func.count()).select_from(NotificationRow).where(
            NotificationRow.user_id == user_id, NotificationRow.read_at.is_(None))) or 0

    def mark_read(self, user_id: int, notification_id: int) -> None:
        """Mark one of the user's notifications read; LookupError when it isn't theirs."""
        row = self.session.get(NotificationRow, notification_id)
        if row is None or row.user_id != user_id:
            raise LookupError("No such notification")
        if row.read_at is None:
            row.read_at = utc_now()
            self.session.commit()

    def mark_all_read(self, user_id: int) -> int:
        """Mark all the user's notifications read; returns how many changed."""
        result = self.session.execute(update(NotificationRow).where(
            NotificationRow.user_id == user_id, NotificationRow.read_at.is_(None)).values(read_at=utc_now()))
        self.session.commit()
        return result.rowcount or 0

    # Delivering them

    def deliver_due(self, limit: int = BATCH) -> dict[str, int]:
        """Send every pending delivery whose time has come; returns how many ended sent, failed or retrying."""
        due = list(self.session.scalars(select(DeliveryRow.id).where(
            DeliveryRow.status == "pending", DeliveryRow.next_attempt_at <= utc_now())
            .order_by(DeliveryRow.id).limit(limit)))
        counts = {"sent": 0, "failed": 0, "retrying": 0, "skipped": 0}
        for delivery_id in due:
            counts[self.deliver(delivery_id)] += 1
        return counts

    def deliver(self, delivery_id: int) -> str:
        """Try one delivery now; returns "sent", "retrying", "failed" or "skipped"."""
        delivery = self.session.get(DeliveryRow, delivery_id)
        if delivery is None or delivery.status != "pending":
            return "skipped"
        notification = self.session.get(NotificationRow, delivery.notification_id)
        user = self.session.get(UserRow, notification.user_id) if notification else None
        wants = self.preferences(user.id) if user else Preferences()
        to = wants.email_address if delivery.channel == "email" else wants.ntfy_topic
        reason = None
        if not (notification and user and user.active):
            reason = "the user is gone or deactivated"
        elif not getattr(wants, delivery.channel) or not to:
            reason = f"{user.username} turned {delivery.channel} off"
        elif not channels.configured(self.settings, delivery.channel):
            reason = f"{delivery.channel} isn't set up on this server ([notifications.{delivery.channel}])"
        if reason:
            delivery.status, delivery.next_attempt_at, delivery.last_error = "skipped", None, reason
            self.session.commit()
            return "skipped"

        url = None
        if notification.link and self.settings.public_url:
            url = self.settings.public_url.rstrip("/") + "/" + notification.link.lstrip("/")
        out = channels.Outgoing(delivery.channel, to, notification.title, notification.body, url)
        delivery.attempts += 1
        try:
            channels.SENDERS[delivery.channel](self.settings, out)
        except Exception as exc:  # noqa: BLE001 - any failure of an outside service is retried
            delivery.last_error = f"{type(exc).__name__}: {exc}"[:500]
            if delivery.attempts >= self.settings.max_attempts:
                delivery.status, delivery.next_attempt_at = "failed", None
                outcome = "failed"
            else:
                wait = BACKOFF_MINUTES[min(delivery.attempts, len(BACKOFF_MINUTES)) - 1]
                delivery.next_attempt_at = utc_now(timedelta(minutes=wait))
                outcome = "retrying"
            log.warning("notifications.delivery_failed", channel=delivery.channel, delivery=delivery.id,
                        attempts=delivery.attempts, outcome=outcome, error=delivery.last_error)
        else:
            delivery.status, delivery.next_attempt_at, delivery.sent_at = "sent", None, utc_now()
            delivery.last_error = None
            outcome = "sent"
        self.session.commit()
        return outcome
