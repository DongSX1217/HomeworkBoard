"""Security primitives: password hashing, throttling, CSRF, sessions and client IP.

Kept dependency-free (stdlib + Flask + Werkzeug) so the site stays easy to deploy.
"""
from __future__ import annotations

import hmac
import ipaddress
import math
import re
import secrets
import threading
import time
from functools import wraps
from typing import Any, Iterable
from urllib.parse import unquote, urlsplit

from flask import current_app, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

_HASH_RE = re.compile(r"^(scrypt|pbkdf2):[^\s$]+\$")

# Common weak passwords for the optional 4-16 compatibility policy.  We do not
# block the site's legacy default because user chose compatibility mode; the
# login page nudges users to change it.
_WEAK_PASSWORDS = {
    "0000", "1111", "2222", "3333", "4444", "5555", "6666", "7777", "8888", "9999",
    "1234", "12345", "123456", "1234567", "12345678", "123456789",
    "000000", "111111", "123123", "abcdef", "password", "qwerty", "abc123",
}


def is_password_hash(value: Any) -> bool:
    return isinstance(value, str) and bool(_HASH_RE.match(value))


def hash_password(password: str) -> str:
    """Return a salted, one-way hash (Werkzeug scrypt, PBKDF2 fallback)."""
    try:
        return generate_password_hash(password, method="scrypt")
    except Exception:  # pragma: no cover - OpenSSL without scrypt
        return generate_password_hash(password, method="pbkdf2:sha256:600000")


def verify_password(stored: Any, password: str) -> bool:
    """Verify against a hash (or a legacy plaintext value during migration)."""
    if not isinstance(stored, str) or not stored or not isinstance(password, str):
        return False
    if is_password_hash(stored):
        try:
            return check_password_hash(stored, password)
        except (ValueError, TypeError):
            return False
    # Legacy plaintext entry from an older data/password.json.
    return hmac.compare_digest(stored, password)


def verify_configured_secret(provided: Any, configured: Any) -> bool:
    """Verify a secret from config/env (hash preferred; plaintext tolerated)."""
    if not configured or not isinstance(provided, str) or provided == "":
        return False
    if is_password_hash(configured):
        try:
            return check_password_hash(str(configured), provided)
        except (ValueError, TypeError):
            return False
    return hmac.compare_digest(str(configured), provided)


def validate_new_password(password: Any, min_length: int | None = None, max_length: int | None = None) -> tuple[bool, str]:
    """Compatibility-first password policy: 4-16 printable characters."""
    min_len = min_length or current_app.config.get("PASSWORD_MIN_LENGTH", 4)
    max_len = max_length or current_app.config.get("PASSWORD_MAX_LENGTH", 16)
    if not isinstance(password, str):
        return False, "密码格式不正确"
    password = password.strip()
    if len(password) < min_len or len(password) > max_len:
        return False, f"密码长度必须在{min_len}-{max_len}位之间"
    if any(ord(ch) < 32 for ch in password):
        return False, "密码不能包含控制字符"
    return True, "密码格式正确"


def default_password_hint() -> str:
    """Only reveal the default when it is still the legacy '0000' + hint enabled."""
    try:
        if not current_app.config.get("SHOW_DEFAULT_PASSWORD_HINT", True):
            return "请咨询管理员"
        if current_app.config.get("DEFAULT_STUDENT_PASSWORD", "0000") == "0000":
            return "0000"
    except RuntimeError:
        pass
    return "请咨询管理员"


# ---------------------------------------------------------------------------
# In-memory throttles
# ---------------------------------------------------------------------------


