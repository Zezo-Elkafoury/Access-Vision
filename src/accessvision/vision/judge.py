"""Alt-text judgment with a same-model refine loop.

The judge is called for genuinely ambiguous alt-text cases that deterministic
rules cannot settle. It uses a refine loop: if the first attempt returns
low confidence, the same model is re-prompted with more specific guidance,
up to 3 attempts total. The best result is returned.

All output is typed as ``JudgeResult`` and kept structurally separate from
deterministic findings. The model never writes directly to the scan artefact.
"""

from __future__ import annotations

from accessvision.core.schema import AltContext, Severity
from accessvision.vision.budget import AiBudget
from accessvision.vision.client import JudgeResult, VisionClient

# Confidence threshold below which the refine loop is triggered.
REFINE_THRESHOLD = 0.70
MAX_ATTEMPTS = 3

# Estimated cost per Gemini flash request (free tier pricing).
ESTIMATED_COST_USD = 0.00125


class Judge:
    """Judges alt text with a same-model refine loop and budget tracking."""

    def __init__(
        self,
        client: VisionClient,
        budget: AiBudget,
        *,
        max_attempts: int = MAX_ATTEMPTS,
        refine_threshold: float = REFINE_THRESHOLD,
    ) -> None:
        self.client = client
        self.budget = budget
        self.max_attempts = max_attempts
        self.refine_threshold = refine_threshold

    async def judge_alt(
        self,
        *,
        image_path: str,
        alt: str,
        context: AltContext,
        check: str = "alt_quality",
        wcag: list[str] | None = None,
        severity: Severity = Severity.SERIOUS,
        selector: str = "",
        element_key: str = "",
    ) -> JudgeResult:
        """Judge alt text, refining with the same model if confidence is low.

        Returns the best ``JudgeResult`` across all attempts. Never raises on
        provider or budget errors — returns an ``uncertain`` result instead.
        """
        wcag = wcag or ["1.1.1"]
        best: JudgeResult | None = None

        for attempt in range(1, self.max_attempts + 1):
            # Budget check before each request.
            if not self.budget.can_spend(ESTIMATED_COST_USD):
                return JudgeResult(
                    verdict="uncertain",
                    confidence=0.0,
                    reasoning=(
                        f"AI budget exhausted after {attempt - 1} attempt(s); cannot call model."
                    ),
                    model=self.client.model,
                    attempts=attempt - 1,
                    cost_usd=0.0,
                )

            # Build a progressively more specific prompt on each attempt.
            if attempt == 1:
                # First attempt: standard judgment.
                pass
            elif attempt == 2:
                # Second attempt: focus on what's uncertain.
                context = self._with_refined_context(
                    context,
                    additional=(
                        "The first attempt was uncertain. Look more carefully at "
                        "whether the alt text conveys the image's function, not "
                        "just its literal content. Consider the surrounding text "
                        "and link context."
                    ),
                )
            else:
                # Third attempt: most direct, binary decision.
                context = self._with_refined_context(
                    context,
                    additional=(
                        "This is the final attempt. Make a binary pass/fail "
                        "decision: does this alt text satisfy WCAG 1.1.1? "
                        "If there is any reasonable doubt, answer 'fail'."
                    ),
                )

            result = await self.client.judge_alt(image_path, alt, context)
            result.attempts = attempt

            # Record the request cost.
            self.budget.record(ESTIMATED_COST_USD, self.client.model, self.client.provider)

            # Track best result by confidence.
            if best is None or result.confidence > best.confidence:
                best = result

            # If we're confident enough, stop refining.
            if result.confidence >= self.refine_threshold:
                break

        return best or JudgeResult(
            verdict="uncertain",
            confidence=0.0,
            reasoning="No judgment was produced.",
            model=self.client.model,
            attempts=0,
            cost_usd=0.0,
        )

    def _with_refined_context(self, context: AltContext, *, additional: str) -> AltContext:
        """Return a copy of the context with additional guidance appended."""
        return AltContext(
            alt=context.alt,
            in_link=context.in_link,
            link_text=context.link_text,
            caption=context.caption,
            surrounding_text=context.surrounding_text
            + (" " if context.surrounding_text else "")
            + additional,
            filename=context.filename,
            role=context.role,
            width=context.width,
            height=context.height,
        )

    def to_ai_finding(
        self,
        result: JudgeResult,
        *,
        check: str,
        wcag: list[str],
        severity: Severity,
        selector: str,
        element_key: str,
    ) -> dict:
        """Convert a ``JudgeResult`` to an ``AiFinding``-compatible dict."""
        return {
            "source": "ai",
            "check": check,
            "selector": selector,
            "element_key": element_key,
            "wcag": wcag,
            "severity": severity.value,
            "title": f"AI judgement: {result.reasoning[:80]}",
            "confidence": result.confidence,
            "reasoning": result.reasoning,
            "model": result.model,
            "attempts": result.attempts,
            "raw": {"verdict": result.verdict},
        }
