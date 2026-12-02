"""Vision module: AI-powered alt-text judgment.

Provides the Gemini client, budget tracking, gating logic, and the same-model
refine judge. All AI output is typed as ``JudgeResult`` and kept structurally
separate from deterministic findings.
"""

from accessvision.vision.budget import AiBudget, BudgetExceeded
from accessvision.vision.client import JudgeResult, VisionClient
from accessvision.vision.gate import is_filename_alt, is_generic_alt, should_gate
from accessvision.vision.judge import Judge

__all__ = [
    "AiBudget",
    "BudgetExceeded",
    "Judge",
    "JudgeResult",
    "VisionClient",
    "is_filename_alt",
    "is_generic_alt",
    "should_gate",
]
