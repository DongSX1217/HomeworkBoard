"""Allow-list HTML sanitisation for user/AI-provided rich text.

Used for class submissions and notices.  Only a small set of formatting tags is
kept; scripts, styles, event handlers, iframes and dangerous URL schemes are
removed.  Newlines in text nodes become ``<br>`` so plain-text submissions keep
their line breaks when rendered as HTML.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from bs4.element import Comment, Doctype, NavigableString

ALLOWED_TAGS = {
    "b", "strong", "i", "em", "u", "s", "del", "strike",
    "br", "p", "div", "span", "ul", "ol", "li", "blockquote",
    "code", "pre", "a", "img", "h1", "h2", "h3", "h4", "hr",
}

# Tags whose entire subtree is dropped (not unwrapped).
FORBIDDEN_TAGS = {
    "script", "style", "iframe", "object", "embed", "applet", "form", "input",
    "button", "textarea", "select", "option", "meta", "link", "base", "title",
    "template", "noscript", "svg", "math", "audio", "video", "source", "track",
    "canvas", "frame", "frameset", "marquee", "blink", "portal",
}


def _safe_url(value: str | None, allow_mailto: bool = False) -> str | None:
    if not value:
        return None
    value = value.strip()
    if not value or any(ord(ch) < 32 for ch in value):
        return None
    if value.startswith("/") and not value.startswith("//"):
        return value
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    scheme = (parts.scheme or "").lower()
    if scheme in {"http", "https"} and parts.netloc:
        return value
    if allow_mailto and scheme == "mailto" and parts.path:
        return value
    return None


def _clean_attributes(tag) -> None:
    name = tag.name.lower()
    if name == "a":
        href = _safe_url(tag.get("href"), allow_mailto=True)
        title = tag.get("title")
        tag.attrs = {}
        if href:
            tag["href"] = href
            tag["target"] = "_blank"
            tag["rel"] = "noopener noreferrer"
        if isinstance(title, str) and title.strip():
            tag["title"] = title.strip()[:200]
    elif name == "img":
        src = _safe_url(tag.get("src"))
        alt = tag.get("alt")
        tag.attrs = {}
        if src:
            tag["src"] = src
            tag["alt"] = alt.strip()[:200] if isinstance(alt, str) and alt.strip() else ""
            tag["loading"] = "lazy"
            tag["decoding"] = "async"
            tag["style"] = "max-width:100%;height:auto;"
        else:
            tag.decompose()
    else:
        tag.attrs = {}


def _convert_newlines(soup: BeautifulSoup) -> None:
    for node in list(soup.find_all(string=True)):
        if isinstance(node, (Comment, Doctype)):
            node.extract()
            continue
        if not isinstance(node, NavigableString):
            continue
        parent = node.parent
        if parent is not None and getattr(parent, "name", "") in {"pre", "code"}:
            continue
        text = str(node).replace("\r\n", "\n").replace("\r", "\n")
        if "\n" not in text:
            continue
        parts = text.split("\n")
        replacements = []
        for index, part in enumerate(parts):
            if part:
                replacements.append(NavigableString(part))
            if index < len(parts) - 1:
                replacements.append(soup.new_tag("br"))
        if replacements:
            node.replace_with(*replacements)


def sanitize_html(value: str | None) -> str:
    """Return a safe HTML fragment for untrusted rich text."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if not value:
        return ""
    try:
        soup = BeautifulSoup(value, "html.parser")
    except Exception:
        return ""

    for tag in list(soup.find_all(True)):
        if getattr(tag, "parent", None) is None:
            continue
        name = tag.name.lower()
        if name in FORBIDDEN_TAGS:
            tag.decompose()
            continue
        if name not in ALLOWED_TAGS:
            tag.unwrap()
            continue
        _clean_attributes(tag)
        if getattr(tag, "parent", None) is None:
            continue

    _convert_newlines(soup)
    # ``html.parser`` keeps stray text; the fragment is ready to render inline.
    return str(soup).strip()
