"""File-based store for review threads.

Threads are persisted as a JSON list in ``.accessvision/review_threads.json``
under the project root. This keeps the review loop working without a database.
"""

from __future__ import annotations

import json
from pathlib import Path

from accessvision.core.paths import project_root
from accessvision.review.threads import ReviewThread

STORE_DIR = project_root() / ".accessvision"
STORE_FILE = STORE_DIR / "review_threads.json"


def _load_all() -> list[dict]:
    if not STORE_FILE.is_file():
        return []
    try:
        return json.loads(STORE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _save_all(threads: list[dict]) -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    STORE_FILE.write_text(json.dumps(threads, indent=2, default=str), encoding="utf-8")


class ReviewStore:
    """CRUD operations for review threads backed by a JSON file."""

    def __init__(self, store_file: Path = STORE_FILE) -> None:
        self.store_file = store_file

    def add(self, thread: ReviewThread) -> None:
        threads = _load_all()
        threads.append(thread.model_dump(mode="json"))
        _save_all(threads)

    def get(self, thread_id: str) -> ReviewThread | None:
        threads = _load_all()
        for data in threads:
            if data.get("thread_id") == thread_id:
                return ReviewThread.model_validate(data)
        return None

    def list_pending(self) -> list[ReviewThread]:
        threads = _load_all()
        return [
            ReviewThread.model_validate(data) for data in threads if data.get("status") == "pending"
        ]

    def list_all(self) -> list[ReviewThread]:
        threads = _load_all()
        return [ReviewThread.model_validate(data) for data in threads]

    def update(self, thread: ReviewThread) -> None:
        threads = _load_all()
        for i, data in enumerate(threads):
            if data.get("thread_id") == thread.thread_id:
                threads[i] = thread.model_dump(mode="json")
                _save_all(threads)
                return
        raise KeyError(f"thread {thread.thread_id} not found")

    def delete(self, thread_id: str) -> None:
        threads = _load_all()
        threads = [t for t in threads if t.get("thread_id") != thread_id]
        _save_all(threads)

    def count_by_status(self) -> dict[str, int]:
        threads = _load_all()
        counts: dict[str, int] = {"pending": 0, "accepted": 0, "rejected": 0}
        for data in threads:
            status = data.get("status", "pending")
            counts[status] = counts.get(status, 0) + 1
        return counts
