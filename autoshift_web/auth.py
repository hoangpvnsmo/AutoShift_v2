"""Local accounts, hashed passwords and revocable browser sessions."""

from datetime import datetime, timedelta
from hashlib import pbkdf2_hmac, sha256
from hmac import compare_digest
from secrets import token_hex, token_urlsafe
from .store import LOCAL_TZ, now

COOKIE = "autoshift_session"


def password_hash(password):
    if len(password) < 10:
        raise ValueError("Mật khẩu cần ít nhất 10 ký tự.")
    salt = token_hex(16)
    digest = pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000).hex()
    return f"{salt}${digest}"


def password_matches(password, stored):
    salt, expected = stored.split("$", 1)
    actual = pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000).hex()
    return compare_digest(actual, expected)


def public_user(user):
    return {k: user[k] for k in ("id", "username", "name", "role", "employee_id")}


def create_session(store, conn, user_id):
    token, csrf = token_urlsafe(32), token_urlsafe(24)
    expires = (datetime.now(LOCAL_TZ) + timedelta(hours=12)).isoformat(
        timespec="seconds"
    )
    conn.execute("DELETE FROM sessions WHERE expires_at<?", (now(),))
    conn.execute(
        "INSERT INTO sessions VALUES(?,?,?,?)",
        (sha256(token.encode()).hexdigest(), user_id, csrf, expires),
    )
    return token, csrf


def session_user(store, token):
    if not token:
        return None
    with store.connection() as conn:
        return store.one(
            conn,
            "SELECT u.*,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id "
            "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
            (sha256(token.encode()).hexdigest(), now()),
        )
