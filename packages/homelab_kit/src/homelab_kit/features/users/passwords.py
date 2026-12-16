"""Password hashing with the standard library's scrypt.

A hash reads ``scrypt$<log2 N>$<r>$<p>$<salt>$<key>`` (base64), so the cost can rise later and old hashes still
verify. ``COST`` follows OWASP's scrypt recommendation (N=2^17, r=8, p=1: 128 MiB and a fraction of a second per
check). The test plugin (``homelab_kit.testing``) lowers it so suites stay fast.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

COST = (17, 8, 1)  # log2 N, r, p
KEY_BYTES = 32


def scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    """The scrypt key for ``password``, with enough memory allowed for the cost."""
    memory = 128 * r * (2**log_n) * 2 + 2**20
    return hashlib.scrypt(password.encode(), salt=salt, n=2**log_n, r=r, p=p, maxmem=memory, dklen=KEY_BYTES)


def hash_password(password: str) -> str:
    """A new salted hash of ``password`` at the current cost."""
    log_n, r, p = COST
    salt = secrets.token_bytes(16)
    key = scrypt(password, salt, log_n, r, p)
    encode = base64.b64encode
    return f"scrypt${log_n}${r}${p}${encode(salt).decode()}${encode(key).decode()}"


def verify_password(password: str, stored: str) -> bool:
    """Whether ``password`` matches ``stored``, compared in constant time; False for anything malformed."""
    try:
        scheme, log_n, r, p, salt, key = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(key)
        actual = scrypt(password, base64.b64decode(salt), int(log_n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def dummy_hash() -> str:
    """A hash nothing matches, at the current cost: checked for unknown usernames so they take as long as a
    wrong password."""
    log_n, r, p = COST
    zeros = base64.b64encode(bytes(KEY_BYTES)).decode()
    return f"scrypt${log_n}${r}${p}$AAAAAAAAAAAAAAAAAAAAAA==${zeros}"
