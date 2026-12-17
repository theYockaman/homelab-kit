# email

Sends one email over SMTP with the standard library: `build()` makes a plain-text message with an optional HTML
part, `send()` hands it to the server in `[notifications.email]` (STARTTLS by default, `ssl` or `none`), logging in
when `username` is set. It raises on any failure; the caller decides about retries.

## Folder contents

- [__init__.py](__init__.py) - `build` and `send`.

Tests never send: they replace `smtplib.SMTP` with a fake (see `packages/homelab_kit/tests/test_notifications.py`).
