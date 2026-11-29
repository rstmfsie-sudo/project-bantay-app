"""Authentication for the browser and mobile interface: Argon2id passwords, sessions, roles, rate limiting.

WHAT THIS IS AND IS NOT
    It is a login for a research prototype on a trusted local network. It is NOT hardening for the public
    internet, and the app never puts itself there: the server binds 127.0.0.1 unless the researcher turns
    LAN access on, and nothing here opens a firewall port or configures a router.

    A working login form is not security. The honest list of what is and is not covered lives in
    `summary()`, is shown in the interface, and includes the parts that are deliberately absent.

PASSWORDS
    Stored only as an Argon2id hash, the variant the brief asks for, with the library's own defaults; the
    algorithm, its parameters and the salt all live inside the hash string, so a stored hash stays verifiable
    if the parameters change later. A password is never written to the database in clear, never logged, never
    put in a URL, and never returned by an endpoint.

    The first password comes from BANTAY_INITIAL_ADMIN_PASSWORD, falling back to the brief's bootstrap value.
    It is a BOOTSTRAP: `must_change` is set on that account and every route except the password change and
    logout refuses to serve until it has been changed.

SESSIONS
    A session is a random 256-bit token kept server-side; the cookie carries nothing but the token, so a
    client cannot forge a role. Cookies are HttpOnly and SameSite=Lax, and Secure once the researcher serves
    over HTTPS. Sessions expire, idle out, and are dropped on logout and on a password change.

WHAT IS DELIBERATELY NOT HERE
    No password reset by email (there is no mail path and no verified address), no account lockout that a
    stranger could use to lock the researcher out of their own vehicle monitor, and no second factor.
"""
from __future__ import annotations

import hmac
import logging
import os
import secrets
import threading
import time

log = logging.getLogger("bantay.auth")

ADMIN, MONITOR = "ADMINISTRATOR", "MONITORING USER"
ROLES = (ADMIN, MONITOR)
# Everything that changes hardware, calibration, thresholds or accounts needs ADMIN. A MONITORING USER may
# watch, and nothing else: the brief's rule that an unauthorised user cannot change critical settings.
WRITE_ROLES = (ADMIN,)

# The brief's bootstrap password. It is a DEFAULT TO BE CHANGED, not a secret: it is in the public brief, in
# .env.example and here, and the app forces it to be replaced at first login.
BOOTSTRAP_PASSWORD = "RSTMF123"
ENV_INITIAL = "BANTAY_INITIAL_ADMIN_PASSWORD"

MIN_PASSWORD_LEN = 8
TOKEN_BYTES = 32

try:                                                  # pragma: no cover - depends on the environment
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
    from argon2.low_level import Type
    _HASHER = PasswordHasher(type=Type.ID)            # Argon2id, the variant the brief asks for
    ALGORITHM = "argon2id"
    _ARGON_ERRORS = (VerifyMismatchError, VerificationError, InvalidHashError)
except Exception:                                     # pragma: no cover
    _HASHER = None
    ALGORITHM = "scrypt"
    _ARGON_ERRORS = ()


def hash_password(password: str) -> str:
    """Hash a password for storage. Argon2id where the library is present, stdlib scrypt otherwise.

    The brief says to prefer Argon2id "when supported". The fallback exists so a build without the wheel
    still stores a proper memory-hard hash instead of refusing to run or, worse, storing something weaker.
    The stored string names its own algorithm, so both kinds verify side by side.
    """
    if not password:
        raise ValueError("A password is required")
    if _HASHER is not None:
        return _HASHER.hash(password)
    import hashlib
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 15, r=8, p=1, dklen=32)
    return "$scrypt$32768$8$1$%s$%s" % (salt.hex(), dk.hex())


def verify_password(stored: str, password: str) -> bool:
    """Constant-time check of a password against a stored hash. False for anything malformed."""
    if not stored or not password:
        return False
    if stored.startswith("$scrypt$"):
        import hashlib
        try:
            _, _tag, n, r, p, salt_hex, dk_hex = stored.split("$")
            dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex),
                                n=int(n), r=int(r), p=int(p), dklen=len(dk_hex) // 2)
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(dk.hex(), dk_hex)
    if _HASHER is None:
        return False
    try:
        return bool(_HASHER.verify(stored, password))
    except _ARGON_ERRORS:
        return False
    except Exception:                                 # never let a malformed hash raise into a request
        return False


def password_problem(password: str) -> str | None:
    """Why a new password is unacceptable, or None. Deliberately mild: a length floor and no reuse of the
    bootstrap value. A research prototype does not need a composition policy nobody can remember."""
    if not password or len(password) < MIN_PASSWORD_LEN:
        return f"The password must be at least {MIN_PASSWORD_LEN} characters"
    if password == BOOTSTRAP_PASSWORD or password == os.environ.get(ENV_INITIAL):
        return "That is the bootstrap password. Choose a different one."
    return None


