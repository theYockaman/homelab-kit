# notifications

Tell users about something: each notification is made once, shows under **Notifications** in the web UI (with an
unread count in the header), and goes out by email and push to whoever turned those on. The worker sends email
and push, retrying failures, and every delivery keeps its status. The example: adding a note notifies every other
active user (`notes/routes.py`).

## Folder contents

- [models.py](models.py) - The `notifications`, `deliveries` and `notification_preferences` tables (migration
  `0003`).
- [service.py](service.py) - `NotificationsService` on a `Session`: `notify`, `others`, list, unread count, mark read,
  preferences, and `deliver_due` with retries. No FastAPI.
- [channels.py](channels.py) - `SENDERS`: how email (`integrations/email`) and push (`integrations/ntfy`) send one.
- [jobs.py](jobs.py) - `notifications.deliver`, every minute in `content/schedules.toml`.
- [setup_steps.py](setup_steps.py) - The setup wizard's "Notification links" step: the address email and push link
  to, when `[notifications] public_url` isn't set (`settings_for` in `service.py` uses it). The template's example
  of a feature adding a wizard step.
- [routes.py](routes.py) - `/api/notifications` for the signed-in user: list, `unread`, `{id}/read`, `read-all`,
  `preferences` (GET and PUT).

## Notify someone

```python
from homelab_kit.features.notifications.service import NotificationsService

notices = NotificationsService(session, app.cfg.notifications)   # in a route: Depends(routes.service)
notices.notify(notices.others(user.id), "task.assigned", f"{user.username} assigned you a task", task.title,
               link=f"#/tasks/{task.id}")
```

`link` is a web UI hash route; with `[notifications] public_url` set (or the address chosen in the setup wizard),
email and push link to it in full.

## Channels

| Channel | Who gets it | Set up in `[notifications]` | The user sets (Account page) |
| --- | --- | --- | --- |
| In-app | Always | nothing | nothing |
| Email | Users who turn it on | `[notifications.email]`: `host`, `port` (587), `security` (`starttls`, `ssl` or `none`), `username`, `password`, `from_address` | Their address |
| Push | Users who turn it on | `[notifications.push]`: `server` (e.g. `https://ntfy.sh`), `token` (optional) | Their ntfy topic |

The SMTP password and the ntfy token are secrets: put them in `configs/local/homelab_kit.toml` or `HOMELAB_KIT_*` variables
(`HOMELAB_KIT_NOTIFICATIONS__EMAIL__PASSWORD`). `homelab_kit config` masks them. Topics on the public ntfy.sh can be read by
anyone who knows the name, so pick a long random one, or run your own ntfy server with access control.

## Delivery

- `notify` makes a `pending` delivery for each channel a recipient turned on. The worker's
  `notifications.deliver` job sends what's due every minute, so email and push need the worker running
  (`apps/worker`; in Docker it's the `worker` service).
- A failed send waits 1, 5, 15, then 60 minutes between tries, up to `max_attempts` (5), then is `failed`, with
  the last error kept. Each notification lists its deliveries, so the web UI shows `email: failed (...)`.
- A channel the server hasn't set up, a user who has since turned the channel off, and a deactivated user are
  `skipped`, with the reason, and never retried.
- Run one worker: two would send the same delivery twice.

## Tests

Nothing is ever sent from a test: the test plugin (`homelab_kit.testing`) swaps `SENDERS` for fakes that record into the
`outbox` fixture. `outbox.sent` lists what would have gone out, and `outbox.fail("email", times=2)` makes the next
sends fail.
