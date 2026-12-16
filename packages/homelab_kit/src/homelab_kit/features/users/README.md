# users

Who may use the app: users with a role, sign-in sessions, personal API tokens, and the FastAPI dependencies every
protected route uses. The first admin is made in the browser by the [setup wizard](../setup/README.md) (or with
`homelab_kit users create-admin` on a headless server). Admins add everyone else, unless setup opened sign-up to all.

## Folder contents

- [models.py](models.py) - The `users`, `sessions`, `api_tokens` and `login_failures` tables (migration `0002`).
- [passwords.py](passwords.py) - Password hashing with the standard library's scrypt (`hash_password`,
  `verify_password`). The cost is stored in each hash, so it can rise later.
- [service.py](service.py) - `UsersService` on a `Session`: users, sign-in and the lockout rule, sessions, API
  tokens. Account changes (users added, role and active changes, password resets and changes, tokens made and
  revoked) are audited without any secret. No FastAPI.
- [auth.py](auth.py) - `CURRENT_USER`, `ADMIN` and `CURRENT_ACTOR` (who, for an audited service) for routes,
  `acting_users`, and the cookie and `X-Requested-With` rule.
- [routes.py](routes.py) - `/api/auth` (status, sign in and out, sign-up when it's open, your account and tokens) and
  `/api/users` (admins).

## Protect a route

```python
from homelab_kit.features.users.auth import ADMIN, CURRENT_USER
from homelab_kit.features.users.service import User

router = APIRouter(prefix="/api/things", tags=["things"], dependencies=[CURRENT_USER])  # any signed-in user

@router.delete("/{thing_id}", dependencies=[ADMIN])         # admins only
def remove(thing_id: int, user: User = CURRENT_USER): ...   # the user, when the route needs it
```

Every router needs one of them: nothing is open by default except `/livez`, `/api/auth/status`, sign-in, sign-up
(only when open), the setup wizard (only until an admin exists, and only with the setup code) and the web UI. The web UI's `ACCESS` in `apps/web/src/shell/router.ts` only decides what pages show; this is the check.

## How callers sign in

| Caller | Sends | Gets it from |
| --- | --- | --- |
| Web UI, desktop app (same origin as the API) | The `homelab_kit_session` cookie: HttpOnly, SameSite=Lax, Secure on https | Signing in |
| Mobile apps (page on another origin) | `Authorization: Bearer ses_...` | Signing in with `bearer: true` |
| `homelab-kit-cli`, scripts | `Authorization: Bearer tok_...` | **Account > API tokens** in the web UI |

- A cookie request that changes something (not GET, HEAD or OPTIONS) must also send `X-Requested-With: homelab_kit`, so
  another site can't use the cookie (CSRF). The web client always sends it. Sign-in needs it too. When the browser
  sends an `Origin`, it must be the app's own address (the same host and port as the request, so plain http at a
  tailnet name works) or one in `cors_origins` / `notifications.public_url`; anything else is 403.
- Tokens are random and stored only as their SHA-256; passwords only as scrypt hashes. A new API token is shown
  once.
- Sessions last `[auth] session_days` (30). Signing out ends that session; changing your password ends your other
  sessions; an admin setting your password or deactivating you ends all of them. Revoking a token or deactivating
  its user stops it at once.

## Rules

- **Roles:** `admin` (everything, plus `/api/users`) and `staff` (everything else). The last active admin can't be
  demoted or deactivated.
- **Passwords:** 8 to 256 characters. `[auth] min_password_length` (or `HOMELAB_KIT_AUTH__MIN_PASSWORD_LENGTH`) raises the 8; it can never go below 8.
- **Lockout:** `[auth] lockout_attempts` (5) wrong passwords for one username within `lockout_minutes` (15) lock that
  username for that long, even with the right password. A wrong username, a wrong password, an inactive user and a
  locked one all get the same `401`. An admin setting the password lifts it.

## From the server

For a headless install (no browser), and for an admin locked out of the web UI:

```sh
uv run homelab_kit users create-admin <you>                   # asks for the password twice; locks the setup wizard
uv run homelab_kit users create <name> [--role admin|staff]
uv run homelab_kit users list
uv run homelab_kit users reset-password <name>                # signs them out everywhere, lifts a lockout (or set-password)
uv run homelab_kit users deactivate <name>
echo "$PASSWORD" | uv run homelab_kit users create-admin <you> --password-stdin   # for scripts
```