class RateLimiter:
    """Sliding-window request limiter (single-process, thread-safe)."""

    def __init__(self, max_events: int, window_seconds: int, max_keys: int = 20000):
        self.max_events = max(1, int(max_events))
        self.window = max(1, int(window_seconds))
        self.max_keys = max_keys
        self._events: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window
        events = [t for t in self._events.get(key, []) if t > cutoff]
        if events:
            self._events[key] = events
        else:
            self._events.pop(key, None)
        return events

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            events = self._prune(key, now)
            if len(events) >= self.max_events:
                return False
            events.append(now)
            self._events[key] = events
            if len(self._events) > self.max_keys:
                # Drop the oldest keys; only reached under abuse / many distinct IPs.
                for old_key in list(self._events)[: max(1, self.max_keys // 10)]:
                    self._events.pop(old_key, None)
            return True

    def retry_after(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            events = self._prune(key, now)
            if len(events) < self.max_events:
                return 0
            return max(1, math.ceil(events[0] + self.window - now))

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


class FailureThrottle:
    """Lock an account/IP after repeated failures within a window."""

    def __init__(self, max_attempts: int, window_seconds: int, lockout_seconds: int, max_keys: int = 20000):
        self.max_attempts = max(1, int(max_attempts))
        self.window = max(1, int(window_seconds))
        self.lockout = max(1, int(lockout_seconds))
        self.max_keys = max_keys
        self._failures: dict[str, list[float]] = {}
        self._locked: dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> list[float]:
        cutoff = now - self.window
        events = [t for t in self._failures.get(key, []) if t > cutoff]
        if events:
            self._failures[key] = events
        else:
            self._failures.pop(key, None)
        return events

    def retry_after(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            locked_until = self._locked.get(key, 0.0)
            if locked_until > now:
                return max(1, math.ceil(locked_until - now))
            if locked_until:
                self._locked.pop(key, None)
            self._prune(key, now)
            return 0

    def record_failure(self, key: str) -> int:
        """Record a failure; return seconds of lockout if the key is now locked."""
        now = time.monotonic()
        with self._lock:
            locked_until = self._locked.get(key, 0.0)
            if locked_until > now:
                return max(1, math.ceil(locked_until - now))
            events = self._prune(key, now)
            events.append(now)
            self._failures[key] = events
            if len(events) >= self.max_attempts:
                self._failures.pop(key, None)
                self._locked[key] = now + self.lockout
                if len(self._locked) > self.max_keys:
                    for old_key in list(self._locked)[: max(1, self.max_keys // 10)]:
                        self._locked.pop(old_key, None)
                return self.lockout
            if len(self._failures) > self.max_keys:
                for old_key in list(self._failures)[: max(1, self.max_keys // 10)]:
                    self._failures.pop(old_key, None)
            return 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._locked.pop(key, None)

    def remaining(self, key: str) -> int:
        now = time.monotonic()
        with self._lock:
            if self._locked.get(key, 0.0) > now:
                return 0
            return max(0, self.max_attempts - len(self._prune(key, now)))


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------

_CSRF_SESSION_KEY = "_csrf_token"


def get_csrf_token() -> str:
    token = session.get(_CSRF_SESSION_KEY)
    if not isinstance(token, str) or len(token) < 20:
        token = secrets.token_urlsafe(32)
        session[_CSRF_SESSION_KEY] = token
    return token


def rotate_csrf_token() -> str:
    token = secrets.token_urlsafe(32)
    session[_CSRF_SESSION_KEY] = token
    return token


def validate_csrf() -> bool:
    expected = session.get(_CSRF_SESSION_KEY)
    if not isinstance(expected, str) or not expected:
        return False
    provided = (
        request.headers.get("X-CSRF-Token")
        or request.form.get("csrf_token")
        or ""
    )
    if not isinstance(provided, str) or not provided:
        return False
    return hmac.compare_digest(expected, provided)


# ---------------------------------------------------------------------------
# Session / authentication helpers
# ---------------------------------------------------------------------------

_USER_NAME_KEY = "user_name"
_USER_ID_KEY = "user_student_id"


def get_current_user() -> dict[str, str] | None:
    name = session.get(_USER_NAME_KEY)
    student_id = session.get(_USER_ID_KEY)
    if not isinstance(name, str) or not isinstance(student_id, str) or not name or not student_id:
        return None
    return {"name": name, "student_id": student_id}


def login_session(name: str, student_id: str) -> None:
    """Start a fresh authenticated session (prevents session fixation)."""
    old_sid = getattr(session, "sid", None)
    session.clear()
    session[_USER_NAME_KEY] = name
    session[_USER_ID_KEY] = student_id
    session["auth_at"] = int(time.time())
    session.permanent = True
    rotate_csrf_token()
    # Rotate the server-side session id on privilege elevation; the old record
    # is removed by the session interface when the response is saved.
    new_sid = secrets.token_urlsafe(32)
    try:
        session.sid = new_sid
        if old_sid and old_sid != new_sid:
            session.old_sid = old_sid
    except Exception:  # pragma: no cover - cookie-only sessions in custom setups
        pass


def logout_session() -> None:
    """Clear authentication and rotate the server-side session id.

    The old session record is deleted when the response is saved, so a stolen
    copy of a previous cookie can no longer be used after logout.
    """
    old_sid = getattr(session, "sid", None)
    session.clear()
    new_sid = secrets.token_urlsafe(32)
    try:
        session.sid = new_sid
        if old_sid and old_sid != new_sid:
            session.old_sid = old_sid
    except Exception:  # pragma: no cover
        pass


def wants_json_response() -> bool:
    """Heuristic: should an error/redirect be JSON instead of HTML?"""
    path = request.path or ""
    if path.startswith("/api/") or "/api/" in path:
        return True
    if request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    accept = request.accept_mimetypes
    return bool(accept["application/json"] > accept["text/html"])


def is_document_request() -> bool:
    """True for browser top-level navigations (used for login redirects)."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return False
    dest = request.headers.get("Sec-Fetch-Dest", "")
    if dest:
        return dest == "document"
    # Plain ``Accept: */*`` (API clients, CSS/JS fetches without Fetch Metadata)
    # should get a 401 for protected assets instead of an HTML login redirect.
    accept_header = request.headers.get("Accept", "")
    return "text/html" in accept_header.lower()


def safe_next_url(url: Any) -> str | None:
    """Return a validated same-site redirect target, or None."""
    if not isinstance(url, str) or not url:
        return None
    if any(ord(ch) < 32 for ch in url) or "\\" in url:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    decoded = unquote(url)
    if "\\" in decoded or decoded.startswith("//"):
        return None
    if parts.scheme or parts.netloc:
        return None
    if not url.startswith("/") or url.startswith("//"):
        return None
    path = unquote(parts.path or "")
    if path.startswith("/902504/auth") or path.startswith("/902504/logout"):
        return None
    return url


def _redirect_target() -> str:
    target = request.full_path if request.query_string else request.path
    return target if safe_next_url(target) else url_for("fun.index")


def login_required(view):
    """Decorator for JSON/HTML endpoints that need an authenticated session."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            if wants_json_response():
                return (
                    jsonify({"success": False, "error": "未登录或登录已过期，请重新登录。", "code": "login_required"}),
                    401,
                )
            return redirect(url_for("auth.login", next=_redirect_target()))
        return view(*args, **kwargs)

    return wrapped


# ---------------------------------------------------------------------------
# Client IP / IP lists
# ---------------------------------------------------------------------------


def _parse_networks(raw: str | Iterable[str]) -> list[ipaddress._BaseNetwork]:
    if isinstance(raw, str):
        items = [part.strip() for part in raw.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in raw if str(part).strip()]
    networks: list[ipaddress._BaseNetwork] = []
    for item in items:
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            continue
    return networks


def _ip_in_networks(ip: str, networks: Iterable[ipaddress._BaseNetwork]) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in networks)


def ip_in_entries(ip: str, entries: Iterable[Any]) -> bool:
    """Match an IP against a list of plain IPs or CIDR strings."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entry in entries or []:
        if not isinstance(entry, str):
            continue
        entry = entry.strip()
        if not entry:
            continue
        try:
            if "/" in entry:
                if address in ipaddress.ip_network(entry, strict=False):
                    return True
            elif address == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue
    return False


def get_client_ip() -> str:
    """Return the real client IP.

    ``X-Forwarded-For`` is trusted only when the direct peer (``REMOTE_ADDR``)
    is inside the configured ``TRUSTED_PROXIES`` CIDRs.  This prevents clients
    from spoofing IP-based admin/ban/notice checks with a forged header.
    """
    remote = request.remote_addr or "unknown"
    try:
        trusted = _parse_networks(current_app.config.get("TRUSTED_PROXIES", ""))
    except RuntimeError:
        trusted = []
    if trusted and _ip_in_networks(remote, trusted):
        forwarded = request.headers.get("X-Forwarded-For", "")
        chain = [part.strip() for part in forwarded.split(",") if part.strip()]
        for candidate in reversed(chain):
            if not _ip_in_networks(candidate, trusted):
                try:
                    ipaddress.ip_address(candidate)
                except ValueError:
                    continue
                return candidate
        # No usable untrusted entry: fall back to the direct peer.
    return remote


# ---------------------------------------------------------------------------
# Session-scoped elevated access (AI settings)
# ---------------------------------------------------------------------------


def session_mark(key: str, ttl_seconds: int) -> None:
    session[key] = time.time() + max(1, int(ttl_seconds))


def session_valid(key: str) -> bool:
    until = session.get(key)
    if not isinstance(until, (int, float)):
        return False
    if until > time.time():
        return True
    session.pop(key, None)
    return False
