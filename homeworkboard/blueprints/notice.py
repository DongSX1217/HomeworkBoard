"""Public class notice board page and JSON API."""
from __future__ import annotations

import math

from flask import Blueprint, jsonify, render_template, request

from ..security import get_client_ip
from ..services import get_services
from ..services.notices import NoticeError

bp = Blueprint("notice", __name__)


@bp.get("/notice")
def page():
    return render_template("notice.html")


@bp.route("/notice/api", methods=["GET", "POST"])
def api():
    services = get_services()
    ip = get_client_ip()

    if request.method == "GET":
        action = request.args.get("action", "get")
        if action not in ("get", ""):
            return jsonify({"success": False, "message": "Invalid action."}), 400
        return jsonify(services.notices.list_notices())

    if not services.access.can_edit_notice(ip) and not services.access.is_admin_account():
        return jsonify({"success": False, "message": "您的IP被禁止发布或编辑公告"}), 403

    if not services.access.is_admin_account() and not services.notice_write_limiter.allow(f"notice:{ip}"):
        wait = services.notice_write_limiter.retry_after(f"notice:{ip}")
        response = jsonify(
            {"success": False, "message": f"操作过于频繁，请约 {max(1, math.ceil(wait / 60))} 分钟后再试。"}
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        return response

    action = request.args.get("action")
    payload = request.get_json(silent=True)
    if action not in ("add", "edit"):
        return jsonify({"success": False, "message": "Invalid action or method."}), 400

    try:
        if action == "add":
            notice = services.notices.add(payload, ip)
            return jsonify({"success": True, "message": "Notice added successfully.", "notice": notice})
        updated = services.notices.edit(payload, ip)
        return jsonify({"success": True, "message": "Notice edited successfully.", "notice": updated})
    except NoticeError as exc:
        message = str(exc)
        status = 404 if "未找到" in message else 400
        return jsonify({"success": False, "message": message}), status
