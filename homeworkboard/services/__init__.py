"""Service container: one instance per Flask app in ``app.extensions['hb']``."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..security import RateLimiter
from ..storage import DataPaths
from .access import AccessService
from .admin import AdminService
from .ai import AIService
from .audit import AuditLogger
from .auth import AuthService
from .files import FileService, UploadService
from .fun import FunContentService
from .games import GamesService
from .homework import HomeworkService
from .news import NewsService
from .notices import NoticeService
from .settings import SettingsService
from .solve import SolveService


@dataclass
class Services:
    paths: DataPaths
    audit: AuditLogger
    admin: AdminService
    settings: SettingsService
    access: AccessService
    auth: AuthService
    files: FileService
    uploads: UploadService
    notices: NoticeService
    fun: FunContentService
    homework: HomeworkService
    ai: AIService
    news: NewsService
    games: GamesService
    solve: SolveService
    notice_write_limiter: RateLimiter


def build_services(app) -> Services:
    config = app.config
    paths = DataPaths(config["DATA_DIR"], config["LOG_DIR"], config["STATIC_DIR"])
    audit = AuditLogger(paths)
    admin = AdminService(paths, config)
    settings = SettingsService(paths, config)
    access = AccessService(paths, admin)
    auth = AuthService(paths, audit, config)
    files = FileService(paths, config)
    uploads = UploadService(paths, config, audit)
    notices = NoticeService(paths, audit)
    fun = FunContentService(paths, audit)
    homework = HomeworkService(paths, audit, config)
    ai = AIService(paths, config, audit)
    news = NewsService(config)
    games = GamesService(ai, config)
    solve = SolveService(ai, config)
    notice_write_limiter = RateLimiter(
        config.get("NOTICE_WRITE_MAX", 20), config.get("NOTICE_WRITE_WINDOW", 600)
    )
    return Services(
        paths=paths,
        audit=audit,
        admin=admin,
        settings=settings,
        access=access,
        auth=auth,
        files=files,
        uploads=uploads,
        notices=notices,
        fun=fun,
        homework=homework,
        ai=ai,
        news=news,
        games=games,
        solve=solve,
        notice_write_limiter=notice_write_limiter,
    )


def get_services() -> Services:
    from flask import current_app

    return current_app.extensions["hb"]


def get_config() -> Any:
    from flask import current_app

    return current_app.config
