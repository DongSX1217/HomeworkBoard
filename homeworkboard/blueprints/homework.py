"""Homework board routes (blueprint).

When ``HOMEWORK_MAINTENANCE`` is enabled (the default) every route in this
blueprint is gated: pages show the maintenance notice (HTTP 503) and APIs return
a JSON 503.  Disabling the flag restores the full legacy functionality while
keeping the same URLs.  Data files are never modified by the gate.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from ..security import get_client_ip, get_current_user, wants_json_response
from ..services import get_services
from ..services.homework import HomeworkError

bp = Blueprint("homework", __name__)

_PUBLISH_KEYS = ("publish_subject", "publish_content", "publish_label_ids", "publish_deadline")


def _edit_keys(homework_id: int) -> tuple[str, str, str, str]:
    suffix = str(homework_id)
    return (
        "edit_subject_" + suffix,
        "edit_content_" + suffix,
        "edit_label_ids_" + suffix,
        "edit_deadline_" + suffix,
    )


def _time_context() -> tuple[datetime, str]:
    now = datetime.now()
    return now, (now + timedelta(days=1)).strftime("%Y-%m-%d")


def _clear_session(keys) -> None:
    for key in keys:
        session.pop(key, None)


def _ajax() -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


@bp.before_request
def gate():
    config = current_app.config
    if config.get("HOMEWORK_MAINTENANCE", True):
        if wants_json_response():
            return (
                jsonify(
                    {
                        "success": False,
                        "status": "maintenance",
                        "message": "作业公告板暂停维护中，暂时无法使用。",
                    }
                ),
                503,
            )
        return render_template("maintenance.html"), 503
    if config.get("HOMEWORK_REQUIRE_LOGIN", False) and get_current_user() is None:
        if wants_json_response():
            return (
                jsonify({"success": False, "error": "请先登录后再使用作业板。", "code": "login_required"}),
                401,
            )
        target = request.full_path if request.query_string else request.path
        return redirect(url_for("auth.login", next=target))
    return None


# ---------------------------------------------------------------- board / APIs
@bp.get("/homework")
def board():
    homework = get_services().homework
    now, _tomorrow = _time_context()
    return render_template("homework.html", now=now, **homework.board_context())


@bp.get("/api/homework")
def api_board():
    return jsonify(get_services().homework.api_board_payload())


@bp.get("/api/subjects")
def api_subjects():
    return jsonify(get_services().homework.subjects())


@bp.get("/api/global_words")
def api_global_words():
    return jsonify(get_services().homework.global_words())


@bp.get("/submissions")
def submissions():
    homework = get_services().homework
    return render_template(
        "submissions.html", submissions=homework.submissions(), labels=homework.labels()
    )


# ---------------------------------------------------------------- publish
@bp.route("/homework/publish", methods=["GET", "POST"])
def publish():
    homework = get_services().homework
    labels = homework.labels()
    subjects = homework.subjects()
    now, tomorrow = _time_context()

    if request.method == "GET":
        if request.args.get("from_confirm") != "1":
            _clear_session(_PUBLISH_KEYS)
        return render_template(
            "homework_publish.html",
            now=now,
            tomorrow=tomorrow,
            labels=labels,
            subjects=subjects,
        )

    is_ajax = _ajax()
    subject = (request.form.get("subject") or "").strip()
    content = request.form.get("content") or ""
    deadline = (request.form.get("deadline") or "").strip()
    label_ids = request.form.getlist("label_ids")

    if request.form.get("return_to_edit"):
        session["publish_subject"] = subject
        session["publish_content"] = content
        parsed_ids: list[int] = []
        for raw in label_ids:
            try:
                parsed_ids.append(int(raw))
            except (TypeError, ValueError):
                continue
        session["publish_label_ids"] = parsed_ids
        session["publish_deadline"] = deadline
        return redirect(url_for("homework.publish", from_confirm="1"))

    errors: list[str] = []
    try:
        homework._validate_fields(subject, content, deadline)
    except HomeworkError as exc:
        errors.append(str(exc))
    selected_labels, selected_ids = homework._resolve_labels(label_ids, labels)

    if errors:
        message = " ".join(errors)
        if is_ajax:
            return jsonify({"success": False, "message": message})
        for error in errors:
            flash(error, "error")
        return render_template(
            "homework_publish.html",
            now=now,
            tomorrow=tomorrow,
            labels=labels,
            subjects=subjects,
        )

    confirm = request.form.get("confirm")
    if not confirm and not is_ajax:
        session["publish_subject"] = subject
        session["publish_content"] = content
        session["publish_label_ids"] = selected_ids
        session["publish_deadline"] = deadline
        confirm_data = {
            "subject": subject,
            "content": content,
            "labels": selected_labels,
            "deadline": deadline or "无截止日期",
        }
        return render_template(
            "homework_publish.html",
            now=now,
            tomorrow=tomorrow,
            labels=labels,
            subjects=subjects,
            confirm_data=confirm_data,
        )

    try:
        homework.publish(subject, content, selected_ids, deadline, get_client_ip())
    except HomeworkError as exc:
        if is_ajax:
            return jsonify({"success": False, "message": str(exc)})
        flash(str(exc), "error")
        return render_template(
            "homework_publish.html",
            now=now,
            tomorrow=tomorrow,
            labels=labels,
            subjects=subjects,
        )

    _clear_session(_PUBLISH_KEYS)
    if is_ajax:
        return jsonify({"success": True, "message": "作业布置成功！"})
    flash("作业布置成功！", "success")
    return redirect(url_for("homework.submissions"))


# ---------------------------------------------------------------- edit / delete
@bp.route("/homework/edit/<int:homework_id>", methods=["GET", "POST"])
def edit(homework_id: int):
    homework_service = get_services().homework
    labels = homework_service.labels()
    subjects = homework_service.subjects()
    now, _tomorrow = _time_context()
    homework = homework_service.get_homework(homework_id)
    if not homework:
        flash("作业未找到！", "error")
        return redirect(url_for("homework.submissions"))

    keys = _edit_keys(homework_id)
    subject_key, content_key, label_key, deadline_key = keys

    def _temp(subject_value, content_value, labels_value, deadline_value):
        return {
            "id": homework_id,
            "subject": subject_value,
            "content": content_value,
            "labels": labels_value,
            "deadline": deadline_value,
            "timestamp": homework.get("timestamp", ""),
        }

    if request.method == "POST":
        subject = (request.form.get("subject") or "").strip()
        content = request.form.get("content") or ""
        deadline = (request.form.get("deadline") or "").strip()
        label_ids = request.form.getlist("label_ids")

        if request.form.get("return_to_edit"):
            session[subject_key] = subject
            session[content_key] = content
            parsed_ids: list[int] = []
            for raw in label_ids:
                try:
                    parsed_ids.append(int(raw))
                except (TypeError, ValueError):
                    continue
            session[label_key] = parsed_ids
            session[deadline_key] = deadline
            return redirect(url_for("homework.edit", homework_id=homework_id, from_confirm="1"))

        errors: list[str] = []
        try:
            homework_service._validate_fields(subject, content, deadline)
        except HomeworkError as exc:
            errors.append(str(exc))
        selected_labels, selected_ids = homework_service._resolve_labels(label_ids, labels)

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template(
                "homework_edit.html",
                homework=_temp(subject, content, selected_labels, deadline),
                labels=labels,
                subjects=subjects,
                now=now,
            )

        confirm = request.form.get("confirm")
        if not confirm:
            session[subject_key] = subject
            session[content_key] = content
            session[label_key] = selected_ids
            session[deadline_key] = deadline
            return render_template(
                "homework_edit.html",
                homework=_temp(subject, content, selected_labels, deadline),
                labels=labels,
                subjects=subjects,
                now=now,
                confirm=True,
            )

        try:
            homework_service.update(homework_id, subject, content, selected_ids, deadline, get_client_ip())
        except HomeworkError as exc:
            flash(str(exc), "error")
            return redirect(url_for("homework.submissions"))
        _clear_session(keys)
        flash("作业更新成功！", "success")
        return redirect(url_for("homework.submissions"))

    # GET
    if request.args.get("from_confirm") == "1":
        subject = session.get(subject_key, homework.get("subject", ""))
        content = session.get(content_key, homework.get("content", ""))
        label_ids = session.get(label_key)
        deadline = session.get(deadline_key, homework.get("deadline", ""))
        if label_ids is not None:
            selected_labels, _ids = homework_service._resolve_labels(label_ids, labels)
        else:
            selected_labels = list(homework.get("labels") or [])
    else:
        subject = homework.get("subject", "")
        content = homework.get("content", "")
        selected_labels = list(homework.get("labels") or [])
        deadline = homework.get("deadline", "")
        _clear_session(keys)

    return render_template(
        "homework_edit.html",
        homework=_temp(subject, content, selected_labels, deadline),
        labels=labels,
        subjects=subjects,
        now=now,
    )


@bp.post("/homework/delete/<int:homework_id>")
def delete(homework_id: int):
    homework_service = get_services().homework
    homework = homework_service.get_homework(homework_id)
    is_ajax = _ajax()
    if not homework:
        if is_ajax:
            return jsonify({"success": False, "message": "作业未找到！"}), 404
        flash("作业未找到！", "error")
        return redirect(url_for("homework.submissions"))

    if not request.form.get("confirm"):
        return render_template(
            "homework_edit.html",
            homework=homework,
            labels=homework_service.labels(),
            subjects=homework_service.subjects(),
            now=datetime.now(),
            delete_confirm=True,
        )

    try:
        homework_service.delete(homework_id, get_client_ip())
    except HomeworkError as exc:
        if is_ajax:
            return jsonify({"success": False, "message": str(exc)}), 404
        flash(str(exc), "error")
        return redirect(url_for("homework.submissions"))

    if is_ajax:
        return jsonify({"success": True, "message": "作业删除成功！"})
    flash("作业删除成功！", "success")
    return redirect(url_for("homework.submissions"))


@bp.get("/homework/delete_confirm/<int:homework_id>")
def delete_confirm(homework_id: int):
    homework_service = get_services().homework
    homework = homework_service.get_homework(homework_id)
    if not homework:
        flash("作业未找到！", "error")
        return redirect(url_for("homework.submissions"))
    return render_template(
        "homework_delete.html", homework=homework, labels=homework_service.labels()
    )


@bp.post("/homework/clear/all")
def clear_all():
    is_ajax = _ajax() or wants_json_response()
    ok, message, status = get_services().homework.clear_all(
        request.form.get("password", ""), get_client_ip()
    )
    if is_ajax:
        return jsonify({"success": ok, "message": message}), status
    flash(message, "success" if ok else "error")
    return redirect(url_for("homework.board"))


# ---------------------------------------------------------------- labels / subjects
@bp.route("/label/edit", methods=["GET", "POST"])
def edit_labels():
    homework_service = get_services().homework
    if request.method == "POST":
        action = request.form.get("action")
        ip = get_client_ip()
        if action == "add":
            ok, message = homework_service.add_label(
                request.form.get("new_label_name", ""), request.form.get("new_label_color"), ip
            )
        elif action == "update":
            try:
                label_id = int(request.form.get("label_id", ""))
            except (TypeError, ValueError):
                label_id = -1
            if label_id < 0:
                ok, message = False, "无效的标签ID或名称！"
            else:
                ok, message = homework_service.update_label(
                    label_id, request.form.get("new_name", ""), request.form.get("new_color"), ip
                )
        elif action == "delete":
            try:
                label_id = int(request.form.get("label_id", ""))
            except (TypeError, ValueError):
                label_id = -1
            if label_id < 0:
                ok, message = False, "无效的标签ID！"
            else:
                ok, message = homework_service.delete_label(label_id, ip)
        else:
            ok, message = False, "无效操作！"
        flash(message, "success" if ok else "error")
        return redirect(url_for("homework.edit_labels"))
    return render_template("label_edit.html", labels=homework_service.labels())


@bp.route("/subjects", methods=["GET", "POST"])
def subjects():
    homework_service = get_services().homework
    is_ajax = _ajax()
    if request.method == "POST":
        action = request.form.get("action")
        ip = get_client_ip()
        raw_subject_id = request.form.get("subject_id")
        subject_id = None
        if raw_subject_id not in (None, ""):
            try:
                subject_id = int(raw_subject_id)
            except (TypeError, ValueError):
                subject_id = None
        is_global = request.form.get("is_global") == "true"

        if action == "update_order":
            ok, message = homework_service.update_subject_order(
                request.form.getlist("subject_name"), request.form.getlist("subject_order"), ip
            )
        elif action == "add_word":
            ok, message = homework_service.add_common_word(
                subject_id, request.form.get("new_word", ""), is_global, ip
            )
        elif action == "remove_word":
            ok, message = homework_service.remove_common_word(
                subject_id, request.form.get("word", ""), is_global, ip
            )
        else:
            ok, message = False, "无效操作！"

        if is_ajax:
            return jsonify({"success": ok, "message": message})
        flash(message, "success" if ok else "error")
        return redirect(url_for("homework.subjects"))

    return render_template(
        "subjects.html", subjects=homework_service.subjects(), global_words=homework_service.global_words()
    )
