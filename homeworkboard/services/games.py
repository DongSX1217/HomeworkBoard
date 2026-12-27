"""New Year party games: AI-generated words/sentences and message scoring."""
from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

from .ai import AIService

logger = logging.getLogger(__name__)

_WORD_PROMPT = (
    "请为我生成一个词，用于我们班级元旦联欢会的“你比划我猜”游戏，即要求该词汇可以用肢体语言表达；"
    "另外词语要积极向上、价值观正确，可以结合2025年热点。返回内容只包括这个词语本身即可，不要包含任何其他说明。"
    "请【避免重复】或【相似类型词语过于频繁地出现】。"
)
_WORD_FUN_PROMPT = "再生成一个。这一个（仅限这一个）可以有趣一些，如结合班级、学校的有关信息出题。"
_SENTENCE_PROMPT = (
    "请为我生成一个句子，用于我们班级元旦联欢会的“无声传话”游戏，即要求该句子可以被传递给下一个人；"
    "另外句子要积极向上、价值观正确，可以结合2025年热点。返回内容只包括这个句子本身即可，不要包含任何其他说明。"
    "句子长度10字~20字（不含标点符号）。"
)
_SENTENCE_FUN_PROMPT = "再生成一个。这一个（仅限这一个）可以有趣一些，如结合班级、学校的有关信息出题。"


class GamesError(RuntimeError):
    pass


def calculate_text_similarity(original: str, final: str) -> float:
    """Levenshtein similarity in [0, 1] used as a local fallback for scoring."""
    s1, s2 = str(original or ""), str(final or "")
    s1_len, s2_len = len(s1), len(s2)
    if max(s1_len, s2_len) == 0:
        return 1.0
    previous = list(range(s2_len + 1))
    for i in range(1, s1_len + 1):
        current = [i] + [0] * s2_len
        for j in range(1, s2_len + 1):
            cost = 0 if s1[i - 1] == s2[j - 1] else 1
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
        previous = current
    distance = previous[s2_len]
    similarity = 1 - (distance / max(s1_len, s2_len))
    return max(0.0, min(1.0, similarity))


