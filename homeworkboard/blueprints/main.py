"""Public homepage, tools, news and favicon."""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template, send_from_directory

from ..services import get_services

bp = Blueprint("main", __name__)


@bp.get("/")
@bp.get("/home")
def homepage():
    return render_template("home.html")


@bp.get("/api/news")
def get_news():
    payload = get_services().news.get_headline()
    if payload.get("status") != "success":
        current_app.logger.warning("获取新华网新闻失败: %s", payload.get("message"))
        return jsonify({"status": "error", "message": "获取新闻失败"})
    news = (payload.get("result") or {}).get("head_news", [])
    if not news:
        return jsonify({"status": "error", "message": "未获取到新闻"})
    first = news[0]
    return jsonify(
        {
            "status": "success",
            "news_url": first.get("url"),
            "news_title": first.get("title"),
        }
    )


@bp.get("/favicon.ico")
def favicon():
    return send_from_directory(
        current_app.static_folder, "favicon.ico", mimetype="image/vnd.microsoft.icon"
    )


@bp.get("/clock")
def clock_page():
    return render_template("clock.html")


@bp.get("/countdown")
def countdown_page():
    return render_template("countdown.html")


@bp.get("/class_schedule")
def class_schedule_page():
    return render_template("class_schedule.html")


@bp.get("/image")
def image_page():
    return render_template("image.html")


@bp.get("/healthz")
def healthz():
    """Lightweight liveness endpoint for deployment checks (no sensitive data)."""
    return jsonify({"status": "ok"})
