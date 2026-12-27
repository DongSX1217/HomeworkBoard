"""Server-side sessions stored under ``data/sessions/``.

Only an opaque, signed session id is sent to the browser.  User name, student
id, CSRF token and AI-elevation flags stay on the server, and logout / password
changes can invalidate sessions immediately.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any

from flask import Flask, Request, Response
from flask.sessions import SecureCookieSession, SecureCookieSessionInterface, SessionMixin
from itsdangerous import BadSignature

from .storage import atomic_write_text

_SESSION_IDLE_FLOOR_SECONDS = 12 * 3600


class FileSessionInterface(SecureCookieSessionInterface):
    salt = "homeworkboard-server-session"

    def __init__(self, app: Flask):
        self.session_dir = Path(app.config["DATA_DIR"]) / "sessions"
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_expired()

    def _cleanup_expired(self) -> None:
        """Drop expired session files at startup (bounded, best-effort)."""
        now = time.time()
        try:
            paths = list(self.session_dir.glob("*.json"))
        except OSError:
            return
        for path in paths:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                expires_at = float(payload.get("expires_at", 0)) if isinstance(payload, dict) else 0.0
                if expires_at < now:
                    path.unlink()
            except (OSError, ValueError, json.JSONDecodeError):
                continue

    # ------------------------------------------------------------ storage
    def _file_for(self, sid: str) -> Path:
        digest = hashlib.sha256(sid.encode("utf-8")).hexdigest()
        return self.session_dir / f"{digest}.json"

    def _load(self, sid: str) -> dict[str, Any] | None:
        path = self._file_for(sid)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        expires_at = payload.get("expires_at", 0)
        try:
            expired = float(expires_at) < time.time()
        except (TypeError, ValueError):
            expired = True
        if expired:
            self._delete(sid)
            return None
        data = payload.get("data")
        return data if isinstance(data, dict) else None

    def _save(self, sid: str, data: dict[str, Any], expires_at: float) -> None:
        payload = json.dumps({"data": data, "expires_at": expires_at}, ensure_ascii=False)
        atomic_write_text(self._file_for(sid), payload)

    def _delete(self, sid: str) -> None:
        try:
            self._file_for(sid).unlink()
        except OSError:
            pass

    # ------------------------------------------------------------ interface
    def open_session(self, app: Flask, request: Request) -> SecureCookieSession:
        serializer = self.get_signing_serializer(app)
        if serializer is None:
            return self.session_class()
        raw_cookie = request.cookies.get(self.get_cookie_name(app))
        sid: str | None = None
        if raw_cookie:
            try:
                payload = serializer.loads(raw_cookie)
            except BadSignature:
                payload = None
            if isinstance(payload, dict) and isinstance(payload.get("sid"), str):
                sid = payload["sid"] or None

        data = self._load(sid) if sid else None
        if data is not None and sid:
            session = self.session_class(data)
        else:
            session = self.session_class()
            sid = secrets.token_urlsafe(32)
        # ``sid`` lives only as an attribute, never in the serialized session data.
        session.sid = sid
        return session

    def save_session(self, app: Flask, session: SessionMixin, response: Response) -> None:
        name = self.get_cookie_name(app)
        domain = self.get_cookie_domain(app)
        path = self.get_cookie_path(app)
        secure = self.get_cookie_secure(app)
        partitioned = self.get_cookie_partitioned(app)
        samesite = self.get_cookie_samesite(app)
        httponly = self.get_cookie_httponly(app)
        response.vary.add("Cookie")

        sid = getattr(session, "sid", None)
        old_sid = getattr(session, "old_sid", None)
        if old_sid and old_sid != sid:
            # Rotated on login (session-fixation protection).
            self._delete(str(old_sid))

        if not session:
            if session.modified:
                if sid:
                    self._delete(str(sid))
                response.delete_cookie(
                    name,
                    domain=domain,
                    path=path,
                    secure=secure,
                    partitioned=partitioned,
                    samesite=samesite,
                    httponly=httponly,
                )
            return

        if not self.should_set_cookie(app, session):
            return

        if not sid:
            sid = secrets.token_urlsafe(32)
            session.sid = sid

        lifetime = app.permanent_session_lifetime.total_seconds()
        if session.permanent:
            expires_at = time.time() + lifetime
            expires = self.get_expiration_time(app, session)
        else:
            expires_at = time.time() + max(lifetime, _SESSION_IDLE_FLOOR_SECONDS)
            expires = None

        self._save(str(sid), dict(session), expires_at)
        serializer = self.get_signing_serializer(app)
        if serializer is None:
            return
        value = serializer.dumps({"sid": sid})
        response.set_cookie(
            name,
            value,
            expires=expires,
            httponly=httponly,
            domain=domain,
            path=path,
            secure=secure,
            partitioned=partitioned,
            samesite=samesite,
        )


def revoke_user_sessions(app: Flask, student_id: str, keep_sid: str | None = None) -> int:
    """Invalidate stored sessions belonging to *student_id* (except keep_sid)."""
    session_dir = Path(app.config["DATA_DIR"]) / "sessions"
    if not session_dir.is_dir():
        return 0
    removed = 0
    for path in session_dir.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            continue
        if str(data.get("user_student_id", "")) != str(student_id):
            continue
        # The filename is sha256(sid); skip the caller's current session if asked.
        if keep_sid:
            keep_digest = hashlib.sha256(keep_sid.encode("utf-8")).hexdigest()
            if path.stem == keep_digest:
                continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            continue
    return removed
