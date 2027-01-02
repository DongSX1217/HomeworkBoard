"""HomeworkBoard Flask application factory.

Run with ``python app.py`` (development server) or expose ``app`` from ``app.py``
to a WSGI server.  All route/business logic lives in :mod:`homeworkboard`.
"""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from flask import Flask

from .config import BASE_DIR

__version__ = "2.0.0"


def _load_config_object(config_name: str | None = None):
    """Load an optional local ``config.py`` override; fall back to built-ins."""
    from .config import config as builtin_configs

    name = config_name or os.environ.get("FLASK_CONFIG", "default")
    try:
        import config as local_config  # type: ignore  # project-root config.py
    except ImportError:
        local_config = None

    if local_config is not None:
        mapping = getattr(local_config, "config", None)
        if isinstance(mapping, dict) and name in mapping:
            return mapping[name]
        # A bare Config class in local config.py is used for every profile.
        if hasattr(local_config, "Config"):
            return local_config.Config
    return builtin_configs.get(name, builtin_configs["default"])


def _persistent_secret_key(data_dir: Path) -> str:
    """Read or create a strong per-deployment SECRET_KEY (outside git)."""
    key_file = data_dir / ".secret_key"
    try:
        key = key_file.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_hex(32)
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file.write_text(key, encoding="utf-8")
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def create_app(config_object=None, config_name: str | None = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(
        __name__,
        static_folder=str(BASE_DIR / "static"),
        static_url_path="/static",
        template_folder=str(BASE_DIR / "templates"),
    )

    if config_object is None:
        config_object = _load_config_object(config_name)
    if isinstance(config_object, dict):
        app.config.from_mapping(config_object)
    else:
        app.config.from_object(config_object)

    # Admin settings saved from the admin page are applied first; explicit
    # environment variables below still take precedence over them.
    from .services.settings import SettingsService

    persisted_data_dir = Path(str(app.config.get("DATA_DIR") or BASE_DIR / "data"))
    for key, value in SettingsService.load_overrides(
        persisted_data_dir / "settings.json", skip_keys=set(os.environ)
    ).items():
        app.config[key] = value
    if "MAX_UPLOAD_BYTES" in app.config:
        app.config["MAX_CONTENT_LENGTH"] = int(app.config["MAX_UPLOAD_BYTES"]) + 32 * 1024 * 1024

    # Environment variables always win over local config classes for secrets.
    for key in (
        "SECRET_KEY",
        "AI_SYSTEM_SEE_PASSWORD_HASH",
        "AI_SYSTEM_EDIT_PASSWORD_HASH",
        "HOMEWORK_CLEAR_PASSWORD_HASH",
        "DEFAULT_STUDENT_PASSWORD",
    ):
        value = os.environ.get(key)
        if value:
            app.config[key] = value
    # Proxy/IP configuration: an explicitly set environment variable (even an
    # empty string, e.g. to disable a local override) wins over config.py.
    for key in ("TRUSTED_PROXIES", "ADMIN_IPS"):
        if key in os.environ:
            app.config[key] = os.environ[key]
    if "ADMIN_ACCOUNTS" in os.environ:
        from .config import parse_list

        app.config["ADMIN_ACCOUNTS"] = parse_list(os.environ["ADMIN_ACCOUNTS"])
    if os.environ.get("HOMEWORK_MAINTENANCE") is not None:
        app.config["HOMEWORK_MAINTENANCE"] = os.environ["HOMEWORK_MAINTENANCE"].strip().lower() in {
            "1", "true", "yes", "on"
        }
    if os.environ.get("HOMEWORK_MAINTENANCE_UNTIL") is not None:
        app.config["HOMEWORK_MAINTENANCE_UNTIL"] = os.environ["HOMEWORK_MAINTENANCE_UNTIL"]

    data_dir = Path(app.config["DATA_DIR"])
    app.config["DATA_DIR"] = str(data_dir)
    app.config["LOG_DIR"] = str(Path(app.config.get("LOG_DIR") or data_dir / "logs"))
    Path(app.config["LOG_DIR"]).mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    # Keep Flask's built-in /static route and FileService on the same directory
    # (important for tests, deployments with DATA/STATIC overrides, etc.).
    static_dir = Path(app.config["STATIC_DIR"]).resolve()
    static_dir.mkdir(parents=True, exist_ok=True)
    app.config["STATIC_DIR"] = str(static_dir)
    app.static_folder = str(static_dir)

    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = _persistent_secret_key(data_dir)

    # Rotating application error log (keeps the historical data/logs/error.log path).
    if not app.config.get("TESTING"):
        from logging.handlers import RotatingFileHandler

        error_log = (Path(app.config["LOG_DIR"]) / "error.log").resolve()
        root_logger = logging.getLogger()
        already = any(
            getattr(handler, "baseFilename", None) == str(error_log)
            for handler in root_logger.handlers
        )
        if not already:
            file_handler = RotatingFileHandler(
                error_log, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
            )
            file_handler.setLevel(logging.INFO)
            root_logger.addHandler(file_handler)
            if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
                root_logger.setLevel(logging.INFO)

    # Server-side sessions under data/sessions/: the cookie carries only a
    # signed opaque id (no user identity, CSRF token or elevation flags).
    from .sessions import FileSessionInterface

    app.session_interface = FileSessionInterface(app)

    # ``create_app`` may be called from tests repeatedly; keep factory-only setup
    # here and register all blueprints/extensions via helpers.
    from .services import build_services
    from .web import register_web

    app.extensions["hb"] = build_services(app)
    register_web(app)

    if not app.config.get("TESTING"):
        logging.getLogger(__name__).info(
            "HomeworkBoard %s started (maintenance=%s)", __version__, app.config.get("HOMEWORK_MAINTENANCE")
        )
    return app
