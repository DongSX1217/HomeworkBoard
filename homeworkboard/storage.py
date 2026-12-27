"""Small, dependency-free persistence helpers.

The project historically stored its state as JSON files under ``data/``.  To keep
existing data and deployment simple we keep that format, but make writes atomic
and serialise access with per-file locks.  This is sufficient for the site's
single-process deployment; when running multiple workers, use a shared database
instead (documented in README).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}
_WRITE_LOCKS_GUARD = threading.Lock()
_WRITE_LOCKS: dict[str, threading.Lock] = {}


def _path_key(path: Path) -> str:
    return str(path.resolve())


def path_lock(path: Path) -> threading.RLock:
    key = _path_key(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _append_lock(path: Path) -> threading.Lock:
    key = _path_key(path)
    with _WRITE_LOCKS_GUARD:
        lock = _WRITE_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _WRITE_LOCKS[key] = lock
        return lock


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def atomic_write_text(path: Path, text: str) -> None:
    """Write *text* to *path* atomically (temp file + os.replace)."""
    ensure_dir(path.parent)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def append_json_line(path: Path, entry: dict[str, Any]) -> None:
    """Append one JSON object as a line to a log file (thread-safe)."""
    ensure_dir(path.parent)
    line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
    with _append_lock(path):
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)


def read_json_lines(path: Path) -> list[dict[str, Any]]:
    """Read JSON-lines, silently skipping malformed/blank lines."""
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    entries.append(item)
    except OSError as exc:
        logger.warning("Could not read log %s: %s", path, exc)
    return entries


class JsonFile:
    """A JSON document with locked read/atomic write/update helpers."""

    def __init__(self, path: str | os.PathLike[str], default_factory: Callable[[], Any]):
        self.path = Path(path)
        self._default_factory = default_factory

    def _default(self) -> Any:
        return self._default_factory()

    def _read_unlocked(self) -> Any:
        if not self.path.exists():
            return self._default()
        try:
            with open(self.path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Could not read JSON file %s: %s", self.path, exc)
            return self._default()

    def _write_unlocked(self, data: Any) -> None:
        text = json.dumps(data, ensure_ascii=False, indent=2)
        atomic_write_text(self.path, text)

    def read(self) -> Any:
        with path_lock(self.path):
            return self._read_unlocked()

    def write(self, data: Any) -> None:
        with path_lock(self.path):
            self._write_unlocked(data)

    def update(self, mutator: Callable[[Any], Any]) -> Any:
        """Atomically apply *mutator*.

        The callable receives the current value and returns the replacement.
        Returning ``None`` keeps the (possibly mutated in place) original.
        """
        with path_lock(self.path):
            data = self._read_unlocked()
            replacement = mutator(data)
            if replacement is not None:
                data = replacement
            self._write_unlocked(data)
            return data

    def ensure(self, initial: Any = None) -> Any:
        """Create the file with *initial* if it does not exist yet."""
        with path_lock(self.path):
            if self.path.exists():
                return self._read_unlocked()
            data = self._default() if initial is None else initial
            self._write_unlocked(data)
            return data


class TextFile:
    """A UTF-8 text document (AI prompts) with locked atomic writes."""

    def __init__(self, path: str | os.PathLike[str], default: str = ""):
        self.path = Path(path)
        self._default = default

    def read(self) -> str:
        with path_lock(self.path):
            try:
                return self.path.read_text(encoding="utf-8")
            except OSError:
                return self._default

    def write(self, text: str) -> None:
        with path_lock(self.path):
            atomic_write_text(self.path, text)


class DataPaths:
    """Convenience accessors for all data files used by services."""

    def __init__(self, data_dir: str, log_dir: str, static_dir: str):
        self.data_dir = Path(data_dir)
        self.log_dir = Path(log_dir)
        self.static_dir = Path(static_dir)
        ensure_dir(self.data_dir)
        ensure_dir(self.log_dir)

    def data(self, name: str) -> Path:
        return self.data_dir / name

    def log(self, name: str) -> Path:
        return self.log_dir / name

    def static(self, name: str = "") -> Path:
        return self.static_dir / name if name else self.static_dir
