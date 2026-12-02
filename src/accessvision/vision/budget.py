"""AI request and cost budget tracking.

Hard limits prevent runaway API spend on the free tier. The budget is
in-memory per process and reset on each CLI invocation.
"""

from __future__ import annotations

from accessvision.core.schema import AiUsage


class BudgetExceeded(RuntimeError):
    """Raised when the AI request/cost budget would be exceeded."""


class AiBudget:
    """Tracks AI usage against hard limits."""

    def __init__(self, max_cost_usd: float = 1.50, max_requests: int | None = None) -> None:
        self.max_cost_usd = max_cost_usd
        self.max_requests = max_requests
        self._usage = AiUsage()

    @property
    def usage(self) -> AiUsage:
        return self._usage

    def can_spend(self, estimated_cost_usd: float = 0.0) -> bool:
        """Return True if another request would stay within budget."""
        if self.max_requests is not None and self._usage.requests >= self.max_requests:
            return False
        return not self._usage.cost_usd + estimated_cost_usd > self.max_cost_usd

    def record(self, cost_usd: float, model: str, mode: str) -> None:
        """Record a completed AI request."""
        self._usage.requests += 1
        self._usage.cost_usd += cost_usd
        self._usage.by_model[model] = self._usage.by_model.get(model, 0) + 1
        self._usage.by_mode[mode] = self._usage.by_mode.get(mode, 0) + 1

    def remaining_cost_usd(self) -> float:
        return max(0.0, self.max_cost_usd - self._usage.cost_usd)
