"""Review thread model for human adjudication of AI findings.

Each AI finding that needs human review becomes a ``ReviewThread``. The thread
tracks the thread ID, the finding details, and the adjudication state
(pending / accepted / rejected). Accepted threads are promoted to canonical
issues; rejected threads record a reason.

Threads are stored in a JSON file under ``.accessvision/review_threads.json``
so the review loop works without a database.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from accessvision.core.schema import Severity


class ThreadStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ReviewThread(BaseModel):
    """A single AI finding awaiting human adjudication."""

    thread_id: str
    page_url: str
    selector: str
    element_key: str = ""
    check: str
    wcag: list[str] = Field(default_factory=list)
    severity: Severity
    title: str
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    model: str
    attempts: int = 1
    raw: dict[str, Any] | None = None
    status: ThreadStatus = ThreadStatus.PENDING
    rejection_reason: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    resolved_at: datetime | None = None

    @classmethod
    def from_ai_finding(
        cls,
        *,
        thread_id: str,
        page_url: str,
        finding: dict,
    ) -> ReviewThread:
        """Build a ReviewThread from an AiFinding-compatible dict."""
        return cls(
            thread_id=thread_id,
            page_url=page_url,
            selector=finding["selector"],
            element_key=finding.get("element_key", ""),
            check=finding.get("check", ""),
            wcag=finding.get("wcag", []),
            severity=Severity(finding.get("severity", Severity.MODERATE)),
            title=finding.get("title", "AI judgement"),
            confidence=finding.get("confidence", 0.0),
            reasoning=finding.get("reasoning", ""),
            model=finding.get("model", "unknown"),
            attempts=finding.get("attempts", 1),
            raw=finding.get("raw"),
        )

    def accept(self) -> None:
        """Mark the thread as accepted (promoted to canonical issue)."""
        self.status = ThreadStatus.ACCEPTED
        self.resolved_at = datetime.now(UTC)
        self.rejection_reason = None

    def reject(self, reason: str = "") -> None:
        """Mark the thread as rejected with an optional reason."""
        self.status = ThreadStatus.REJECTED
        self.resolved_at = datetime.now(UTC)
        self.rejection_reason = reason or None

    def is_pending(self) -> bool:
        return self.status == ThreadStatus.PENDING
