# users

Who may use the app: users with a role, sign-in sessions, personal API tokens, and the FastAPI dependencies every
protected route uses. There is no public sign-up: the first admin comes from the server's command line, and admins
add everyone else.

## Folder contents

- [models.py](models.py) - The `users`, `sessions`, `api_tokens` and `login_failures` tables (migration `0002`).
- [passwords.py](passwords.py) - Password hashing with the standard library's scrypt (`hash_password`,
  `verify_password`). The cost is stored in each hash, so it can rise later.
- [service.py](service.py) - `UsersService` on a `Session`: users, sign-in and the lockout rule, sessions, API
  tokens. Account changes (users added, role and active changes, password resets and changes, tokens made and
  revoked) are audited without any secret. No FastAPI.
- [auth.py](auth.py) - `CURRENT_USER`, `ADMIN` and `CURRENT_ACTOR` (who, for an audited service) for routes,
  `acting_users`, the cookie and `X-Requested-With` rule, and
  `check_exposure` (the API won't listen beyond loopback until an active admin exists).
- [routes.py](routes.py) - `/api/auth` (sign in and out, your account and tokens) and `/api/users` (admins).

## Protect a route

```python
from homelab_kit.features.users.auth import ADMIN, CURRENT_USER
from homelab_kit.features.users.service import User

router = APIRouter(prefix="/api/things", tags=["things"], dependencies=[CURRENT_USER])  # any signed-in user

@router.delete("/{thing_id}", dependencies=[ADMIN])         # admins only
def remove(thing_id: int, user: User = CURRENT_USER): ...   # the user, when the route needs it
```

Every router needs one of them: nothing is open by default except `/livez`, `/api/auth/status`, sign-in and the
web UI. The web UI's `ACCESS` in `apps/web/src/shell/router.ts` only decides what pages show; this is the check.

## How callers sign in

| Caller | Sends | Gets it from |
| --- | --- | --- |
| Web UI, desktop app (same origin as the API) | The `homelab_kit_session` cookie: HttpOnly, SameSite=Lax, Secure on https | Signing in |
| Mobile apps (page on another origin) | `Authorization: Bearer ses_...` | Signing in with `bearer: true` |
| `homelab-kit-cli`, scripts | `Authorization: Bearer tok_...` | **Account > API tokens** in the web UI |

- A cookie request that changes something (not GET, HEAD or OPTIONS) must also send `X-Requested-With: homelab_kit`, so
  another site can't use the cookie (CSRF). The web client always sends it. Sign-in needs it too.
- Tokens are random and stored only as their SHA-256; passwords only as scrypt hashes. A new API token is shown
  once.
- Sessions last `[auth] session_days` (30). Signing out ends that session; changing your password ends your other
  sessions; an admin setting your password or deactivating you ends all of them. Revoking a token or deactivating
  its user stops it at once.

## Rules

- **Roles:** `admin` (everything, plus `/api/users`) and `staff` (everything else). The last active admin can't be
  demoted or deactivated.
- **Passwords:** 12 to 256 characters.
- **Lockout:** `[auth] lockout_attempts` (5) wrong passwords for one username within `lockout_minutes` (15) lock that
  username for that long, even with the right password. A wrong username, a wrong password, an inactive user and a
  locked one all get the same `401`. An admin setting the password lifts it.

## From the server

For the first admin, and for an admin locked out of the web UI:

```sh
uv run homelab_kit users create-admin <you>                   # asks for the password twice
uv run homelab_kit users create <name> [--role admin|staff]
uv run homelab_kit users list
uv run homelab_kit users set-password <name>                  # signs them out everywhere and lifts a lockout
uv run homelab_kit users deactivate <name>
echo "$PASSWORD" | uv run homelab_kit users create-admin <you> --password-stdin   # for scripts
```
