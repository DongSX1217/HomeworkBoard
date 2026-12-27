"""Question-solving assistant page and streaming API (login required)."""
from __future__ import annotations

import math

from flask import Blueprint, jsonify, render_template

from ..security import get_client_ip, get_current_user, login_required
from ..services import get_services

bp = Blueprint("solve", __name__)


def _solve_response():
    services = get_services()
    user = get_current_user() or {"student_id": ""}
    if not services.ai.allow_solve(user["student_id"]):
        wait = services.ai.solve_retry_after(user["student_id"])
        minutes = max(1, math.ceil(wait / 60))
        response = jsonify(
            {"error": f"请求过于频繁，请约 {minutes} 分钟后再试。", "retry_after": wait}
        )
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        return response
    return services.solve.handle_request()


@bp.get("/902504/solve")
@login_required
def page():
    return render_template("fun/homework.html")


@bp.post("/902504/api/solve")
@login_required
def api():
    return _solve_response()


@bp.post("/api/solve")
@login_required
def api_legacy():
    """Old API URL, kept for compatibility but now behind login + CSRF."""
    return _solve_response()
