"""AI chat and AI settings (login required)."""
from __future__ import annotations

import json
import logging
import math
from typing import Iterator

from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, session, url_for

from ..security import (
    get_client_ip,
    get_current_user,
    login_required,
    session_mark,
    session_valid,
)
from ..services import get_config, get_services

logger = logging.getLogger(__name__)

bp = Blueprint("ai", __name__, url_prefix="/902504")

_VIEW_PUBLIC_KEY = "ai_view_public_prompt_until"
_VIEW_QA_KEY = "ai_view_qa_until"
_EDIT_KEY = "ai_edit_until"


def _user_or_empty() -> dict[str, str]:
    return get_current_user() or {"name": "", "student_id": ""}


def _user_identifier(user: dict[str, str]) -> str:
    return f"{user['name']}_{user['student_id']}"


def _chat_route(chat_type: str) -> str:
    return "public" if chat_type == "public" else "private"


def _retry_minutes(wait_seconds: int) -> int:
    return max(1, math.ceil(wait_seconds / 60))


def _stream_chat(messages: list[dict[str, str]], user_identifier: str, is_public: bool) -> Response:
    """Return an SSE-style streaming response for one AI reply."""
    services = get_services()

    def generate() -> Iterator[str]:
        full = ""
        try:
            for chunk in services.ai.openai_stream(messages):
                full += chunk
                yield f"data: {json.dumps({'content': chunk}, ensure_ascii=False)}\n\n"
            if full:
                try:
                    services.ai.save_chat_message(
                        user_identifier, "assistant", full, is_public=is_public, name="AI助手"
                    )
                except Exception:  # noqa: BLE001 - do not lose the streamed reply
                    logger.exception("Could not save assistant message")
            yield "data: [DONE]\n\n"
        except Exception as exc:  # noqa: BLE001 - convert to an SSE error event
            logger.exception("AI streaming failed: %s", exc)
            yield f"data: {json.dumps({'error': 'AI 服务暂时不可用，请稍后重试。'}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@bp.route("/ai-chat", methods=["GET", "POST"])
