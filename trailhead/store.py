"""Versioned JSON task store with atomic saves.

Format v1::

    {"version": 1, "next_id": N, "tasks": [{"id": int, "title": str, "done": bool,
    "priority": 1-3 (optional)}]}

A missing file is an empty store with ``next_id`` 1. ``next_id`` only grows,
so task IDs are never reused. Invalid data raises ``StoreError`` and the file
is never modified by ``load``.
"""

import hashlib
import json
import os
import tempfile

VERSION = 1


class StoreError(Exception):
    """Raised when the store file is invalid or cannot be saved."""


class _Store(dict):
    """A store dict that remembers the file content it was loaded from."""

    fingerprint = None


def _empty():
    return _Store(version=VERSION, next_id=1, tasks=[])


def _digest(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()


def _read_bytes(path):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate(data):
    if not isinstance(data, dict):
        raise StoreError("store must be a JSON object")
    version = data.get("version")
    if version is None:
        raise StoreError("store is missing a version")
    if not _is_int(version) or version != VERSION:
        raise StoreError(f"unsupported store version: {version!r}")
    next_id = data.get("next_id")
    tasks = data.get("tasks")
    if not _is_int(next_id) or next_id < 1:
        raise StoreError("next_id must be a positive integer")
    if not isinstance(tasks, list):
        raise StoreError("tasks must be a list")
    seen = set()
    for task in tasks:
        if not isinstance(task, dict):
            raise StoreError("each task must be an object")
        task_id = task.get("id")
        if not _is_int(task_id) or task_id < 1 or task_id >= next_id:
            raise StoreError("task id must be a positive integer below next_id")
        if task_id in seen:
            raise StoreError(f"duplicate task id: {task_id}")
        seen.add(task_id)
        if not isinstance(task.get("title"), str):
            raise StoreError("task title must be a string")
        if not isinstance(task.get("done"), bool):
            raise StoreError("task done must be a boolean")
        if "priority" in task:
            priority = task["priority"]
            if not _is_int(priority) or not 1 <= priority <= 3:
                raise StoreError("task priority must be an integer from 1 to 3")
    return data


def load(path):
    """Return the store at ``path``; a missing file yields an empty store."""
    try:
        raw = _read_bytes(path)
        if raw is None:
            return _empty()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise StoreError(f"cannot read {path}: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise StoreError(f"invalid JSON in {path}: {exc}") from exc
    _validate(data)
    loaded = _Store(data)
    loaded.fingerprint = _digest(raw)
    return loaded


def save(path, data):
    """Atomically write ``data`` to ``path`` via a same-directory temp file.

    Data returned by ``load`` is rejected if the file changed since it was
    read (best-effort detection, not locking).
    """
    _validate(data)
    tracked = isinstance(data, _Store)
    if tracked:
        try:
            current = _digest(_read_bytes(path))
        except OSError as exc:
            raise StoreError(f"cannot save {path}: {exc}") from exc
        if current != data.fingerprint:
            raise StoreError("store changed since it was read")
    directory = os.path.dirname(os.path.abspath(path))
    try:
        fd, tmp_path = tempfile.mkstemp(
            dir=directory, prefix=".trailhead-", suffix=".tmp"
        )
    except OSError as exc:
        raise StoreError(f"cannot save {path}: {exc}") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        if tracked:
            data.fingerprint = _digest(_read_bytes(path))
    except BaseException as exc:
        try:
            os.unlink(tmp_path)
        except FileNotFoundError:
            pass
        if isinstance(exc, OSError):
            raise StoreError(f"cannot save {path}: {exc}") from exc
        raise


def add_task(data, title, priority=None):
    """Append a not-done task to ``data`` and return it.

    ``priority`` (1-3) is stored only when given.
    """
    task = {"id": data["next_id"], "title": title, "done": False}
    if priority is not None:
        task["priority"] = priority
    data["tasks"].append(task)
    data["next_id"] += 1
    return task


def complete_task(data, task_id):
    """Mark a task done; return True if it changed. Unknown IDs raise StoreError."""
    for task in data["tasks"]:
        if task["id"] == task_id:
            if task["done"]:
                return False
            task["done"] = True
            return True
    raise StoreError(f"no such task: {task_id}")


def reopen_task(data, task_id):
    """Mark a task incomplete; return True if it changed. Unknown IDs raise StoreError."""
    for task in data["tasks"]:
        if task["id"] == task_id:
            if not task["done"]:
                return False
            task["done"] = False
            return True
    raise StoreError(f"no such task: {task_id}")


def edit_task(data, task_id, title):
    """Set a task's title; return True if it changed. Unknown IDs raise StoreError."""
    for task in data["tasks"]:
        if task["id"] == task_id:
            if task["title"] == title:
                return False
            task["title"] = title
            return True
    raise StoreError(f"no such task: {task_id}")
