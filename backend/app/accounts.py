"""Accounts: password hashing, session tokens, the admin pass and limits on guessing.

Pure functions and two small classes, so they can be tested without the server.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import ipaddress
import secrets
import threading
import time

# scrypt from the standard library, so the server needs no extra packages.
# 2**15 takes about a quarter of a second on a small machine: fine for the rare
# login, too slow for a guessing loop. Tests lower it.
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024

SESSION_SECONDS = 90 * 24 * 60 * 60  # a phone app should not ask for the password every month
MIN_PASSWORD = 8
MAX_PASSWORD = 200
MAX_EMAIL = 200
MAX_NAME = 60

# Wrong passwords for one email beyond this many in the window block logins until it ends.
LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60

EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(Exception):
    """A sign-up or login the rules do not allow. The message is shown to the person."""


def clean_email(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AccountError("Your email is missing.")
    email = value.strip().lower()
    if len(email) > MAX_EMAIL or not EMAIL_SHAPE.match(email):
        raise AccountError("That does not look like an email address.")
    return email


def clean_password(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise AccountError("Your password is missing.")
    if len(value) < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    if len(value) > MAX_PASSWORD:
        raise AccountError(f"Use a password of at most {MAX_PASSWORD} characters.")
    return value


def clean_name(value: object) -> str:
    if not isinstance(value, str):
        raise AccountError("Your name is missing.")
    name = " ".join(value.split())
    if not name:
        raise AccountError("Your name is missing.")
    if len(name) > MAX_NAME:
        raise AccountError(f"Use a name of at most {MAX_NAME} characters.")
    return name


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# One hash holds about 32 MB while it runs. A small server has room for only a few,
# so a crowd of logins waits its turn instead of using up the memory.
HASH_SLOTS = 3
HASH_WAIT_SECONDS = 4.0
_hashing = threading.BoundedSemaphore(HASH_SLOTS)


class Busy(Exception):
    """Too many passwords are being checked at this moment. The person should try again shortly."""


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, length: int) -> bytes:
    if not _hashing.acquire(timeout=HASH_WAIT_SECONDS):
        raise Busy
    try:
        return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=length)
    finally:
        _hashing.release()


def hash_password(password: str) -> str:
    """A self-describing hash, so the cost can be raised later without a migration."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P, 32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored or not isinstance(password, str) or len(password) > MAX_PASSWORD:
        return False  # no real password is longer, so an over-long one is not worth hashing
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p), len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def session_key(token: str) -> str:
    """What the database keeps: a token's hash, so a leaked table does not log anyone in."""
    return hashlib.sha256(token.encode()).hexdigest()


class LoginBrake:
    """Remembers recent wrong passwords per email and says how long a login must wait."""

    def __init__(self) -> None:
        self._failures: dict[str, list[float]] = {}

    def _recent(self, email: str, now: float) -> list[float]:
        since = now - LOGIN_WINDOW_SECONDS
        recent = [moment for moment in self._failures.get(email, []) if moment > since]
        if recent:
            self._failures[email] = recent
        else:
            self._failures.pop(email, None)
        return recent

    def wait(self, email: str, now: float | None = None) -> int:
        """Seconds until a login for this email may be tried, or 0 when it may be tried now."""
        now = time.time() if now is None else now
        recent = self._recent(email, now)
        if len(recent) < LOGIN_ATTEMPTS:
            return 0
        return max(1, int(recent[0] + LOGIN_WINDOW_SECONDS - now))

    def failed(self, email: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        self._failures.setdefault(email, []).append(now)
        if len(self._failures) > 10_000:  # forget emails that have gone quiet, so the table cannot grow for ever
            since = now - LOGIN_WINDOW_SECONDS
            self._failures = {key: times for key, times in self._failures.items() if times and times[-1] > since}

    def succeeded(self, email: str) -> None:
        self._failures.pop(email, None)


# ---------------------------------------------------------------- the site's admin

ADMIN_SESSION_SECONDS = 12 * 60 * 60
MIN_ADMIN_PASSWORD = 12  # a shorter admin password switches the admin page off rather than leave it weak


def _admin_key(password: str) -> bytes:
    return hashlib.sha256(b"exam-app-admin:" + password.encode()).digest()


def _admin_mark(password: str, expires: int) -> str:
    return hmac.new(_admin_key(password), str(expires).encode(), hashlib.sha256).hexdigest()


def admin_token(password: str, now: float | None = None) -> str:
    """A signed pass for the admin's browser. Nothing is stored: the pass carries its own
    expiry, signed with a key made from the admin password, so changing the password ends it."""
    expires = int((time.time() if now is None else now) + ADMIN_SESSION_SECONDS)
    return f"{expires}.{_admin_mark(password, expires)}"


def admin_token_valid(token: object, password: str, now: float | None = None) -> bool:
    if not isinstance(token, str) or not password:
        return False
    try:
        expires_text, mark = token.split(".")
        expires = int(expires_text)
    except ValueError:
        return False
    if expires <= (time.time() if now is None else now):
        return False
    return hmac.compare_digest(mark, _admin_mark(password, expires))


def network_address(value: object) -> str:
    """An internet address in the form the limits count by, or "" if the text is not an address.

    One home or phone on IPv6 owns a whole /64 block and can change address within it at
    will, so an IPv6 address is counted by its block.
    """
    if not isinstance(value, str):
        return ""
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return ""
    if address.version == 6:
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((int(address) >> 64 << 64, 64)).network_address) + "/64"
    return str(address)


class Throttle:
    """Allows at most `limit` things per key in any stretch of `window` seconds."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._times: dict[str, list[float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        """True, and the thing is counted, if the key still has room. False if it has had its share."""
        now = time.time() if now is None else now
        recent = [moment for moment in self._times.get(key, []) if moment > now - self.window]
        if len(recent) >= self.limit:
            self._times[key] = recent
            return False
        recent.append(now)
        self._times[key] = recent
        if len(self._times) > 10_000:  # forget keys that have gone quiet, so the table cannot grow for ever
            self._times = {k: v for k, v in self._times.items() if v and v[-1] > now - self.window}
        return True
