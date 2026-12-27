"""Login, logout and password settings under /902504."""
from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..security import (
    default_password_hint,
    get_client_ip,
    get_current_user,
    login_required,
    login_session,
    logout_session,
    safe_next_url,
)
from ..services import get_services
from ..sessions import revoke_user_sessions

bp = Blueprint("auth", __name__, url_prefix="/902504")

# Cookies set by older versions that must be cleared on logout.
_LEGACY_COOKIES = (
    "fun_name",
    "fun_student_id",
    "ai_public_prompt_see",
    "ai_qa_see",
    "show_edit_password_prompt",
)


@bp.route("/auth", methods=["GET", "POST"])
def login():
    current = get_current_user()
    raw_next = request.values.get("next", "")
    next_url = safe_next_url(raw_next) or ""
    if current is not None:
        return redirect(next_url or url_for("fun.index"))

    if request.method == "POST":
        name = request.form.get("name", "")
        student_id = request.form.get("student_id", "")
        password = request.form.get("password", "")
        result = get_services().auth.authenticate(name.strip(), student_id.strip(), password, get_client_ip())
        if result.success and result.user:
            login_session(result.user["name"], result.user["student_id"])
            flash("身份验证成功！", "success")
            return redirect(next_url or url_for("fun.index"))
        flash(result.error or "登录失败，请重试。", "error")
        return render_template(
            "fun/auth.html",
            next_url=next_url,
            name=name.strip(),
            student_id=student_id.strip(),
            default_password_hint=default_password_hint(),
        )

    return render_template(
        "fun/auth.html",
        next_url=next_url,
        name="",
        student_id="",
        default_password_hint=default_password_hint(),
    )


@bp.post("/logout")
@login_required
def logout():
    logout_session()
    flash("已安全退出登录。", "success")
    response = make_response(redirect(url_for("auth.login")))
    for cookie in _LEGACY_COOKIES:
        response.delete_cookie(cookie, path="/")
    return response


@bp.route("/password", methods=["GET", "POST"])
@login_required
def password():
    user = get_current_user()
    assert user is not None
    if request.method == "POST":
        action = request.form.get("action")
        ip = get_client_ip()
        auth = get_services().auth
        if action == "set_password":
            ok, message = auth.change_password(
                user["student_id"],
                request.form.get("current_password", ""),
                request.form.get("new_password", ""),
                request.form.get("confirm_password", ""),
                ip,
            )
            if ok:
                # Sign out any other devices/browsers still using the old password.
                revoke_user_sessions(
                    current_app, user["student_id"], keep_sid=getattr(session, "sid", None)
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("fun.index" if ok else "auth.password"))
        if action == "reset_password":
            ok, message = auth.reset_password(user["student_id"], ip)
            if ok:
                revoke_user_sessions(
                    current_app, user["student_id"], keep_sid=getattr(session, "sid", None)
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("auth.password"))
        flash("无效操作。", "error")
        return redirect(url_for("auth.password"))

    return render_template("fun/password.html", name=user["name"], student_id=user["student_id"])
