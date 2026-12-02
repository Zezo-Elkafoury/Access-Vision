"""Shared domain contracts.

These models are the seam between every stage. The crawler emits `PageResult`,
the persister reads it, the graph reads `AiCandidate`, the report and the API
read `Finding`. Nothing infrastructural may be imported into this module.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class Severity(StrEnum):
    CRITICAL = "critical"
    SERIOUS = "serious"
    MODERATE = "moderate"
    MINOR = "minor"

    @property
    def rank(self) -> int:
        """Lower is worse. Useful for sorting."""
        return _SEVERITY_RANK[self]


_SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.SERIOUS: 1,
    Severity.MODERATE: 2,
    Severity.MINOR: 3,
}


class Source(StrEnum):
    """Where a finding came from.

    `ai` findings are kept structurally separate from rule-based ones all the
    way through the system and never become canonical without a human.
    """

    AXE = "axe"
    CUSTOM = "custom"
    AI = "ai"


class CheckId(StrEnum):
    ALT_QUALITY = "alt_quality"
    FOCUS_VISIBLE = "focus_visible"
    READING_ORDER = "reading_order"
    TEXT_IN_IMAGE = "text_in_image"


class Finding(BaseModel):
    """A single deterministic finding for one element on one page."""

    source: Source
    rule_id: str
    wcag: list[str] = Field(default_factory=list)
    severity: Severity
    title: str
    selector: str = ""
    element_key: str = ""
    dom_snippet: str | None = None
    node_html: str | None = None
    help_url: str | None = None
    raw: dict[str, Any] | None = None
    fingerprint: str | None = None


class AltContext(BaseModel):
    """Everything a vision model needs about an image's surroundings.

    Assembled deterministically from the DOM so the model is never asked to
    infer things that can be read directly.
    """

    alt: str = ""
    in_link: bool = False
    link_text: str = ""
    caption: str = ""
    surrounding_text: str = ""
    filename: str = ""
    role: str = ""
    width: int = 0
    height: int = 0


class AiCandidate(BaseModel):
    """An element that deterministic rules could not settle.

    Collected during the crawl and judged later, never inline.
    """

    check: CheckId
    selector: str
    element_key: str
    reason: str
    crop_path: str | None = None
    full_page_path: str | None = None
    image_hash: str | None = None
    dropped: bool = False
    context: dict[str, Any] = Field(default_factory=dict)


class Screenshots(BaseModel):
    full_page: str | None = None
    viewport: str | None = None


class PageTimings(BaseModel):
    load_ms: int = 0
    axe_ms: int = 0
    custom_ms: int = 0
    keyboard_ms: int = 0
    ai_ms: int = 0


class PageResult(BaseModel):
    url: str
    url_key: str
    status: int = 0
    duration_ms: int = 0
    screenshots: Screenshots = Field(default_factory=Screenshots)
    deterministic: list[Finding] = Field(default_factory=list)
    ai_candidates: list[AiCandidate] = Field(default_factory=list)
    ai_findings: list[AiFinding] = Field(default_factory=list)
    timings: PageTimings = Field(default_factory=PageTimings)
    # axe results that need human review rather than reporting. Counted, not
    # reported, so they never pollute precision.
    axe_incomplete: int = 0
    tool_versions: dict[str, str] = Field(default_factory=dict)
    error: str | None = None
    unstable: bool = False

    def counts_by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {s.value: 0 for s in Severity}
        for finding in self.deterministic:
            counts[finding.severity.value] += 1
        for finding in self.ai_findings:  # type: ignore[assignment]
            counts[finding.severity.value] += 1
        return counts


class ScanResult(BaseModel):
    """One crawl of one site. The portable artefact between stages."""

    schema_version: int = SCHEMA_VERSION
    site_name: str
    base_url: str
    started_at: datetime
    finished_at: datetime | None = None
    ai_mode: str = "on"
    pages: list[PageResult] = Field(default_factory=list)
    errored_pages: int = 0
    deferred_candidates: int = 0

    def total_findings(self) -> int:
        return sum(len(page.deterministic) for page in self.pages)

    def counts_by_severity(self) -> dict[str, int]:
        counts: dict[str, int] = {s.value: 0 for s in Severity}
        for page in self.pages:
            for finding in page.deterministic:
                counts[finding.severity.value] += 1
        return counts


class AiFinding(BaseModel):
    """A single AI-generated finding for one element on one page.

    Kept structurally separate from deterministic findings. Never becomes a
    canonical issue without human review (C10).
    """

    source: Source = Source.AI
    check: str
    selector: str
    element_key: str
    wcag: list[str] = Field(default_factory=list)
    severity: Severity
    title: str
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    model: str
    attempts: int = 1
    raw: dict[str, Any] | None = None


class AiUsage(BaseModel):
    """Request and cost budget tracking for AI calls.

    Hard limits prevent runaway API spend on the free tier.
    """

    requests: int = 0
    cost_usd: float = 0.0
    by_model: dict[str, int] = Field(default_factory=dict)
    by_mode: dict[str, int] = Field(default_factory=dict)

    def within_budget(self, max_cost_usd: float) -> bool:
        return self.cost_usd < max_cost_usd