class RateLimiter:
    """Per-key sliding window, to make guessing slow without locking anybody out permanently.

    A lockout that a stranger could trigger would let them take the researcher's own vehicle monitor away
    from them, so attempts expire on their own and a correct password clears the window immediately.
    """

    def __init__(self, limit: int = 8, window_s: float = 300.0):
        self.limit, self.window_s = limit, window_s
        self._hits: dict[str, list] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list:
        hits = [t for t in self._hits.get(key, []) if now - t < self.window_s]
        self._hits[key] = hits
        return hits

    def check(self, key: str, now: float | None = None) -> tuple[bool, float]:
        """(allowed, seconds_to_wait). Does not record an attempt."""
        now = time.time() if now is None else now
        with self._lock:
            hits = self._prune(key, now)
            if len(hits) < self.limit:
                return True, 0.0
            return False, max(0.0, self.window_s - (now - hits[0]))

    def record_failure(self, key: str, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._prune(key, now).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


class Sessions:
    """Server-side sessions. The cookie carries only an opaque token, so a client cannot forge a role."""

    def __init__(self, ttl_s: float = 12 * 3600, idle_s: float = 2 * 3600):
        self.ttl_s, self.idle_s = ttl_s, idle_s
        self._by_token: dict[str, dict] = {}
        self._lock = threading.Lock()

    def create(self, username: str, role: str, now: float | None = None) -> str:
        now = time.time() if now is None else now
        token = secrets.token_urlsafe(TOKEN_BYTES)
        with self._lock:
            self._by_token[token] = {"username": username, "role": role, "created": now, "seen": now,
                                     # a per-session CSRF token, sent in a header rather than a cookie
                                     "csrf": secrets.token_urlsafe(16)}
        return token

    def get(self, token: str | None, now: float | None = None) -> dict | None:
        """The session, refreshing its idle timer, or None if it is missing or expired."""
        if not token:
            return None
        now = time.time() if now is None else now
        with self._lock:
            s = self._by_token.get(token)
            if s is None:
                return None
            if now - s["created"] > self.ttl_s or now - s["seen"] > self.idle_s:
                self._by_token.pop(token, None)
                return None
            s["seen"] = now
            return dict(s)

    def drop(self, token: str | None) -> bool:
        with self._lock:
            return self._by_token.pop(token, None) is not None if token else False

    def drop_user(self, username: str) -> int:
        """Every session of one account, used when its password changes."""
        with self._lock:
            gone = [t for t, s in self._by_token.items() if s["username"] == username]
            for t in gone:
                self._by_token.pop(t, None)
            return len(gone)

    def purge(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self._lock:
            gone = [t for t, s in self._by_token.items()
                    if now - s["created"] > self.ttl_s or now - s["seen"] > self.idle_s]
            for t in gone:
                self._by_token.pop(t, None)
            return len(gone)

    def count(self) -> int:
        return len(self._by_token)


def initial_password() -> tuple[str, str]:
    """(password, where it came from) for the very first account."""
    env = os.environ.get(ENV_INITIAL)
    if env:
        return env, ENV_INITIAL
    return BOOTSTRAP_PASSWORD, "the brief's bootstrap default"


def summary(cfg: dict, users: int, sessions: int, must_change: bool) -> dict:
    """What the app may honestly say about its own security. The gaps are listed, not implied."""
    lan = bool(cfg.get("web_lan_enabled"))
    https = bool(cfg.get("web_https"))
    return {
        "algorithm": ALGORITHM,
        "argon2id": ALGORITHM == "argon2id",
        "roles": list(ROLES),
        "users": users,
        "sessions": sessions,
        "must_change_password": must_change,
        "lan_enabled": lan,
        "bind": "0.0.0.0 (this computer and the local network)" if lan else "127.0.0.1 (this computer only)",
        "cookie": "HttpOnly, SameSite=Lax" + (", Secure" if https else ", not Secure (plain HTTP)"),
        "covered": [
            "passwords stored only as an Argon2id hash" if ALGORITHM == "argon2id"
            else "passwords stored only as a stdlib scrypt hash (argon2-cffi not installed)",
            "the first password must be changed before anything else can be used",
            "sessions are server-side; the cookie carries only an opaque token",
            "sessions expire, idle out, and are dropped on logout and on a password change",
            "login attempts are rate limited per account and per client address",
            "a MONITORING USER cannot change hardware, calibration, thresholds or accounts",
            "the WebSocket requires the same session as the rest of the app",
            "a CSRF token is required on state-changing requests from a browser",
        ],
        "not_covered": [
            "HTTPS is not configured, so on a LAN the password and the session cookie travel in clear"
            if not https else "the certificate is the researcher's own, not a trusted authority's",
            "no password reset: there is no mail path and no verified address",
            "no second factor",
            "no account lockout, deliberately: a stranger could otherwise lock the researcher out",
            "anyone already on the local network can reach the login page while LAN access is on",
            "this has had no independent security review",
        ],
        "note": ("A working login form is not security. This is a login for a research prototype on a "
                 "trusted local network; the app never exposes itself to the internet, and it does not "
                 "open firewall ports or configure a router."),
    }
