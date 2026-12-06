"""Admin login: users with hashed passwords and a signed session cookie.

One shared login per business, kept in the database. The super admin (who can open every business) is not in the
database: its username and password hash come from the environment (SUPER_ADMIN_USERNAME, SUPER_ADMIN_PASSWORD_HASH),
so it works on whichever database is in use. Make a hash with: python -m core.cli hash-password
"""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time

from core.db import now

COOKIE = "vyapo_admin"
SESSION_TTL = 30 * 24 * 3600
ROLES = ("admin", "sales")   # database users; the super admin lives in the environment
ENV_USER_ID = "env"
_SCRYPT = dict(n=2 ** 14, r=8, p=1, dklen=32)
_DUMMY_HASH = None


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **_SCRYPT)
        return hmac.compare_digest(got, bytes.fromhex(digest))
    except (ValueError, TypeError):
        return False


def env_super_admin() -> dict | None:
    """The super admin from the environment, shaped like a user row, or None when it is not configured."""
    username = os.getenv("SUPER_ADMIN_USERNAME", "").strip()
    pw_hash = os.getenv("SUPER_ADMIN_PASSWORD_HASH", "").strip()
    if not username or not pw_hash:
        return None
    return {"user_id": ENV_USER_ID, "biz_id": None, "username": username, "password_hash": pw_hash, "role": "super_admin"}


def is_super_admin_name(username: str) -> bool:
    sup = env_super_admin()
    return sup is not None and sup["username"].lower() == username.strip().lower()


def authenticate(conn, username: str, password: str):
    """The user for a correct username and password, else None. The super admin name is never looked up in the database."""
    if is_super_admin_name(username):
        user = env_super_admin()
    else:
        user = find_user(conn, username)
        if user is not None and user["role"] == "super_admin":   # an old database row: not a way in any more
            user = None
    if user is None:
        verify_unknown_user(password)
        return None
    return user if verify_password(password, user["password_hash"]) else None


def verify_unknown_user(password: str) -> None:
    """Spend the same time as a real check so a missing username is not detectable by timing."""
    global _DUMMY_HASH
    _DUMMY_HASH = _DUMMY_HASH or hash_password("dummy")
    verify_password(password, _DUMMY_HASH)


def create_user(conn: sqlite3.Connection, username: str, password: str, role: str, biz_id: str | None) -> None:
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    username = username.strip()
    if not username:
        raise ValueError("username is required")
    if is_super_admin_name(username):
        raise ValueError("that username is reserved")
    with conn:
        conn.execute(
            "INSERT INTO users (biz_id, username, password_hash, role, created_at) VALUES (?,?,?,?,?)",
            (biz_id, username, hash_password(password), role, now()),
        )


def find_user(conn: sqlite3.Connection, username: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE lower(username) = lower(?)", (username.strip(),)).fetchone()


# session token: base64(payload).signature, signed with SESSION_SECRET
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _fingerprint(user: sqlite3.Row) -> str:
    # Changing the password invalidates old sessions.
    return hashlib.sha256(user["password_hash"].encode()).hexdigest()[:16]


def make_token(secret: str, user: sqlite3.Row) -> str:
    payload = _b64(json.dumps({"uid": user["user_id"], "pf": _fingerprint(user), "exp": int(time.time()) + SESSION_TTL}).encode())
    sig = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(secret: str, token: str, conn: sqlite3.Connection) -> sqlite3.Row | None:
    """Return the user for a valid, unexpired token, else None."""
    if not secret or not token or "." not in token:
        return None
    try:
        payload, sig = token.split(".", 1)
        expected = _b64(hmac.new(secret.encode(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(_unb64(payload))
        if int(data["exp"]) < time.time():
            return None
        if data["uid"] == ENV_USER_ID:
            user = env_super_admin()
        else:
            user = conn.execute("SELECT * FROM users WHERE user_id = ?", (data["uid"],)).fetchone()
            if user is not None and user["role"] == "super_admin":
                user = None
        if user is None or not hmac.compare_digest(data["pf"], _fingerprint(user)):
            return None
        return user
    except (ValueError, KeyError, TypeError):
        return None


class LoginLimiter:
    """Slow down password guessing: 5 failures per username and address in 5 minutes."""
    def __init__(self, max_fails: int = 5, window: int = 300):
        self.max_fails, self.window, self.fails = max_fails, window, {}

    def _recent(self, key):
        cutoff = time.time() - self.window
        self.fails[key] = [t for t in self.fails.get(key, []) if t > cutoff]
        return self.fails[key]

    def blocked(self, key) -> bool:
        return len(self._recent(key)) >= self.max_fails

    def record_failure(self, key) -> None:
        self._recent(key).append(time.time())

    def clear(self, key) -> None:
        self.fails.pop(key, None)
