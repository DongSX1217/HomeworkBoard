"""Static file browser, preview/download and (restricted) uploads.

Security model
--------------
* The whole ``static/`` tree is browsable/downloadable only for logged-in users.
* A tiny allow-list (basic CSS/JS/favicon) stays public so the homepage, login
  page and error page can render for anonymous visitors.
* Every path is resolved inside ``static/``; traversal, drive letters, NULs,
  backslashes and escaping symlinks are rejected.
* HTML/SVG are served inline for previews only with a restrictive
  ``Content-Security-Policy: sandbox`` so uploaded/static HTML cannot run scripts
  with the site's origin.
* New uploads are confined to ``static/uploads/`` and never overwrite site
  assets; filenames and subdirectories are sanitised.
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import current_app, url_for

from ..storage import DataPaths
from .audit import AuditLogger

logger = logging.getLogger(__name__)

IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "bmp", "ico", "avif", "svg"}
TEXT_EXTS = {
    "txt", "md", "markdown", "csv", "tsv", "json", "xml", "yaml", "yml", "log",
    "ini", "cfg", "conf", "toml", "env", "py", "js", "mjs", "cjs", "ts", "css",
    "scss", "less", "sql", "sh", "bat", "cmd", "ps1", "java", "c", "h", "cpp",
    "hpp", "go", "rs", "rb", "php", "vue", "svelte", "gitignore", "properties",
}
HTML_EXTS = {"html", "htm", "xhtml"}
PDF_EXTS = {"pdf"}
AUDIO_EXTS = {"mp3", "wav", "ogg", "oga", "m4a", "flac", "aac"}
VIDEO_EXTS = {"mp4", "m4v", "webm", "ogv", "mov"}

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}


def human_size(num_bytes: int | float) -> str:
    size = float(num_bytes or 0)
    if size < 1024:
        return f"{int(size)} Bytes"
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1024.0
        if size < 1024 or unit == "TB":
            return f"{size:.2f} {unit}"
    return f"{size:.2f} TB"


class InvalidPath(ValueError):
    pass


class FileService:
    def __init__(self, paths: DataPaths, config: Any):
        self.paths = paths
        self.config = config
        self.root = Path(config["STATIC_DIR"]).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ path safety
    def _normalize_parts(self, rel_path: str | None) -> list[str]:
        if rel_path is None:
            return []
        if not isinstance(rel_path, str):
            raise InvalidPath("invalid path")
        if "\x00" in rel_path or "\\" in rel_path:
            raise InvalidPath("invalid path")
        rel_path = rel_path.strip()
        while rel_path.startswith("/"):
            rel_path = rel_path[1:]
        if rel_path.startswith("./"):
            rel_path = rel_path[2:]
        parts = [part for part in rel_path.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            raise InvalidPath("parent traversal")
        if any(":" in part for part in parts):
            raise InvalidPath("drive or stream syntax")
        return parts

    def resolve(self, rel_path: str | None) -> Path:
        parts = self._normalize_parts(rel_path)
        candidate = (self.root.joinpath(*parts)).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise InvalidPath("path escapes static root")
        return candidate

    def relative(self, path: Path) -> str:
        return path.resolve().relative_to(self.root).as_posix()

    # ------------------------------------------------------------ public assets
    @staticmethod
    def _prefix_matches(asset: str, prefix: str) -> bool:
        prefix = prefix.strip().lstrip("/")
        if not prefix:
            return False
        if prefix.endswith("/"):
            return asset.startswith(prefix)
        return asset == prefix or asset.startswith(prefix + "/")

    def public_asset_prefixes(self) -> tuple[str, ...]:
        prefixes: list[str] = []
        extra = self.config.get("EXTRA_PUBLIC_ASSETS", "")
        if isinstance(extra, str):
            prefixes.extend(part.strip() for part in extra.split(",") if part.strip())
        # Restore public homework board: add its legacy assets to the allow-list.
        if not self.config.get("HOMEWORK_MAINTENANCE", True) and not self.config.get("HOMEWORK_REQUIRE_LOGIN", False):
            prefixes.extend(self.config.get("HOMEWORK_PUBLIC_ASSET_PREFIXES", ()) or ())
        return tuple(prefixes)

    def is_public_asset(self, rel_path: str | None) -> bool:
        """Whether an anonymous visitor may load this static asset."""
        try:
            parts = self._normalize_parts(rel_path)
        except InvalidPath:
            return False
        asset = "/".join(parts)
        if not asset:
            return False
        public = self.config.get("PUBLIC_ASSETS", frozenset())
        if asset in public:
            return True
        return any(self._prefix_matches(asset, prefix) for prefix in self.public_asset_prefixes())

    # ------------------------------------------------------------ listing
    def _file_item(self, rel_path: str, stat_result: os.stat_result) -> dict[str, Any]:
        name = rel_path.rsplit("/", 1)[-1]
        ext = Path(name).suffix.lower().lstrip(".")
        preview_kind = self.preview_kind(ext)
        return {
            "type": "file",
            "name": name,
            "rel_path": rel_path,
            "ext": ext,
            "size": int(stat_result.st_size),
            "size_display": human_size(stat_result.st_size),
            "modified": datetime.fromtimestamp(stat_result.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "is_previewable": preview_kind != "none",
            "preview_url": url_for("files.preview", relpath=rel_path) if preview_kind != "none" else None,
            "download_url": url_for("files.download", relpath=rel_path),
            "raw_url": url_for("files.raw", relpath=rel_path),
        }

    def _breadcrumbs(self, parts: list[str], last_is_file: bool = False) -> list[dict[str, Any]]:
        crumbs: list[dict[str, Any]] = [{"name": "全部文件", "url": url_for("files.browser")}]
        accumulated: list[str] = []
        for index, part in enumerate(parts):
            accumulated.append(part)
            is_last = index == len(parts) - 1
            if is_last:
                crumbs.append({"name": part, "url": None})
            else:
                crumbs.append({"name": part, "url": url_for("files.browser", path="/".join(accumulated))})
        if not parts:
            crumbs[0]["url"] = None
        return crumbs

    def browser_context(self, rel_path: str | None = None) -> dict[str, Any]:
        parts = self._normalize_parts(rel_path)
        target = self.resolve(rel_path)
        if not target.exists() or not target.is_dir():
            raise FileNotFoundError("directory not found")

        items: list[dict[str, Any]] = []
        dir_count = 0
        file_count = 0
        try:
            with os.scandir(target) as iterator:
                entries = list(iterator)
        except OSError as exc:
            raise FileNotFoundError("directory unreadable") from exc

        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                rel = self.relative(Path(entry.path))
                if entry.is_dir(follow_symlinks=False):
                    try:
                        with os.scandir(entry.path) as child_iterator:
                            child_count = sum(1 for _ in child_iterator)
                    except OSError:
                        child_count = 0
                    items.append(
                        {
                            "type": "directory",
                            "name": entry.name,
                            "rel_path": rel,
                            "url": url_for("files.browser", path=rel),
                            "item_count": child_count,
                        }
                    )
                    dir_count += 1
                elif entry.is_file(follow_symlinks=False):
                    items.append(self._file_item(rel, entry.stat(follow_symlinks=False)))
                    file_count += 1
            except OSError:
                continue

        items.sort(key=lambda item: (item["type"] != "directory", item["name"].casefold()))

        if not parts:
            parent_url = None
        elif len(parts) == 1:
            parent_url = url_for("files.browser")
        else:
            parent_url = url_for("files.browser", path="/".join(parts[:-1]))

        return {
            "items": items,
            "breadcrumbs": self._breadcrumbs(parts),
            "parent_url": parent_url,
            "current_rel": "/".join(parts),
            "current_path": "/" + "/".join(parts) if parts else "/",
            "file_count": file_count,
            "directory_count": dir_count,
        }

    def api_list(self, rel_path: str | None = None) -> list[dict[str, Any]]:
        return self.browser_context(rel_path)["items"]

    # ------------------------------------------------------------ preview
    @staticmethod
    def preview_kind(ext: str) -> str:
        ext = (ext or "").lower().lstrip(".")
        if ext in IMAGE_EXTS:
            return "image"
        if ext in PDF_EXTS:
            return "pdf"
        if ext in HTML_EXTS:
            return "html"
        if ext in AUDIO_EXTS:
            return "audio"
        if ext in VIDEO_EXTS:
            return "video"
        if ext in TEXT_EXTS:
            return "text"
        return "none"

    @staticmethod
    def _decode_text(blob: bytes) -> str:
        for encoding in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
            try:
                return blob.decode(encoding)
            except UnicodeDecodeError:
                continue
        return blob.decode("utf-8", errors="replace")

    def _read_text_preview(self, path: Path) -> str:
        limit = int(self.config.get("TEXT_PREVIEW_LIMIT_BYTES", 512 * 1024))
        with open(path, "rb") as handle:
            blob = handle.read(limit + 1)
        truncated = len(blob) > limit
        blob = blob[:limit]
        text = self._decode_text(blob)
        if truncated:
            text += "\n\n…（文件较大，在线预览仅显示开头部分，请下载查看完整内容）"
        return text

    def preview_context(self, rel_path: str) -> dict[str, Any]:
        parts = self._normalize_parts(rel_path)
        if not parts:
            raise InvalidPath("file path required")
        target = self.resolve(rel_path)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError("file not found")
        rel = self.relative(target)
        stat_result = target.stat()
        ext = target.suffix.lower().lstrip(".")
        kind = self.preview_kind(ext)
        mime_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if kind in {"text", "html"}:
            mime_type = "text/html; charset=utf-8" if kind == "html" else "text/plain; charset=utf-8"
        text_content = self._read_text_preview(target) if kind in {"text", "html"} else ""

        parent_parts = parts[:-1]
        if not parent_parts:
            parent_url = url_for("files.browser")
        else:
            parent_url = url_for("files.browser", path="/".join(parent_parts))

        return {
            "file_name": target.name,
            "rel_path": rel,
            "file_ext": ext,
            "mime_type": mime_type,
            "size": int(stat_result.st_size),
            "size_display": human_size(stat_result.st_size),
            "modified": datetime.fromtimestamp(stat_result.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "preview_kind": kind,
            "is_previewable": kind != "none",
            "text_content": text_content,
            "raw_url": url_for("files.raw", relpath=rel),
            "download_url": url_for("files.download", relpath=rel),
            "parent_url": parent_url,
            "breadcrumbs": self._breadcrumbs(parts, last_is_file=True),
        }

    def file_for_response(self, rel_path: str) -> tuple[Path, str, str]:
        """Return (path, name, extension) for raw/download responses."""
        target = self.resolve(rel_path)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError("file not found")
        return target, target.name, target.suffix.lower().lstrip(".")

    def inline_security_headers(self, ext: str) -> dict[str, str]:
        headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
        if ext in HTML_EXTS or ext == "svg" or ext == "xml":
            # Sandbox: unique opaque origin, no scripts.  HTML/SVG can only render
            # passive content (inline styles and same-site images) inside previews.
            headers["Content-Security-Policy"] = (
                "sandbox; default-src 'none'; img-src 'self' data: blob:; "
                "style-src 'unsafe-inline'; font-src 'self' data:; media-src 'self'"
            )
        elif ext in PDF_EXTS:
            headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        return headers


@dataclass
class UploadResult:
    success: bool
    message: str
    filename: str = ""
    rel_path: str = ""
    size: int = 0
    size_display: str = ""
    status: int = 200


class UploadService:
    def __init__(self, paths: DataPaths, config: Any, audit: AuditLogger):
        self.paths = paths
        self.config = config
        self.audit = audit
        self.static_root = Path(config["STATIC_DIR"]).resolve()
        self.subdir_name = str(config.get("UPLOAD_SUBDIR", "uploads")).strip("/") or "uploads"
        self.upload_root = (self.static_root / self.subdir_name).resolve()
        self.upload_root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ naming
    @staticmethod
    def _sanitize_segment(segment: str, max_length: int = 60) -> str:
        segment = unicodedata.normalize("NFKC", segment)
        segment = "".join(ch for ch in segment if ord(ch) >= 32)
        segment = re.sub(r"[^\w\- .()\[\]\u4e00-\u9fff]", "_", segment, flags=re.UNICODE)
        segment = re.sub(r"\s+", " ", segment).strip(" .")
        if not segment:
            return ""
        if segment.split(".")[0].upper() in _WINDOWS_RESERVED:
            segment = "_" + segment
        return segment[:max_length].rstrip(" .")

    def sanitize_subdir(self, raw: str | None) -> list[str]:
        if not raw:
            return []
        raw = str(raw).replace("\\", "/").strip("/")
        if "\x00" in raw:
            raise InvalidPath("invalid upload path")
        parts: list[str] = []
        for segment in raw.split("/"):
            segment = segment.strip()
            if not segment or segment == ".":
                continue
            if segment == ".." or ":" in segment:
                raise InvalidPath("invalid upload path")
            safe = self._sanitize_segment(segment)
            if safe:
                parts.append(safe)
        return parts

    def sanitize_filename(self, raw_name: str | None) -> str:
        raw_name = (raw_name or "").replace("\\", "/")
        raw_name = raw_name.rsplit("/", 1)[-1].strip()
        raw_name = unicodedata.normalize("NFKC", raw_name)
        raw_name = "".join(ch for ch in raw_name if ord(ch) >= 32)
        stem, ext = os.path.splitext(raw_name)
        stem = self._sanitize_segment(stem, max_length=90) or "file"
        ext = re.sub(r"[^A-Za-z0-9]", "", ext.lstrip("."))[:12]
        candidate = f"{stem}.{ext}" if ext else stem
        if candidate.split(".")[0].upper() in _WINDOWS_RESERVED:
            candidate = "_" + candidate
        return candidate

    # ------------------------------------------------------------ quota
    def monthly_usage(self, name: str, student_id: str) -> int:
        current_month = datetime.now().strftime("%Y-%m")
        total = 0
        for entry in self.audit.upload_logs():
            if entry.get("user_name") != name or str(entry.get("user_id")) != str(student_id):
                continue
            timestamp = str(entry.get("timestamp", ""))
            try:
                when = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            if when.strftime("%Y-%m") == current_month:
                try:
                    total += int(entry.get("file_size", 0) or 0)
                except (TypeError, ValueError):
                    continue
        return total

    # ------------------------------------------------------------ save
    def save(self, file_storage, upload_path: str | None, user: dict[str, str], ip: str) -> UploadResult:
        if file_storage is None or not getattr(file_storage, "filename", ""):
            return UploadResult(False, "没有选择文件", status=400)

        try:
            subdirs = self.sanitize_subdir(upload_path)
        except InvalidPath:
            return UploadResult(False, "上传路径不合法，请使用 static/uploads/ 下的相对子目录。", status=400)

        target_dir = (self.upload_root.joinpath(*subdirs)).resolve()
        if target_dir != self.upload_root and self.upload_root not in target_dir.parents:
            return UploadResult(False, "上传路径不合法。", status=400)

        filename = self.sanitize_filename(file_storage.filename)
        if not filename:
            return UploadResult(False, "文件名不合法。", status=400)

        # Determine size without loading the whole file into memory.
        stream = file_storage.stream
        try:
            stream.seek(0, os.SEEK_END)
            file_size = int(stream.tell())
            stream.seek(0)
        except (OSError, AttributeError):
            return UploadResult(False, "无法读取上传文件。", status=400)

        max_bytes = int(self.config.get("MAX_UPLOAD_BYTES", 1536 * 1024 * 1024))
        if file_size > max_bytes:
            return UploadResult(False, f"文件大小超过 {human_size(max_bytes)} 限制。", status=413)

        quota = int(self.config.get("MONTHLY_UPLOAD_QUOTA_BYTES", 2 * 1024 * 1024 * 1024))
        used = self.monthly_usage(user["name"], user["student_id"])
        if used + file_size > quota:
            remaining = max(0, quota - used)
            return UploadResult(
                False,
                f"本月上传配额不足。您本月还可上传 {human_size(remaining)}。",
                status=400,
            )

        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            stem, ext = os.path.splitext(filename)
            candidate = filename
            counter = 1
            while (target_dir / candidate).exists():
                candidate = f"{stem}_{counter}{ext}"
                counter += 1
            destination = target_dir / candidate
            # Re-check the final resolved destination stays inside uploads.
            if destination.resolve().parent != target_dir:
                return UploadResult(False, "文件名不合法。", status=400)
            file_storage.save(str(destination))
        except OSError as exc:
            logger.exception("Upload failed: %s", exc)
            return UploadResult(False, "文件保存失败，请稍后重试。", status=500)

        subdir = "/".join(subdirs)
        rel_path = "/".join(part for part in [self.subdir_name, subdir, candidate] if part)
        try:
            self.audit.upload(
                filename=candidate,
                upload_path=(subdir + "/") if subdir else "",
                file_size=file_size,
                user_name=user["name"],
                user_id=user["student_id"],
                ip_address=ip,
            )
        except OSError:
            logger.exception("Could not write upload log")

        return UploadResult(
            True,
            f"文件上传成功！文件名: {candidate}，大小: {human_size(file_size)}",
            filename=candidate,
            rel_path=rel_path,
            size=file_size,
            size_display=human_size(file_size),
            status=200,
        )

    def preview_url(self, rel_path: str) -> str:
        return url_for("files.preview", relpath=rel_path)
