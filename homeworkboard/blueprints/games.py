"""New Year party game pages and AI endpoints (public, rate-limited)."""
from __future__ import annotations

import logging
import math

from flask import Blueprint, jsonify, render_template, request

from ..security import get_client_ip
from ..services import get_services
from ..services.games import GamesError

logger = logging.getLogger(__name__)

bp = Blueprint("games", __name__)


def _too_many(wait_seconds: int):
    response = jsonify(
        {"error": f"请求过于频繁，请约 {max(1, math.ceil(wait_seconds / 60))} 分钟后再试。", "retry_after": wait_seconds}
    )
    response.status_code = 429
    response.headers["Retry-After"] = str(wait_seconds)
    return response


def _check_rate_limit(ip: str):
    services = get_services()
    if services.ai.allow_public_generation(ip):
        return None
    return _too_many(services.ai.public_generation_retry_after(ip))


@bp.get("/new-year")
@bp.get("/new-year/")
@bp.get("/new-year/index")
def index():
    return render_template("new-year/index.html")


@bp.get("/new-year/charades")
def charades():
    return render_template("new-year/charades.html")


@bp.get("/new-year/whisper-game")
def whisper():
    return render_template("new-year/whisper-game.html")


@bp.get("/new-year/api/ai-words")
def ai_words():
    limited = _check_rate_limit(get_client_ip())
    if limited is not None:
        return limited
    try:
        word = get_services().games.generate_word()
    except GamesError as exc:
        logger.warning("AI word generation failed: %s", exc)
        return jsonify({"error": str(exc)}), 503
    return jsonify({"word": word, "status": 200}), 200


@bp.post("/new-year/api/clear-ai-words")
def clear_ai_words():
    count = get_services().games.clear_words()
    return jsonify({"status": "success", "cleared_count": count}), 200


@bp.get("/new-year/api/ai-sentences")
def ai_sentences():
    limited = _check_rate_limit(get_client_ip())
    if limited is not None:
        return limited
    try:
        sentence = get_services().games.generate_sentence()
    except GamesError as exc:
        logger.warning("AI sentence generation failed: %s", exc)
        return jsonify({"error": str(exc)}), 503
    return jsonify({"word": sentence, "status": 200}), 200


@bp.post("/new-year/api/clear-ai-sentences")
def clear_ai_sentences():
    count = get_services().games.clear_sentences()
    return jsonify({"status": "success", "cleared_count": count}), 200


@bp.post("/new-year/api/ai-check")
def ai_check():
    limited = _check_rate_limit(get_client_ip())
    if limited is not None:
        return limited
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "请求数据格式不正确。"}), 400
    original = str(data.get("original") or "").strip()
    final = str(data.get("final") or "").strip()
    if not original or not final:
        return jsonify({"error": "缺少原始信息或最终信息"}), 400
    if len(original) > 2000 or len(final) > 2000:
        return jsonify({"error": "文本过长，无法评分"}), 400
    try:
        result = get_services().games.evaluate(original, final)
    except GamesError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001 - service should already fall back
        logger.exception("AI check failed: %s", exc)
        return jsonify({"error": "评分服务暂时不可用，请稍后重试。"}), 503
    return jsonify({"accuracy": result["accuracy"], "status": result.get("status", "success")}), 200
