"""Your notifications under ``/api/notifications``: list, unread count, mark read, and channel preferences."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from homelab_kit.core.lifecycle import App
from homelab_kit.core.web import DATABASE, current_app
from homelab_kit.features.notifications.service import (
    Notification,
    NotificationsService,
    Preferences,
    settings_for,
)
from homelab_kit.features.users.auth import CURRENT_USER
from homelab_kit.features.users.service import User

router = APIRouter(prefix="/api/notifications", tags=["notifications"], dependencies=[CURRENT_USER])


class Count(BaseModel):
    """A number of notifications."""

    count: int


class Channels(BaseModel):
    """Which channels this server can send on, so the Account page can say so."""

    email: bool
    push: bool


class PreferencesOut(Preferences):
    """Your preferences, and what the server has set up."""

    available: Channels


def service(session: Session = DATABASE, app: App = Depends(current_app)) -> NotificationsService:
    """A NotificationsService on this request's session, with the app's channel settings."""
    return NotificationsService(session, settings_for(session, app.cfg))


def with_available(preferences: Preferences, notifications: NotificationsService) -> PreferencesOut:
    """Preferences plus which channels are set up."""
    settings = notifications.settings
    available = Channels(email=settings.email.configured, push=settings.push.configured)
    return PreferencesOut(**preferences.model_dump(), available=available)


@router.get("")
def list_notifications(limit: int = 50, unread: bool = False, user: User = CURRENT_USER,
                       notifications: NotificationsService = Depends(service)) -> list[Notification]:
    """Your newest notifications, with how each delivery went."""
    return notifications.list(user.id, limit=limit, unread_only=unread)


@router.get("/unread")
def unread(user: User = CURRENT_USER, notifications: NotificationsService = Depends(service)) -> Count:
    """How many are unread (the bell's number)."""
    return Count(count=notifications.unread(user.id))


@router.post("/read-all")
def read_all(user: User = CURRENT_USER, notifications: NotificationsService = Depends(service)) -> Count:
    """Mark everything read; returns how many changed."""
    return Count(count=notifications.mark_all_read(user.id))


@router.post("/{notification_id}/read", status_code=204)
def read(notification_id: int, user: User = CURRENT_USER,
         notifications: NotificationsService = Depends(service)) -> None:
    """Mark one read."""
    try:
        notifications.mark_read(user.id, notification_id)
    except LookupError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/preferences")
def get_preferences(user: User = CURRENT_USER,
                    notifications: NotificationsService = Depends(service)) -> PreferencesOut:
    """Your channel preferences, and which channels this server has set up."""
    return with_available(notifications.preferences(user.id), notifications)


@router.put("/preferences")
def put_preferences(body: Preferences, user: User = CURRENT_USER,
                    notifications: NotificationsService = Depends(service)) -> PreferencesOut:
    """Save your channel preferences."""
    try:
        return with_available(notifications.set_preferences(user.id, body), notifications)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
