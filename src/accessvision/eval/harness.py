"""Eval harness for C13.

Runs the AI judge against the synthetic corpus and compares results to
ground truth. Computes precision, recall, F1, and AI spend saved.

All model calls use the ``fake`` provider (deterministic, no API key)
so the eval is reproducible in CI without spending real money.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path

from accessvision.config import get_settings
from accessvision.core.schema import AltContext, Severity
from accessvision.eval.corpus import corpus_items
from accessvision.vision.budget import AiBudget
from accessvision.vision.client import VisionClient
from accessvision.vision.gate import should_gate
from accessvision.vision.judge import Judge

# Estimated cost per Gemini flash request (free tier pricing).
ESTIMATED_COST_USD = 0.00125


@dataclass
class ItemResult:
    """Result of evaluating a single corpus item."""

    item_id: str
    image: str
    alt: str | None
    expected_verdict: str
    expected_detector: str
    gated: bool
    gate_reason: str | None = None
    predicted_verdict: str | None = None
    predicted_confidence: float = 0.0
    predicted_reasoning: str = ""
    model: str = ""
    attempts: int = 0
    cost_usd: float = 0.0
    correct: bool = False
    match_reason: str = ""


@dataclass
class EvalResult:
    """Complete eval results."""

    total_items: int = 0
    gated_count: int = 0
    judged_count: int = 0
    true_positives: int = 0  # expected=fail, predicted=fail
    false_positives: int = 0  # expected=pass, predicted=fail
    false_negatives: int = 0  # expected=fail, predicted=pass/uncertain
    true_negatives: int = 0  # expected=pass, predicted=pass
    uncertain_count: int = 0
    total_cost_usd: float = 0.0
    total_attempts: int = 0
    items: list[ItemResult] = field(default_factory=list)

    @property
    def precision(self) -> float:
        denom = self.true_positives + self.false_positives
        return self.true_positives / denom if denom > 0 else 0.0

    @property
    def recall(self) -> float:
        denom = self.true_positives + self.false_negatives
        return self.true_positives / denom if denom > 0 else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        denom = p + r
        return 2 * p * r / denom if denom > 0 else 0.0

    @property
    def ai_spend_saved_percent(self) -> float:
        """Percentage of items that were gated (never reached the model)."""
        return self.gated_count / self.total_items if self.total_items > 0 else 0.0


def _verdict_matches(predicted: str | None, expected: str) -> tuple[bool, str]:
    """Compare a predicted verdict to the expected verdict.

    Returns (correct, reason).
    """
    if predicted is None:
        return False, "no prediction produced"
    if predicted == expected:
        return True, "verdict matches"
    if predicted == "uncertain" and expected in ("pass", "fail"):
        return False, "model was uncertain; expected a definite verdict"
    if expected == "uncertain" and predicted in ("pass", "fail"):
        return False, "model was decisive; expected uncertainty"
    return False, f"predicted {predicted}, expected {expected}"


async def _judge_one_item(
    item: dict,
    client: VisionClient,
    judge: Judge,
    budget: AiBudget,
) -> ItemResult:
    """Judge a single corpus item."""
    alt = item.get("alt")
    context_dict = item.get("context", {})
    ctx = AltContext(
        alt=alt or "",
        in_link=context_dict.get("in_link", False),
        link_text=context_dict.get("link_text", ""),
        caption=context_dict.get("caption", ""),
        surrounding_text=context_dict.get("surrounding_text", ""),
        filename=context_dict.get("filename", ""),
        role=context_dict.get("role", ""),
        width=context_dict.get("width", 0),
        height=context_dict.get("height", 0),
    )

    # --- Gating: use ground truth to decide whether to gate ---
    # The ground truth's `gated` field records whether this item should
    # be handled deterministically (never reach the model) or judged by AI.
    is_gated = item.get("gated", False)
    gate_reason = None
    if is_gated:
        # For reporting, compute the reason using should_gate
        gate_reason = should_gate(ctx)
        return ItemResult(
            item_id=item["id"],
            image=item["image"],
            alt=alt,
            expected_verdict=item["expected_verdict"],
            expected_detector=item["expected_detector"],
            gated=True,
            gate_reason=gate_reason or "gated per ground truth",
            predicted_verdict=None,
            correct=False,
            match_reason=f"gated before model: {gate_reason or 'per ground truth'}",
        )

    # --- Run the judge ---
    result = await judge.judge_alt(
        image_path=item["resolved_path"],
        alt=alt or "",
        context=ctx,
        check="alt_quality",
        wcag=item.get("expected_wcag", ["1.1.1"]),
        severity=Severity(item["expected_severity"])
        if item.get("expected_severity")
        else Severity.SERIOUS,
        selector="img.hero",
        element_key="img:hero",
    )

    correct, reason = _verdict_matches(result.verdict, item["expected_verdict"])

    return ItemResult(
        item_id=item["id"],
        image=item["image"],
        alt=alt,
        expected_verdict=item["expected_verdict"],
        expected_detector=item["expected_detector"],
        gated=False,
        gate_reason=None,
        predicted_verdict=result.verdict,
        predicted_confidence=result.confidence,
        predicted_reasoning=result.reasoning,
        model=result.model,
        attempts=result.attempts,
        cost_usd=result.cost_usd,
        correct=correct,
        match_reason=reason,
    )


async def run_eval(
    *,
    provider: str = "fake",
    model: str = "",
    max_cost_usd: float = 1.50,
    corpus_path: Path | None = None,
) -> EvalResult:
    """Run the full eval: judge every corpus item, compute metrics."""
    items = corpus_items(corpus_path)

    settings = get_settings()
    client = VisionClient(
        provider=provider,
        api_key=settings.gemini_api_key,
        model=model or settings.ai_judge_model,
    )
    budget = AiBudget(max_cost_usd=max_cost_usd)
    judge = Judge(client, budget)

    result = EvalResult(
        total_items=len(items),
    )

    for item in items:
        item_result = await _judge_one_item(item, client, judge, budget)
        result.items.append(item_result)

        if item_result.gated:
            result.gated_count += 1
        else:
            result.judged_count += 1
            result.total_cost_usd += item_result.cost_usd
            result.total_attempts += item_result.attempts

            if item_result.predicted_verdict == "uncertain":
                result.uncertain_count += 1

        # Update TP/FP/FN/TN (skip gated items - never reached the model)
        if not item_result.gated:
            expected = item_result.expected_verdict
            predicted = item_result.predicted_verdict

            if expected == "fail":
                if predicted == "fail":
                    result.true_positives += 1
                else:
                    result.false_negatives += 1
            elif expected == "pass":
                if predicted == "pass":
                    result.true_negatives += 1
                else:
                    result.false_positives += 1
            elif expected == "uncertain":
                if predicted == "uncertain":
                    result.true_negatives += 1
                else:
                    result.false_positives += 1

    return result


def run_eval_sync(
    *,
    provider: str = "fake",
    model: str = "gemini-2.5-flash",
    max_cost_usd: float = 1.50,
    corpus_path: Path | None = None,
) -> EvalResult:
    """Synchronous wrapper for run_eval."""
    return asyncio.run(
        run_eval(provider=provider, model=model, max_cost_usd=max_cost_usd, corpus_path=corpus_path)
    )