class GamesService:
    def __init__(self, ai: AIService, config: Any):
        self.ai = ai
        self.config = config
        self._lock = threading.RLock()
        self._words: list[str] = []
        self._sentences: list[str] = []
        self._evaluations: list[dict[str, Any]] = []

    # ------------------------------------------------------------ words
    def generate_word(self) -> str:
        with self._lock:
            history = list(self._words)
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.ai.load_system_prompt(is_public=True)}
        ]
        for qa in self.ai.load_qa_prompt():
            messages.append({"role": "user", "content": qa["question"]})
            messages.append({"role": "assistant", "content": qa["answer"]})
        for index, word in enumerate(history):
            if index == 0:
                messages.append({"role": "user", "content": _WORD_PROMPT})
                messages.append({"role": "assistant", "content": word})
            else:
                messages.append({"role": "user", "content": "再生成一个。"})
                messages.append({"role": "assistant", "content": word})
        if not history:
            for example in ("小偷", "警察", "化学课", "哪吒"):
                prompt = _WORD_PROMPT if example == "小偷" else (
                    _WORD_FUN_PROMPT if example == "化学课" else "再生成一个。"
                )
                messages.append({"role": "user", "content": prompt})
                messages.append({"role": "assistant", "content": example})
        messages.append({"role": "user", "content": _WORD_FUN_PROMPT if random.randint(1, 10) > 8 else "再生成一个。"})
        try:
            raw = self.ai.openai(model=self.config.get("AI_MODEL", "deepseek-v4.1-flash"), messages=messages, enable_thinking=False)
        except Exception as exc:
            logger.exception("AI word generation failed: %s", exc)
            raise GamesError("AI 服务暂时不可用，请稍后重试。") from exc
        word = str(raw or "").strip().strip("\"'“”‘’").strip()
        if not word:
            raise GamesError("AI 未返回有效词语，请重试。")
        word = word[:60]
        with self._lock:
            self._words.append(word)
        return word

    def clear_words(self) -> int:
        with self._lock:
            count = len(self._words)
            self._words = []
        return count

    # ------------------------------------------------------------ sentences
    def generate_sentence(self) -> str:
        with self._lock:
            history = list(self._sentences)
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self.ai.load_system_prompt(is_public=True)}
        ]
        for qa in self.ai.load_qa_prompt():
            messages.append({"role": "user", "content": qa["question"]})
            messages.append({"role": "assistant", "content": qa["answer"]})
        for index, sentence in enumerate(history):
            if index == 0:
                messages.append({"role": "user", "content": _SENTENCE_PROMPT})
                messages.append({"role": "assistant", "content": sentence})
            else:
                messages.append({"role": "user", "content": "再生成一个。"})
                messages.append({"role": "assistant", "content": sentence})
        if not history:
            examples = (
                ("我喜欢吃麻辣烫。", _SENTENCE_PROMPT),
                ("兔子跳，狗儿叫，小猫追尾巴绕圈圈。", "再生成一个。"),
                ("老杨的化学课真有趣。", _SENTENCE_FUN_PROMPT),
                ("一屋不扫，何以扫天下。", "再生成一个。"),
            )
            for example, prompt in examples:
                messages.append({"role": "user", "content": prompt})
                messages.append({"role": "assistant", "content": example})
        messages.append({"role": "user", "content": _SENTENCE_FUN_PROMPT if random.randint(1, 10) > 7 else "再生成一个。"})
        try:
            raw = self.ai.openai(model=self.config.get("AI_MODEL", "deepseek-v4.1-flash"), messages=messages, enable_thinking=False)
        except Exception as exc:
            logger.exception("AI sentence generation failed: %s", exc)
            raise GamesError("AI 服务暂时不可用，请稍后重试。") from exc
        sentence = str(raw or "").strip().strip("\"'“”‘’").strip()
        if not sentence:
            raise GamesError("AI 未返回有效句子，请重试。")
        sentence = sentence[:160]
        with self._lock:
            self._sentences.append(sentence)
        return sentence

    def clear_sentences(self) -> int:
        with self._lock:
            count = len(self._sentences)
            self._sentences = []
        return count

    # ------------------------------------------------------------ scoring
    def evaluate(self, original: str, final: str) -> dict[str, Any]:
        original = str(original or "").strip()
        final = str(final or "").strip()
        if not original or not final:
            raise GamesError("缺少原始信息或最终信息")
        if len(original) > 2000 or len(final) > 2000:
            raise GamesError("文本过长，无法评分")

        with self._lock:
            recent = list(self._evaluations[-3:])
        system_prompt = self.ai.load_system_prompt(is_public=True)
        instruction = f"""{system_prompt}

任务：评估传话游戏中两个句子的相似度和完整性。

评估示例：
示例1：
原始句子：今天天气真好，我们去公园玩吧。
传话后句子：今天天气不错，我们去公园玩。
评估结果：0.81

示例2：
原始句子：明天我们要去学校参加元旦联欢会。
传话后句子：明天去学校参加活动。
评估结果：0.62

评估标准：
- 1.00：完全一致，无信息丢失
- 0.80~0.99：信息基本一致，有少量变化
- 0.60~0.79：信息大部分保留，有明显变化
- 0.40~0.59：信息部分保留，有较大变化
- 0.20~0.39：信息严重失真，仅保留少量信息
- 0.00：完全不一致，信息完全丢失
历史评估记录（供参考）：
"""
        for record in recent:
            instruction += f"原始：{record['original']}, 传话：{record['final']}, 评分：{record['score']:.2f}\n"
        instruction += f"\n当前评估：\n原始句子：{original}\n传话后句子：{final}\n\n请直接返回0到1之间的数字（两位小数），表示信息传递的准确度。"

        messages = [{"role": "system", "content": instruction}]
        accuracy: float
        status = "success"
        ai_response: Any = None
        try:
            ai_response = self.ai.openai(
                model=self.config.get("AI_MODEL", "deepseek-v4.1-flash"),
                messages=messages,
                enable_thinking=False,
            )
            try:
                accuracy = float(str(ai_response).strip())
                accuracy = max(0.0, min(1.0, accuracy))
            except (TypeError, ValueError):
                accuracy = calculate_text_similarity(original, final)
                status = "fallback"
        except Exception as exc:
            logger.warning("AI check failed, using local similarity: %s", exc)
            accuracy = calculate_text_similarity(original, final)
            status = "fallback"

        record: dict[str, Any] = {
            "original": original,
            "final": final,
            "score": accuracy,
            "timestamp": time.time(),
        }
        if status == "fallback":
            record["method"] = "fallback"
        with self._lock:
            self._evaluations.append(record)
            if len(self._evaluations) > 10:
                self._evaluations = self._evaluations[-10:]
        return {"accuracy": accuracy, "status": status}
