"""LangGraph state type for the alt-text adjudication graph.

The state flows through nodes: init → gate → judge → collect → save.
Each node reads and updates a subset of the state.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict

from accessvision.core.schema import AiCandidate, ScanResult
from accessvision.vision.budget import AiBudget


class GraphState(TypedDict):
    """Mutable state carried between graph nodes."""

    # Input
    scan: ScanResult
    # (page_index, candidate) tuples so findings can be attached to the right page.
    candidates: list[tuple[int, AiCandidate]]
    ai_mode: str  # "on" | "degraded" | "offline"
    provider: str  # "gemini" | "fake"
    model: str
    # Resolved from `.env` by the CLI; never read os.environ inside a node.
    api_key: NotRequired[str]

    # Shared resources
    budget: AiBudget
    trace: list[str]  # node transition log (only when --trace)

    # Progress
    candidate_index: int
    # (page_index, finding_dict) tuples.
    results: list[tuple[int, dict]]

    # Current item being processed (set by gate/judge, read by collect)
    current_candidate: NotRequired[tuple[int, AiCandidate] | None]
    current_result: NotRequired[dict | None]

    # Output
    updated_scan: NotRequired[ScanResult | None]
