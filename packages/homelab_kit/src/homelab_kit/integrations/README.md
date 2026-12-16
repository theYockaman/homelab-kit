# integrations

Wrappers around outside programs and services (a CLI tool, a Docker image, a vendor API), one folder each. A
feature calls an integration; an integration never imports a feature. Each raises on failure and leaves retries to
the caller.

## Folder contents

- [email/](email/README.md) - Send an email over SMTP (`smtplib`), plain text with an HTML part.
- [ntfy/](ntfy/README.md) - Publish a push message to an ntfy server (`urllib`).
