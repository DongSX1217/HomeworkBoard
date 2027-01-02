"""Application wiring: blueprints, request guards, error pages and headers."""
from __future__ import annotations

import logging
from pathlib import Path

from flask import (
    Flask,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from .blueprints import admin, ai, auth, files, fun, games, homework, main, notice, solve
from .security import (
    default_password_hint,
    get_client_ip,
    get_csrf_token,
    get_current_user,
    is_document_request,
    logout_session,
    safe_next_url,
    validate_csrf,
    wants_json_response,
)

logger = logging.getLogger(__name__)


def _error_response(code: int, title: str, message: str):
    if wants_json_response():
        return jsonify({"success": False, "code": code, "error": message, "message": message}), code
    return (
        render_template("error.html", code=code, title=title, message=message),
        code,
    )


def register_web(app: Flask) -> None:
    services = app.extensions["hb"]

    # ------------------------------------------------------------------ blueprints
    app.register_blueprint(main.bp)
    app.register_blueprint(files.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(fun.bp)
    app.register_blueprint(ai.bp)
    app.register_blueprint(solve.bp)
    app.register_blueprint(notice.bp)
    app.register_blueprint(games.bp)
    app.register_blueprint(homework.bp)
    app.register_blueprint(admin.bp)

    # ------------------------------------------------------------------ template globals
    @app.context_processor
    def inject_template_globals():
        user = get_current_user()
        try:
            admin = services.access.is_admin()
        except Exception:  # noqa: BLE001 - never break rendering because of a data file
            admin = False
        try:
            admin_account = services.access.is_admin_account()
        except Exception:  # noqa: BLE001
            admin_account = False
        return {
            "site_name": app.config.get("SITE_NAME", "人大附中三亚学校高二年级"),
            "site_tagline": app.config.get(
                "SITE_TAGLINE", "本站自2026年10月1日起停止提供原来的班级公告服务。"
            ),
            "current_user": user,
            "is_admin": bool(admin),
            "is_admin_account": bool(admin_account),
            "csrf_token": get_csrf_token,
            "homework_maintenance": bool(app.config.get("HOMEWORK_MAINTENANCE", True)),
            "homework_maintenance_until": app.config.get("HOMEWORK_MAINTENANCE_UNTIL", ""),
            "default_password_hint": default_password_hint(),
        }

    # ------------------------------------------------------------------ request guards
    @app.before_request
    def guard_banned_ip():
        ip = get_client_ip()
        if services.access.is_banned(ip):
            if wants_json_response():
                return jsonify({"success": False, "code": 403, "error": "您的IP已被禁止访问。"}), 403
            return _error_response(403, "无法访问", "您的IP已被禁止访问，如有疑问，请联系管理员。")
        return None

    @app.before_request
    def guard_static_files():
        """Whole static tree requires login, except runtime-essential assets."""
        if not request.path.startswith("/static/"):
            return None
        rel = request.path[len("/static/"):]
        if services.files.is_public_asset(rel):
            return None
        if get_current_user() is not None:
            return None
        if wants_json_response():
            return jsonify({"success": False, "code": 401, "error": "请先登录后再访问文件。"}), 401
        if is_document_request():
            target = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login", next=target))
        return ("登录后才能访问该文件。", 401, {"Content-Type": "text/plain; charset=utf-8"})

    @app.before_request
    def guard_private_area():
        """Everything under /902504 except the login page requires a session.

        The legacy question-solving API at /api/solve is also a private endpoint
        (covered by a login_required decorator, but guarding it here ensures an
        unauthenticated POST gets 401 before the CSRF check / method handling).
        """
        path = request.path or ""
        if path == "/api/solve" and get_current_user() is None:
            if wants_json_response():
                return (
                    jsonify({"success": False, "code": "login_required", "error": "未登录或登录已过期，请重新登录。"}),
                    401,
                )
            return redirect(url_for("auth.login", next=path))
        if not path.startswith("/902504"):
            return None
        if path in ("/902504/auth", "/902504/auth/"):
            return None
        if get_current_user() is not None:
            return None
        if wants_json_response():
            return (
                jsonify({"success": False, "code": "login_required", "error": "未登录或登录已过期，请重新登录。"}),
                401,
            )
        target = request.full_path if request.query_string else request.path
        return redirect(url_for("auth.login", next=target))

    @app.before_request
    def guard_csrf():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        # Unknown URLs / unsupported methods are handled by Flask's 404/405
        # handlers rather than being masked as a CSRF failure.
        if request.url_rule is None:
            return None
        if not app.config.get("CSRF_ENABLED", True):
            return None
        if validate_csrf():
            return None
        if wants_json_response():
            return (
                jsonify(
                    {
                        "success": False,
                        "code": "csrf_failed",
                        "error": "安全校验失败，请刷新页面后重试。",
                    }
                ),
                400,
            )
        return _error_response(400, "请求无效", "安全校验失败，请刷新页面后重试。")

    # ------------------------------------------------------------------ error handlers
    def _register_http_error(code: int, title: str, message: str) -> None:
        @app.errorhandler(code)
        def _handler(_error, _title=title, _message=message, _code=code):
            return _error_response(_code, _title, _message)

    _register_http_error(400, "请求无效", "请求参数或格式不正确，请返回重试。")
    _register_http_error(403, "无法访问", "您没有权限访问该内容。")
    _register_http_error(404, "页面不存在", "您访问的页面不存在或已被移动。")
    _register_http_error(405, "请求方式不支持", "该地址不支持当前请求方式。")
    _register_http_error(
        413,
        "文件过大",
        "上传的文件超过服务器允许的大小限制，请压缩或拆分后重试。",
    )
    _register_http_error(429, "请求过于频繁", "操作过于频繁，请稍后再试。")

    @app.errorhandler(Exception)
    def handle_unexpected_exception(error):
        if app.config.get("DEBUG", False) or app.config.get("TESTING", False):
            # Keep tracebacks visible during development/testing while still
            # using Flask's standard exception handling path.
            raise error
        logger.exception("Unhandled exception: %s", error)
        return _error_response(500, "网站发生错误", "很抱歉，网站发生了意外错误，请稍后重试。")

    # ------------------------------------------------------------------ headers / caching
    @app.after_request
    def add_security_headers(response):
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        headers.setdefault("Referrer-Policy", "same-origin")
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
        if request.is_secure:
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

        path = request.path or ""
        private_path = (
            path.startswith("/902504")
            or path.startswith("/files/")
            or path == "/file"
            or path.startswith("/api/")
        )
        if private_path:
            headers.setdefault("Cache-Control", "no-store")
        elif path.startswith("/static/"):
            rel = path[len("/static/"):]
            if not services.files.is_public_asset(rel):
                headers["Cache-Control"] = "private, no-store"
                headers["X-Content-Type-Options"] = "nosniff"
                # Direct navigation to protected HTML/SVG/XML must not execute
                # scripts with the site's origin.  /files/raw sets the same CSP.
                if Path(rel).suffix.lower() in {".html", ".htm", ".xhtml", ".svg", ".xml"}:
                    # Override the site-wide frame-ancestors-only CSP here.
                    headers["Content-Security-Policy"] = (
                        "sandbox; default-src 'none'; img-src 'self' data: blob:; "
                        "style-src 'unsafe-inline'; font-src 'self' data:; media-src 'self'"
                    )
            else:
                headers.setdefault("Cache-Control", "no-cache")
        return response

    # Expose helpers for tests/debugging without importing from Flask globals.
    app.extensions["hb_helpers"] = {
        "logout_session": logout_session,
        "safe_next_url": safe_next_url,
        "abort": abort,
        "current_app": current_app,
        "get_client_ip": get_client_ip,
    }