@login_required
def chat():
    user = _user_or_empty()
    services = get_services()
    user_identifier = _user_identifier(user)
    chat_type = request.args.get("type", "private")
    if chat_type not in ("private", "public"):
        chat_type = "private"

    if request.method == "POST":
        action = request.form.get("action")
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        is_public = (request.form.get("chat_type") or chat_type) == "public"
        ip = get_client_ip()

        def _error(message: str, *, status: int = 400, retry_after: int = 0):
            if is_ajax:
                payload = {"error": message}
                if retry_after:
                    payload["retry_after"] = retry_after
                response = jsonify(payload)
                response.status_code = status
                if retry_after:
                    response.headers["Retry-After"] = str(retry_after)
                return response
            flash(message, "error")
            return redirect(url_for("ai.chat", type=_chat_route("public" if is_public else "private")))

        if action == "clear_history":
            if is_public:
                scope = request.form.get("scope")
                if scope == "all" and services.access.is_admin():
                    old = services.ai.clear_all_public_messages()
                    services.audit.operation(
                        "清空公共聊天历史",
                        {
                            "user_identifier": user_identifier,
                            "cleared_messages_count": len(old),
                            "old_messages_preview": [
                                {"user": msg.get("name", "未知"), "content": str(msg.get("content", ""))[:50]}
                                for msg in old[:5]
                            ],
                        },
                        ip,
                    )
                    flash("公共聊天历史已清空！", "success")
                else:
                    removed = services.ai.clear_public_own_messages(user_identifier)
                    services.audit.operation(
                        "清空我的公共聊天消息",
                        {"user_identifier": user_identifier, "cleared_messages_count": len(removed)},
                        ip,
                    )
                    flash(f"已清空你在公共聊天中发送的 {len(removed)} 条消息。", "success")
            else:
                services.ai.clear_private_history(user_identifier)
                services.audit.operation(
                    "清空私人聊天历史", {"user_identifier": user_identifier}, ip
                )
                flash("您的私人聊天历史已清空！", "success")
            return redirect(url_for("ai.chat", type=_chat_route("public" if is_public else "private")))

        if action == "send_message":
            message = (request.form.get("message") or "").strip()
            if not message:
                return _error("消息不能为空！")
            if len(message) > 2000:
                return _error("消息过长，请控制在 2000 字以内。")
            starts_ai = message.startswith("@ai")

            if not is_public or starts_ai:
                if is_public:
                    allowed = services.ai.allow_public_ai(user_identifier)
                    if not allowed:
                        wait = services.ai.public_ai_retry_after(user_identifier)
                        limit = int(get_config().get("AI_CHAT_PUBLIC_AI_MAX", 3))
                        window = int(get_config().get("AI_CHAT_PUBLIC_AI_WINDOW", 60))
                        return _error(
                            f"公共对话中，@AI 消息每 {max(1, window // 60)} 分钟最多 {limit} 条，请稍后再试。",
                            status=429,
                            retry_after=wait,
                        )
                else:
                    allowed = services.ai.allow_private_message(user_identifier)
                    if not allowed:
                        wait = services.ai.private_retry_after(user_identifier)
                        limit = int(get_config().get("AI_CHAT_PRIVATE_MAX", 3))
                        window = int(get_config().get("AI_CHAT_PRIVATE_WINDOW", 60))
                        return _error(
                            f"私人对话中，每 {max(1, window // 60)} 分钟最多只能发送 {limit} 条消息！",
                            status=429,
                            retry_after=wait,
                        )

                # Build context *before* persisting the current message (avoids duplication).
                messages = services.ai.build_chat_context(user_identifier, user["name"], message, is_public)
                services.ai.save_chat_message(
                    user_identifier, "user", message, is_public=is_public, name=user["name"]
                )

                if is_ajax:
                    return _stream_chat(messages, user_identifier, is_public)

                try:
                    reply = services.ai.openai(messages=messages)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("AI chat failed: %s", exc)
                    flash("AI 服务暂时不可用，请稍后重试。", "error")
                    return redirect(url_for("ai.chat", type=_chat_route("public" if is_public else "private")))
                if reply:
                    services.ai.save_chat_message(
                        user_identifier, "assistant", reply, is_public=is_public, name="AI助手"
                    )
                return redirect(url_for("ai.chat", type=_chat_route("public" if is_public else "private")))

            # Public chat, non-@ai message: rate limited and saved without calling AI.
            if not services.ai.allow_public_non_ai(user_identifier):
                wait = services.ai.public_non_ai_retry_after(user_identifier)
                window = int(get_config().get("AI_CHAT_PUBLIC_WINDOW", 120))
                return _error(
                    f"公共聊天中，非 AI 消息每 {max(1, window // 60)} 分钟只能发送一条！",
                    status=429,
                    retry_after=wait,
                )
            services.ai.save_chat_message(
                user_identifier, "user", message, is_public=True, name=user["name"]
            )
            if is_ajax:
                return jsonify({"ok": True, "message": "消息已发送！", "refresh": True})
            flash("消息已发送！", "success")
            return redirect(url_for("ai.chat", type="public"))

        return _error("无效操作。")

    is_public = chat_type == "public"
    chat_history = services.ai.load_chat_history(user_identifier, max_history=50, is_public=is_public)
    return render_template(
        "fun/ai_chat.html",
        chat_history=chat_history,
        name=user["name"],
        student_id=user["student_id"],
        chat_type=chat_type,
        is_admin=services.access.is_admin(),
    )


