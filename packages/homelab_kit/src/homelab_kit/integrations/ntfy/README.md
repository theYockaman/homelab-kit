# ntfy

Publishes one push message to an [ntfy](https://ntfy.sh) server with the standard library: `POST <server>/<topic>`
with the message as the body and `Title`, `Click` and (when `[notifications.push] token` is set)
`Authorization: Bearer` headers. It raises on any failure; the caller decides about retries.

## Folder contents

- [__init__.py](__init__.py) - `request` (builds it, checks the topic) and `publish` (sends it).

Topics on the public ntfy.sh server can be read by anyone who knows the name: pick a long random one, or run your
own server with access control. Tests never send: they replace `urllib.request.urlopen` with a fake.
