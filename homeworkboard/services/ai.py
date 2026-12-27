"""AI chat history, prompts, preset Q&A and model access.

Secrets (AI “view” and “edit” passwords) are stored as hashes in local config or
environment variables; access is granted via server-side session flags, never
by putting the password itself in a cookie.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Iterable

from ..security import FailureThrottle, RateLimiter, verify_configured_secret
from ..storage import DataPaths, JsonFile, TextFile
from .audit import AuditLogger

logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = "你是一个乐于助人的AI助手。请用友好、专业的语气回答用户的问题。"


class AIService:
    def __init__(self, paths: DataPaths, config: Any, audit: AuditLogger):
        self.paths = paths
        self.config = config
        self.audit = audit
        self._private_history = JsonFile(paths.data("chat_history.json"), dict)
        self._public_history = JsonFile(paths.data("public_chat_history.json"), list)
        self._qa = JsonFile(paths.data("qa_prompt.json"), list)
        # Per-user private prompts; the legacy global file is a fallback/default.
        self._private_prompts = JsonFile(paths.data("private_prompts.json"), dict)
        self._private_prompt = TextFile(paths.data("system_prompt.txt"), DEFAULT_SYSTEM_PROMPT)
        self._public_prompt = TextFile(paths.data("public_system_prompt.txt"), DEFAULT_SYSTEM_PROMPT)

        self._private_limit = RateLimiter(
            config.get("AI_CHAT_PRIVATE_MAX", 3), config.get("AI_CHAT_PRIVATE_WINDOW", 60)
        )
        self._public_non_ai_limit = RateLimiter(
            config.get("AI_CHAT_PUBLIC_MAX", 1), config.get("AI_CHAT_PUBLIC_WINDOW", 120)
        )
        self._public_ai_limit = RateLimiter(
            config.get("AI_CHAT_PUBLIC_AI_MAX", 3), config.get("AI_CHAT_PUBLIC_AI_WINDOW", 60)
        )
        self._public_generation_limit = RateLimiter(
            config.get("AI_PUBLIC_RATE_MAX", 20), config.get("AI_PUBLIC_RATE_WINDOW", 300)
        )
        self._solve_limit = RateLimiter(
            config.get("SOLVE_RATE_MAX", 10), config.get("SOLVE_RATE_WINDOW", 300)
        )
        self._verify_throttle = FailureThrottle(
            config.get("AI_VERIFY_MAX_ATTEMPTS", 5),
            config.get("AI_VERIFY_WINDOW_SECONDS", 600),
            config.get("AI_VERIFY_LOCKOUT_SECONDS", 600),
        )

    # ------------------------------------------------------------ prompts
    @staticmethod
    def default_system_prompt() -> str:
        return DEFAULT_SYSTEM_PROMPT

    def _private_prompts_all(self) -> dict[str, str]:
        raw = self._private_prompts.read()
        if not isinstance(raw, dict):
            return {}
        return {str(key): str(value) for key, value in raw.items() if isinstance(value, str)}

    def load_system_prompt(self, is_public: bool = False, user_identifier: str | None = None) -> str:
        """Load a prompt.

        Public prompts are shared/admin-controlled.  Private prompts are stored
        per user in ``private_prompts.json``; users who have not customised one
        fall back to the legacy global ``system_prompt.txt`` (or the default),
        which preserves existing deployments' behaviour.
        """
        if is_public:
            store = self._public_prompt
            if not store.path.exists():
                store.write(DEFAULT_SYSTEM_PROMPT)
                return DEFAULT_SYSTEM_PROMPT
            return store.read().strip() or DEFAULT_SYSTEM_PROMPT

        if user_identifier:
            value = self._private_prompts_all().get(user_identifier, "").strip()
            if value:
                return value
        store = self._private_prompt
        if not store.path.exists():
            store.write(DEFAULT_SYSTEM_PROMPT)
            return DEFAULT_SYSTEM_PROMPT
        return store.read().strip() or DEFAULT_SYSTEM_PROMPT

    def save_system_prompt(
        self, prompt: str, is_public: bool = False, user_identifier: str | None = None
    ) -> None:
        if is_public:
            self._public_prompt.write(prompt)
            return
        if user_identifier:
            def _mutate(data: Any) -> dict[str, str]:
                prompts = data if isinstance(data, dict) else {}
                prompts = {str(k): str(v) for k, v in prompts.items() if isinstance(v, str)}
                prompts[user_identifier] = prompt
                return prompts

            self._private_prompts.update(_mutate)
            return
        # Compatibility path for callers without a user context.
        self._private_prompt.write(prompt)

    # ------------------------------------------------------------ preset Q&A
    def load_qa_prompt(self) -> list[dict[str, Any]]:
        raw = self._qa.read()
        if not isinstance(raw, list):
            return []
        result: list[dict[str, Any]] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            question = str(item.get("question", "")).strip()
            answer = str(item.get("answer", "")).strip()
            if not question or not answer:
                continue
            try:
                qa_id = int(item.get("id"))
            except (TypeError, ValueError):
                qa_id = index + 1
            result.append({"id": qa_id, "question": question, "answer": answer})
        return result

    def add_qa(self, question: str, answer: str) -> dict[str, Any] | None:
        question = str(question or "").strip()
        answer = str(answer or "").strip()
        if not question or not answer:
            return None
        created: dict[str, Any] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            next_id = max([int(item.get("id", 0) or 0) for item in items], default=0) + 1
            created.update({"id": next_id, "question": question, "answer": answer})
            items.append(dict(created))
            return items

        self._qa.update(_mutate)
        return created

    def delete_qa(self, qa_id: int) -> dict[str, Any] | None:
        deleted: dict[str, Any] = {}

        def _mutate(data: Any) -> list[dict[str, Any]]:
            items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            remaining: list[dict[str, Any]] = []
            for item in items:
                try:
                    matches = int(item.get("id")) == int(qa_id)
                except (TypeError, ValueError):
                    matches = False
                if matches and not deleted:
                    deleted.update(item)
                    continue
                remaining.append(item)
            return remaining

        self._qa.update(_mutate)
        return deleted or None

    # ------------------------------------------------------------ chat history
    def _private_all(self) -> dict[str, list[dict[str, Any]]]:
        raw = self._private_history.read()
        if not isinstance(raw, dict):
            return {}
        return {str(key): value for key, value in raw.items() if isinstance(value, list)}

    def _public_all(self) -> list[dict[str, Any]]:
        raw = self._public_history.read()
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    def load_private_history(self, user_identifier: str, max_history: int | None = None) -> list[dict[str, Any]]:
        history = self._private_all().get(user_identifier, [])
        limit = max_history or self.config.get("AI_HISTORY_PRIVATE_LIMIT", 50)
        return [dict(item) for item in history[-limit:] if isinstance(item, dict)]

    def load_public_history(self, max_history: int | None = None) -> list[dict[str, Any]]:
        history = self._public_all()
        limit = max_history or self.config.get("AI_HISTORY_PUBLIC_LIMIT", 200)
        return [dict(item) for item in history[-limit:]]

    def load_chat_history(self, user_identifier: str, max_history: int = 100, is_public: bool = False) -> list[dict[str, Any]]:
        if is_public:
            return self.load_public_history(max_history=max_history)
        return self.load_private_history(user_identifier, max_history=max_history)

    def public_message_count(self, user_identifier: str) -> int:
        return sum(1 for item in self._public_all() if item.get("user_identifier") == user_identifier)

    def save_chat_message(
        self, user_identifier: str, role: str, content: str, is_public: bool = False, name: str | None = None
    ) -> None:
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if is_public:
            message = {
                "user_identifier": user_identifier,
                "name": name,
                "role": role,
                "content": content,
                "timestamp": timestamp,
            }

            def _mutate_public(data: Any) -> list[dict[str, Any]]:
                items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
                items.append(message)
                limit = int(self.config.get("AI_HISTORY_PUBLIC_LIMIT", 200))
                if len(items) > limit:
                    items = items[-limit:]
                return items

            self._public_history.update(_mutate_public)
        else:
            message = {"role": role, "content": content, "timestamp": timestamp}

            def _mutate_private(data: Any) -> dict[str, list[dict[str, Any]]]:
                all_history: dict[str, list[dict[str, Any]]] = {}
                if isinstance(data, dict):
                    for key, value in data.items():
                        if isinstance(value, list):
                            all_history[str(key)] = value
                current = all_history.get(user_identifier, [])
                current.append(message)
                limit = int(self.config.get("AI_HISTORY_PRIVATE_LIMIT", 50))
                if len(current) > limit:
                    current = current[-limit:]
                all_history[user_identifier] = current
                return all_history

            self._private_history.update(_mutate_private)

    def clear_private_history(self, user_identifier: str) -> bool:
        def _mutate(data: Any) -> dict[str, list[dict[str, Any]]]:
            all_history: dict[str, list[dict[str, Any]]] = {}
            if isinstance(data, dict):
                for key, value in data.items():
                    if isinstance(value, list):
                        all_history[str(key)] = value
            all_history[user_identifier] = []
            return all_history

        self._private_history.update(_mutate)
        return True

    def clear_public_own_messages(self, user_identifier: str) -> list[dict[str, Any]]:
        removed: list[dict[str, Any]] = []

        def _mutate(data: Any) -> list[dict[str, Any]]:
            items = [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
            kept: list[dict[str, Any]] = []
            for item in items:
                if item.get("user_identifier") == user_identifier:
                    removed.append(item)
                else:
                    kept.append(item)
            return kept

        self._public_history.update(_mutate)
        return removed

    def clear_all_public_messages(self) -> list[dict[str, Any]]:
        old = self._public_all()
        self._public_history.write([])
        return old

    # ------------------------------------------------------------ limits
    def allow_private_message(self, user_identifier: str) -> bool:
        return self._private_limit.allow(f"private:{user_identifier}")

    def private_retry_after(self, user_identifier: str) -> int:
        return self._private_limit.retry_after(f"private:{user_identifier}")

    def allow_public_non_ai(self, user_identifier: str) -> bool:
        return self._public_non_ai_limit.allow(f"public:{user_identifier}")

    def public_non_ai_retry_after(self, user_identifier: str) -> int:
        return self._public_non_ai_limit.retry_after(f"public:{user_identifier}")

    def allow_public_ai(self, user_identifier: str) -> bool:
        return self._public_ai_limit.allow(f"public-ai:{user_identifier}")

    def public_ai_retry_after(self, user_identifier: str) -> int:
        return self._public_ai_limit.retry_after(f"public-ai:{user_identifier}")

    def allow_public_generation(self, ip: str) -> bool:
        return self._public_generation_limit.allow(f"games:{ip}")

    def public_generation_retry_after(self, ip: str) -> int:
        return self._public_generation_limit.retry_after(f"games:{ip}")

    def allow_solve(self, student_id: str) -> bool:
        return self._solve_limit.allow(f"solve:{student_id}")

    def solve_retry_after(self, student_id: str) -> int:
        return self._solve_limit.retry_after(f"solve:{student_id}")

    # ------------------------------------------------------------ AI password verification
    def _verify_key(self, student_id: str, ip: str) -> str:
        return f"ai-verify:{student_id}:{ip}"

    def ai_verify_wait(self, student_id: str, ip: str) -> int:
        return self._verify_throttle.retry_after(self._verify_key(student_id, ip))

    def ai_verify_failed(self, student_id: str, ip: str) -> int:
        return self._verify_throttle.record_failure(self._verify_key(student_id, ip))

    def ai_verify_succeeded(self, student_id: str, ip: str) -> None:
        self._verify_throttle.reset(self._verify_key(student_id, ip))

    def verify_see_password(self, password: str) -> bool:
        return verify_configured_secret(password, self.config.get("AI_SYSTEM_SEE_PASSWORD_HASH", ""))

    def verify_edit_password(self, password: str) -> bool:
        return verify_configured_secret(password, self.config.get("AI_SYSTEM_EDIT_PASSWORD_HASH", ""))

    # ------------------------------------------------------------ context builder
    def build_chat_context(self, user_identifier: str, name: str, user_message: str, is_public: bool) -> list[dict[str, str]]:
        """Build the message list *before* the current user message is saved."""
        history = self.load_chat_history(user_identifier, max_history=20, is_public=is_public)
        system_prompt = self.load_system_prompt(is_public=is_public, user_identifier=user_identifier)
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]

        if is_public:
            for qa in self.load_qa_prompt():
                messages.append({"role": "user", "content": qa["question"]})
                messages.append({"role": "assistant", "content": qa["answer"]})
            for msg in history[-15:]:
                content = str(msg.get("content", ""))
                role = str(msg.get("role", "assistant"))
                if role == "user" and msg.get("name"):
                    content = f"{msg['name']}说：{content}"
                messages.append({"role": role, "content": content})
            messages.append({"role": "user", "content": f"{name}说：{user_message}"})
        else:
            for msg in history:
                role = str(msg.get("role", "assistant"))
                if role not in {"user", "assistant", "system"}:
                    continue
                messages.append({"role": role, "content": str(msg.get("content", ""))})
            messages.append({"role": "user", "content": user_message})
        return messages

    # ------------------------------------------------------------ model access
    def _client(self):
        from openai import OpenAI

        api_key = os.getenv("DASHSCOPE_API_KEY")
        if not api_key:
            raise RuntimeError("AI 服务未配置 API Key")
        return OpenAI(
            api_key=api_key,
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            timeout=self.config.get("OPENAI_TIMEOUT_SECONDS", 90),
        )

    def openai(self, messages: list[dict[str, Any]], model: str | None = None, enable_thinking: bool = False) -> str:
        client = self._client()
        completion = client.chat.completions.create(
            model=model or self.config.get("AI_MODEL", "deepseek-v4.1-flash"),
            messages=messages,
            extra_body={"enable_thinking": bool(enable_thinking)},
        )
        return completion.choices[0].message.content or ""

    def openai_stream(self, messages: list[dict[str, Any]], model: str | None = None) -> Iterable[str]:
        client = self._client()
        completion = client.chat.completions.create(
            model=model or self.config.get("AI_MODEL", "deepseek-v4.1-flash"),
            messages=messages,
            stream=True,
            extra_body={"enable_thinking": False},
        )
        for chunk in completion:
            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                yield content
