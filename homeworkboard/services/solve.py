"""Question solving assistant: image -> OCR -> answer + common wrong answer.

Exposes Server-Sent Events for the browser.  Model/API errors are logged in
detail but reported to the client with a generic message.
"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any, Iterator

from flask import Response, jsonify, request

from .ai import AIService
from .files import human_size

logger = logging.getLogger(__name__)

_ALLOWED_IMAGE_MIMES = {
    "image/jpeg",
    "image/jpg",
    "image/png",
    "image/webp",
    "image/gif",
    "image/bmp",
}


class SolveService:
    OCR_PROMPT = (
        "请将图片中的所有题目转化为文字形式；对于其中的图表，也以文字形式描述。"
        "不属于题目的文字等内容（如答题卡涂卡区、分值、试卷标题、学号填涂、页眉页脚等），不要输出。"
    )
    STEP2_PREFIX = (
        "为以下每道题目输出1个正确答案和1个容易出现的错误答案，以及出现该错误答案的概率大概为多少"
        "（要求：用中文输出，不要复述题目，不要输出解析；不必进行过于深入的思考；"
        "对于不完整的题目，予以标注，并不再输出正确和错误答案以及出现错误答案概率）\n\n"
        "附加要求/题目："
    )

    def __init__(self, ai: AIService, config: Any):
        self.ai = ai
        self.config = config

    # ------------------------------------------------------------ HTTP entry
    def handle_request(self):
        user_text = (request.form.get("text") or "").strip()
        upload = request.files.get("image")
        if len(user_text) > 5000:
            return jsonify({"error": "题目文字过长，请精简后再试。"}), 400

        max_bytes = int(self.config.get("SOLVE_MAX_IMAGE_BYTES", 16 * 1024 * 1024))
        image_bytes: bytes | None = None
        mime = "image/jpeg"
        if upload is not None and upload.filename:
            image_bytes = upload.read(max_bytes + 1)
            if len(image_bytes) > max_bytes:
                return jsonify({"error": f"图片大小不能超过 {human_size(max_bytes)}。"}), 413
            if not image_bytes:
                return jsonify({"error": "图片内容为空，请重新选择。"}), 400
            mime = (upload.mimetype or "").lower()
            if mime not in _ALLOWED_IMAGE_MIMES:
                return jsonify({"error": "仅支持 JPG、PNG、WebP、GIF、BMP 格式的图片。"}), 400

        if not user_text and image_bytes is None:
            return jsonify({"error": "请输入题目文字或上传题目图片。"}), 400

        return Response(
            self._stream(user_text, image_bytes, mime),
            mimetype="text/event-stream",
            headers={
                # Hop-by-hop headers such as Connection are managed by the WSGI
                # server; only set the end-to-end streaming hints here.
                "Cache-Control": "no-cache, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------ SSE helpers
    @staticmethod
    def _sse(event: str, payload: dict[str, Any]) -> str:
        return "event: {}\ndata: {}\n\n".format(event, json.dumps(payload, ensure_ascii=False))

    def _stream(self, user_text: str, image_bytes: bytes | None, mime: str) -> Iterator[str]:
        ocr_text = ""
        try:
            if image_bytes:
                yield self._sse("step", {"step": 1, "status": "running"})
                ocr_text = self._ocr(image_bytes, mime)
                yield self._sse("ocr", {"text": ocr_text})
                yield self._sse("step", {"step": 1, "status": "done"})
            else:
                yield self._sse("step", {"step": 1, "status": "skipped"})

            yield self._sse("step", {"step": 2, "status": "running"})
            result = self._generate(user_text, ocr_text)
            yield self._sse("step", {"step": 2, "status": "done"})
            yield self._sse("done", {"result": result, "ocr": ocr_text})
        except Exception as exc:  # noqa: BLE001 - must become an SSE error event
            logger.exception("Solve service failed: %s", exc)
            yield self._sse("error", {"message": "生成失败，请稍后重试。"})

    def _ocr(self, image_bytes: bytes, mime: str) -> str:
        data_url = "data:{};base64,{}".format(mime, base64.b64encode(image_bytes).decode("ascii"))
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": self.OCR_PROMPT},
                ],
            }
        ]
        text = (
            self.ai.openai(
                model=self.config.get("AI_OCR_MODEL", "qwen3.8-max"),
                messages=messages,
                enable_thinking=False,
            )
            or ""
        )
        return text.strip()

    def _generate(self, user_text: str, ocr_text: str) -> str:
        content = self.STEP2_PREFIX + user_text
        if ocr_text:
            content += "\n\n" + ocr_text
        messages = [{"role": "user", "content": content}]
        text = (
            self.ai.openai(
                model=self.config.get("AI_MODEL", "deepseek-v4.1-flash"),
                messages=messages,
                enable_thinking=True,
            )
            or ""
        )
        return text.strip()
