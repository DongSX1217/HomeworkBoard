"""Xinhuanet headline fetcher with a short in-memory cache."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_HOME = "https://news.cn/"
_UA = "Mozilla/5.0 (compatible; HomeworkBoard/2.0; +https://news.cn/)"


def fetch_xinhuanet(lists: int = 3, timeout: float = 8) -> dict[str, Any]:
    """Fetch headlines from news.cn.

    Returns the historical ``{"status": "success", "result": {...}}`` shape so
    existing callers remain compatible.  Errors are returned as status=error
    without leaking exception text to the client.
    """
    if lists not in (1, 2, 3):
        return {"status": "error", "message": "lists参数错误，请传入1、2或3。"}
    try:
        response = requests.get(_HOME, timeout=timeout, headers={"User-Agent": _UA})
        response.raise_for_status()
        html_content = response.text
    except requests.RequestException as exc:
        logger.warning("Could not fetch Xinhuanet: %s", exc)
        return {"status": "error", "message": "获取新闻失败"}

    soup = BeautifulSoup(html_content, "html.parser")
    result: dict[str, Any] = {}

    headline_div = soup.find("div", id="headline")
    if headline_div:
        head_news = []
        for a_tag in headline_div.select(".part.bg-white a"):
            url = a_tag.get("href", "")
            title = a_tag.get_text(strip=True)
            if url and title:
                head_news.append({"title": title, "url": urljoin(_HOME, url)})
        result["head_news"] = head_news

    if lists == 1:
        return {"status": "success", "result": result}

    focus_div = soup.find("div", id="focusListNews")
    if focus_div:
        focus_news = {}
        for li in focus_div.find_all("li"):
            for a_tag in li.find_all("a"):
                url = a_tag.get("href", "")
                title = a_tag.get_text(strip=True)
                if url and title:
                    focus_news[urljoin(_HOME, url)] = title
        result["focus_news"] = focus_news

    if lists == 2:
        return {"status": "success", "result": result}

    depth_cont_div = soup.find("div", id="depth")
    if depth_cont_div:
        depth_news = {}
        depth_cont = depth_cont_div.select_one(".part.bg-white .depth-cont")
        if depth_cont:
            for list_div in depth_cont.select(".list.list-txt.dot"):
                for li in list_div.find_all("li"):
                    for a_tag in li.find_all("a"):
                        url = a_tag.get("href", "")
                        title = a_tag.get_text(strip=True)
                        if url and title:
                            depth_news[urljoin(_HOME, url)] = title
        result["depth_news"] = depth_news
    return {"status": "success", "result": result}


class NewsService:
    def __init__(self, config: Any):
        self.config = config
        self._lock = threading.Lock()
        self._cache: dict[str, Any] | None = None
        self._cached_at = 0.0
        self._error_at = 0.0

    def get_headline(self) -> dict[str, Any]:
        now = time.monotonic()
        ttl = float(self.config.get("NEWS_CACHE_SECONDS", 300))
        with self._lock:
            if self._cache is not None and now - self._cached_at < ttl:
                return self._cache
            # Avoid hammering the source after a failure (short error cache).
            if self._error_at and now - self._error_at < 30:
                return {"status": "error", "message": "获取新闻失败"}
        payload = fetch_xinhuanet(lists=1, timeout=float(self.config.get("NEWS_TIMEOUT_SECONDS", 8)))
        with self._lock:
            if payload.get("status") == "success":
                self._cache = payload
                self._cached_at = time.monotonic()
                self._error_at = 0.0
            else:
                self._error_at = time.monotonic()
        return payload
