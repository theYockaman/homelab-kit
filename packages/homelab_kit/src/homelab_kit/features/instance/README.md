# instance

Settings an admin chose for this install, kept in the database: the app's name, its time zone and who can join
(set in the setup wizard), and the values integration steps store.

## Folder contents

- [models.py](models.py) - The `instance_settings` table: a JSON value per dotted key (migration `0005`).
- [service.py](service.py) - `InstanceSettings(session, cfg)`: `get`, `set`, `values(prefix)`, and `basics()` /
  `set_basics()` for `app_name`, `timezone` and `signup_mode`. A setting never chosen falls back to the config
  (`app_name`, `timezone`) or `invite`. No FastAPI.

## Sign-up modes

| `signup_mode` | Means |
| --- | --- |
| `open` | Anyone who can reach the app makes their own staff account (`POST /api/auth/signup`, 10 per address per hour) |
| `invite` (default) | People join when an admin adds them on the Users page |
| `off` | No sign-up and no invitations: only admins make accounts |

The template has no invitation links, so `invite` and `off` both refuse self sign-up today; an app that adds
invitations checks for `invite`.
