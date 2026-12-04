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


def _load_all(store_file: Path) -> list[dict]:
    if not store_file.is_file():
        return []
    try:
        return json.loads(store_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _save_all(store_file: Path, threads: list[dict]) -> None:
    store_file.parent.mkdir(parents=True, exist_ok=True)
    store_file.write_text(json.dumps(threads, indent=2, default=str), encoding="utf-8")


class ReviewStore:
    """CRUD operations for review threads backed by a JSON file."""

    def __init__(self, store_file: Path | None = None) -> None:
        # Resolved at call time so tests can redirect the default store.
        self.store_file = store_file if store_file is not None else STORE_FILE

    def add(self, thread: ReviewThread) -> None:
        threads = _load_all(self.store_file)
        threads.append(thread.model_dump(mode="json"))
        _save_all(self.store_file, threads)

    def get(self, thread_id: str) -> ReviewThread | None:
        threads = _load_all(self.store_file)
        for data in threads:
            if data.get("thread_id") == thread_id:
                return ReviewThread.model_validate(data)
        return None

    def list_pending(self) -> list[ReviewThread]:
        threads = _load_all(self.store_file)
        return [
            ReviewThread.model_validate(data) for data in threads if data.get("status") == "pending"
        ]

    def list_all(self) -> list[ReviewThread]:
        threads = _load_all(self.store_file)
        return [ReviewThread.model_validate(data) for data in threads]

    def update(self, thread: ReviewThread) -> None:
        threads = _load_all(self.store_file)
        for i, data in enumerate(threads):
            if data.get("thread_id") == thread.thread_id:
                threads[i] = thread.model_dump(mode="json")
                _save_all(self.store_file, threads)
                return
        raise KeyError(f"thread {thread.thread_id} not found")

    def delete(self, thread_id: str) -> None:
        threads = _load_all(self.store_file)
        threads = [t for t in threads if t.get("thread_id") != thread_id]
        _save_all(self.store_file, threads)

    def count_by_status(self) -> dict[str, int]:
        threads = _load_all(self.store_file)
        counts: dict[str, int] = {"pending": 0, "accepted": 0, "rejected": 0}
        for data in threads:
            status = data.get("status", "pending")
            counts[status] = counts.get(status, 0) + 1
        return counts
