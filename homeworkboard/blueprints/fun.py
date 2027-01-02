"""Class space (需要登录): dashboard, text submissions, upload."""
from __future__ import annotations

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from ..security import get_client_ip, get_current_user, login_required, wants_json_response
from ..services import get_services

bp = Blueprint("fun", __name__, url_prefix="/902504")


@bp.route("")
@bp.route("/")
@login_required
def index():
    user = get_current_user() or {"name": "", "student_id": ""}
    return render_template("fun/index.html", name=user["name"], student_id=user["student_id"])


@bp.route("/submit", methods=["GET", "POST"])
@login_required
def submit():
    user = get_current_user() or {"name": "", "student_id": ""}
    kept_content = ""
    if request.method == "POST":
        content = request.form.get("content", "")
        anonymous = request.form.get("anonymous") == "on"
        ok, message = get_services().fun.submit(
            user["name"], user["student_id"], content, anonymous, get_client_ip()
        )
        flash(message, "success" if ok else "error")
        if ok:
            return redirect(url_for("fun.view"))
        kept_content = content
    return render_template(
        "fun/submit.html",
        name=user["name"],
        student_id=user["student_id"],
        kept_content=kept_content,
    )


@bp.get("/view")
@login_required
def view():
    user = get_current_user() or {"name": "", "student_id": ""}
    services = get_services()
    is_admin = services.access.is_admin()
    inputs = services.fun.list_for_view(user["student_id"], is_admin=is_admin)
    return render_template(
        "fun/view.html",
        inputs=inputs,
        name=user["name"],
        student_id=user["student_id"],
        is_admin=is_admin,
        request=request,
    )


@bp.post("/delete_input")
@login_required
def delete_input():
    user = get_current_user() or {"name": "", "student_id": ""}
    services = get_services()
    ok, message = services.fun.delete(
        request.form.get("timestamp", ""),
        request.form.get("content", ""),
        user["student_id"],
        get_client_ip(),
        is_admin=services.access.is_admin(),
    )
    flash(message, "success" if ok else "error")
    return redirect(url_for("fun.view"))


@bp.route("/upload", methods=["GET", "POST"])
@login_required
def upload():
    user = get_current_user() or {"name": "", "student_id": ""}
    services = get_services()
    config = services.uploads.config
    max_upload_mb = max(1, int(config.get("MAX_UPLOAD_BYTES", 1536 * 1024 * 1024)) // (1024 * 1024))
    upload_base = f"static/{config.get('UPLOAD_SUBDIR', 'uploads')}"

    if request.method == "POST":
        user_info = {"name": user["name"], "student_id": user["student_id"]}
        upload_path = request.form.get("upload_path", "")
        ip = get_client_ip()

        if wants_json_response():
            result = services.uploads.save(
                request.files.get("file"), upload_path, user_info, ip
            )
            payload: dict[str, object] = {"success": result.success, "message": result.message}
            if result.success:
                payload.update(
                    {
                        "filename": result.filename,
                        "path": result.rel_path,
                        "rel_path": result.rel_path,
                        "url": services.uploads.preview_url(result.rel_path),
                    }
                )
            else:
                payload["error"] = result.message
            return jsonify(payload), result.status

        files = [f for f in request.files.getlist("file") if f is not None and f.filename]
        if not files:
            flash("没有选择文件", "error")
        elif len(files) == 1:
            result = services.uploads.save(files[0], upload_path, user_info, ip)
            flash(result.message, "success" if result.success else "error")
        else:
            succeeded = 0
            errors: list[str] = []
            for file_storage in files:
                result = services.uploads.save(file_storage, upload_path, user_info, ip)
                if result.success:
                    succeeded += 1
                else:
                    errors.append(f"{file_storage.filename}：{result.message}")
            if succeeded:
                flash(f"文件上传成功，共成功上传 {succeeded} 个文件。", "success")
            for error in errors:
                flash(error, "error")
        return redirect(url_for("fun.upload"))

    return render_template(
        "upload.html",
        name=user["name"],
        student_id=user["student_id"],
        max_upload_mb=max_upload_mb,
        upload_base=upload_base,
    )