@bp.route("/ai-settings", methods=["GET", "POST"])
@login_required
def settings():
    user = _user_or_empty()
    services = get_services()
    ai = services.ai
    config = get_config()
    user_identifier = _user_identifier(user)
    student_id = user["student_id"]
    ip = get_client_ip()
    is_admin = services.access.is_admin()
    admin_bypass = services.access.is_admin_account()

    view_ttl = int(config.get("AI_VIEW_TTL_SECONDS", 1800))
    edit_ttl = int(config.get("AI_EDIT_TTL_SECONDS", 1800))

    if request.method == "POST":
        action = request.form.get("action")

        if action == "verify_password":
            target = request.form.get("target")
            if target not in ("public_prompt", "qa"):
                flash("无效的验证目标。", "error")
                return redirect(url_for("ai.settings"))
            wait = ai.ai_verify_wait(student_id, ip)
            if wait:
                flash(f"验证尝试次数过多，请约 {_retry_minutes(wait)} 分钟后再试。", "error")
                return redirect(url_for("ai.settings"))
            if ai.verify_see_password(request.form.get("password", "")):
                ai.ai_verify_succeeded(student_id, ip)
                session_mark(_VIEW_PUBLIC_KEY if target == "public_prompt" else _VIEW_QA_KEY, view_ttl)
                label = "公共提示词" if target == "public_prompt" else "预设问答"
                flash(f"密码验证成功！现在可以查看{label}。", "success")
            else:
                lock = ai.ai_verify_failed(student_id, ip)
                if lock:
                    flash(f"验证尝试次数过多，请约 {_retry_minutes(lock)} 分钟后再试。", "error")
                else:
                    flash("密码错误！", "error")
            return redirect(url_for("ai.settings"))

        if action == "verify_edit_password":
            wait = ai.ai_verify_wait(student_id, ip)
            if wait:
                flash(f"验证尝试次数过多，请约 {_retry_minutes(wait)} 分钟后再试。", "error")
                return redirect(url_for("ai.settings"))
            if ai.verify_edit_password(request.form.get("edit_password", "")):
                ai.ai_verify_succeeded(student_id, ip)
                session_mark(_EDIT_KEY, edit_ttl)
                flash("编辑密码验证成功！可以修改公共提示词与预设问答。", "success")
            else:
                lock = ai.ai_verify_failed(student_id, ip)
                if lock:
                    flash(f"验证尝试次数过多，请约 {_retry_minutes(lock)} 分钟后再试。", "error")
                else:
                    flash("编辑密码错误！", "error")
            return redirect(url_for("ai.settings"))

        public_prompt_visible = session_valid(_VIEW_PUBLIC_KEY) or admin_bypass
        qa_visible = session_valid(_VIEW_QA_KEY) or admin_bypass
        edit_visible = session_valid(_EDIT_KEY) or admin_bypass

        if action == "update_prompt":
            prompt_type = request.form.get("prompt_type", "private")
            new_prompt = (request.form.get("system_prompt") or "").strip()
            if not new_prompt:
                flash("提示词不能为空！", "error")
            elif prompt_type == "public":
                if not public_prompt_visible:
                    flash("您没有权限编辑公共提示词，请先验证查看密码。", "error")
                elif not edit_visible:
                    flash("编辑公共提示词需要先完成编辑验证。", "error")
                else:
                    old_prompt = ai.load_system_prompt(is_public=True)
                    ai.save_system_prompt(new_prompt, is_public=True)
                    services.audit.prompt(
                        "update_public_prompt",
                        {"old_prompt": old_prompt, "new_prompt": new_prompt, "prompt_type": "public"},
                        user_identifier,
                        ip,
                    )
                    flash("公共系统提示词更新成功！", "success")
            else:
                old_prompt = ai.load_system_prompt(is_public=False, user_identifier=user_identifier)
                ai.save_system_prompt(new_prompt, is_public=False, user_identifier=user_identifier)
                services.audit.prompt(
                    "update_private_prompt",
                    {"old_prompt": old_prompt, "new_prompt": new_prompt, "prompt_type": "private"},
                    user_identifier,
                    ip,
                )
                flash("系统提示词更新成功！", "success")
            return redirect(url_for("ai.settings"))

        if action == "reset_prompt":
            prompt_type = request.form.get("prompt_type", "private")
            default_prompt = ai.default_system_prompt()
            if prompt_type == "public":
                if not public_prompt_visible:
                    flash("您没有权限重置公共提示词，请先验证查看密码。", "error")
                elif not edit_visible:
                    flash("重置公共提示词需要先完成编辑验证。", "error")
                else:
                    old_prompt = ai.load_system_prompt(is_public=True)
                    ai.save_system_prompt(default_prompt, is_public=True)
                    services.audit.prompt(
                        "reset_public_prompt",
                        {"old_prompt": old_prompt, "new_prompt": default_prompt, "prompt_type": "public"},
                        user_identifier,
                        ip,
                    )
                    flash("公共系统提示词已重置为默认值！", "success")
            else:
                old_prompt = ai.load_system_prompt(is_public=False, user_identifier=user_identifier)
                ai.save_system_prompt(default_prompt, is_public=False, user_identifier=user_identifier)
                services.audit.prompt(
                    "reset_private_prompt",
                    {"old_prompt": old_prompt, "new_prompt": default_prompt, "prompt_type": "private"},
                    user_identifier,
                    ip,
                )
                flash("系统提示词已重置为默认值！", "success")
            return redirect(url_for("ai.settings"))

        if action == "clear_my_history":
            history_type = request.form.get("history_type", "private")
            if history_type == "public":
                scope = request.form.get("scope")
                if scope == "all" and is_admin:
                    old = ai.clear_all_public_messages()
                    services.audit.operation(
                        "清空公共聊天历史",
                        {
                            "user_identifier": user_identifier,
                            "cleared_messages_count": len(old),
                            "old_messages_preview": [
                                {"user": msg.get("name", "未知"), "content": str(msg.get("content", ""))[:50]}
                                for msg in old[:5]
                            ],
                        },
                        ip,
                    )
                    flash("公共聊天历史已清空！", "success")
                else:
                    removed = ai.clear_public_own_messages(user_identifier)
                    services.audit.operation(
                        "清空我的公共聊天消息",
                        {"user_identifier": user_identifier, "cleared_messages_count": len(removed)},
                        ip,
                    )
                    flash(f"已清空你在公共聊天中发送的 {len(removed)} 条消息。", "success")
            else:
                ai.clear_private_history(user_identifier)
                services.audit.operation(
                    "清空私人聊天历史", {"user_identifier": user_identifier}, ip
                )
                flash("您的私人聊天历史已清空！", "success")
            return redirect(url_for("ai.settings"))

        if action == "add_qa":
            if not qa_visible:
                flash("您没有权限添加预设问答，请先验证查看密码。", "error")
            elif not edit_visible:
                flash("添加预设问答需要先完成编辑验证。", "error")
            else:
                question = (request.form.get("qa_question") or "").strip()
                answer = (request.form.get("qa_answer") or "").strip()
                if not question or not answer:
                    flash("问题和答案都不能为空！", "error")
                elif len(question) > 500 or len(answer) > 5000:
                    flash("问题或答案过长，请精简后再试。", "error")
                else:
                    created = ai.add_qa(question, answer)
                    if created:
                        services.audit.prompt(
                            "add_qa",
                            {"question": question, "answer": answer, "qa_id": created["id"]},
                            user_identifier,
                            ip,
                        )
                        flash("预设问答添加成功！", "success")
                    else:
                        flash("预设问答添加失败，请重试。", "error")
            return redirect(url_for("ai.settings"))

        if action == "delete_qa":
            if not qa_visible:
                flash("您没有权限删除预设问答，请先验证查看密码。", "error")
            elif not edit_visible:
                flash("删除预设问答需要先完成编辑验证。", "error")
            else:
                try:
                    qa_id = int(request.form.get("qa_id", 0))
                except (TypeError, ValueError):
                    qa_id = 0
                if qa_id <= 0:
                    flash("无效的预设问答。", "error")
                else:
                    deleted = ai.delete_qa(qa_id)
                    if deleted:
                        services.audit.prompt(
                            "delete_qa",
                            {
                                "question": deleted.get("question"),
                                "answer": deleted.get("answer"),
                                "qa_id": qa_id,
                            },
                            user_identifier,
                            ip,
                        )
                        flash("预设问答删除成功！", "success")
                    else:
                        flash("未找到要删除的预设问答。", "error")
            return redirect(url_for("ai.settings"))

        flash("无效操作。", "error")
        return redirect(url_for("ai.settings"))

    public_prompt_visible = session_valid(_VIEW_PUBLIC_KEY) or admin_bypass
    qa_visible = session_valid(_VIEW_QA_KEY) or admin_bypass
    edit_visible = session_valid(_EDIT_KEY) or admin_bypass
    private_history = ai.load_private_history(user_identifier)
    return render_template(
        "fun/ai_settings.html",
        private_prompt=ai.load_system_prompt(is_public=False, user_identifier=user_identifier),
        # Never send protected content to the browser before password verification.
        public_prompt=ai.load_system_prompt(is_public=True) if public_prompt_visible else "",
        qa_list=ai.load_qa_prompt() if qa_visible else [],
        private_count=len(private_history),
        public_count=ai.public_message_count(user_identifier),
        public_prompt_visible=public_prompt_visible,
        qa_visible=qa_visible,
        edit_visible=edit_visible,
        verify_ttl_minutes=max(1, view_ttl // 60),
        name=user["name"],
        student_id=user["student_id"],
        is_admin=is_admin,
        admin_bypass=admin_bypass,
    )
