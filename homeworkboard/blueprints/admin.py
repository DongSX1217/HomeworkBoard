"""Admin dashboard under /902504/admin (admin accounts and legacy IP admins)."""
from __future__ import annotations

from functools import wraps

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..security import get_client_ip, get_current_user, login_required
from ..services import get_services
from ..sessions import revoke_user_sessions
from ..storage import read_json_lines

bp = Blueprint("admin", __name__, url_prefix="/902504")

_IP_LIST_LABELS = {
    "banned_ips": "封禁 IP",
    "notice_blocked": "禁止编辑公告 IP",
    "admin_ips": "管理员 IP",
}


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not get_services().access.is_admin():
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def _recent_logs(services) -> dict[str, list[dict]]:
    operation = read_json_lines(services.paths.log("operation.log"))[-20:]
    login = read_json_lines(services.paths.log("login.log"))[-15:]
    return {"operation": list(reversed(operation)), "login": list(reversed(login))}


@bp.route("/admin", methods=["GET", "POST"])
@login_required
@admin_required
def index():
    services = get_services()
    user = get_current_user() or {"name": "", "student_id": ""}
    ip = get_client_ip()
    actor = f"{user['name']}（{user['student_id']}）"

    if request.method == "POST":
        action = request.form.get("action")

        if action == "update_settings":
            ok, message = services.settings.update_from_form(request.form)
            if ok:
                services.audit.operation("管理员更新站点设置", {"changes": _changed_keys(request.form)}, ip)
            flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "add_admin":
            ok, message = services.admin.add_admin(
                request.form.get("student_id", ""),
                added_by=f"{user['name']}（{user['student_id']}）",
                students=services.auth.students(),
            )
            if ok:
                services.audit.operation(
                    "添加管理员账号",
                    {"student_id": request.form.get("student_id", "").strip(), "actor": actor},
                    ip,
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "remove_admin":
            student_id = request.form.get("student_id", "").strip()
            ok, message = services.admin.remove_admin(student_id, removed_by=actor)
            if ok:
                services.audit.operation(
                    "移除管理员账号", {"student_id": student_id, "actor": actor}, ip
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "add_ip_rule":
            list_key = request.form.get("list_key", "")
            entry = request.form.get("ip_entry", "")
            ok, message = services.access.add_ip_entry(list_key, entry)
            if ok:
                services.audit.operation(
                    "添加 IP 规则",
                    {
                        "list": _IP_LIST_LABELS.get(list_key, list_key),
                        "entry": entry.strip(),
                        "actor": actor,
                    },
                    ip,
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "remove_ip_rule":
            list_key = request.form.get("list_key", "")
            entry = request.form.get("ip_entry", "")
            ok, message = services.access.remove_ip_entry(list_key, entry)
            if ok:
                services.audit.operation(
                    "移除 IP 规则",
                    {
                        "list": _IP_LIST_LABELS.get(list_key, list_key),
                        "entry": entry.strip(),
                        "actor": actor,
                    },
                    ip,
                )
            flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "reset_student_password":
            student_id = request.form.get("student_id", "").strip()
            known_ids = set(services.auth.students().values())
            if not student_id or student_id not in known_ids:
                flash("学号不在学生名单中。", "error")
            else:
                ok, message = services.auth.reset_password(student_id, ip)
                if ok:
                    keep_sid = getattr(session, "sid", None) if student_id == user["student_id"] else None
                    revoked = revoke_user_sessions(current_app, student_id, keep_sid=keep_sid)
                    message += f" 已注销 {revoked} 个登录会话。"
                    services.audit.operation(
                        "管理员重置学生密码",
                        {"student_id": student_id, "actor": actor, "revoked_sessions": revoked},
                        ip,
                    )
                flash(message, "success" if ok else "error")
            return redirect(url_for("admin.index"))

        if action == "clear_public_chat":
            old = services.ai.clear_all_public_messages()
            services.audit.operation(
                "管理员清空公共聊天历史",
                {"actor": actor, "cleared_messages_count": len(old)},
                ip,
            )
            flash(f"公共聊天历史已清空（共删除 {len(old)} 条消息）。", "success")
            return redirect(url_for("admin.index"))

        flash("无效操作。", "error")
        return redirect(url_for("admin.index"))

    students_map = services.auth.students()
    student_rows = sorted(
        ({"name": name, "student_id": sid} for name, sid in students_map.items()),
        key=lambda item: item["student_id"],
    )
    return render_template(
        "admin/index.html",
        name=user["name"],
        student_id=user["student_id"],
        is_admin_account=services.access.is_admin_account(),
        settings_values=services.settings.form_values(),
        env_locked=services.settings.env_locked_keys(),
        admins=services.admin.list_admins(students_map),
        students=student_rows,
        ip_lists={
            "banned_ips": services.access.list_entries("banned_ips"),
            "notice_blocked": services.access.list_entries("notice_blocked"),
            "admin_ips": services.access.list_entries("admin_ips"),
        },
        ip_list_labels=_IP_LIST_LABELS,
        logs=_recent_logs(services),
    )


def _changed_keys(form) -> list[str]:
    return sorted(
        key
        for key in form.keys()
        if key not in {"csrf_token", "action"}
    )
