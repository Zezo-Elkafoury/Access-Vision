"""Eval harness for C13.

Runs the AI judge against a labelled synthetic corpus and computes
precision, recall, F1, and AI spend saved.
"""

from accessvision.eval.corpus import corpus_items, load_ground_truth, summary
from accessvision.eval.harness import EvalResult, ItemResult, run_eval, run_eval_sync

__all__ = [
    "EvalResult",
    "ItemResult",
    "corpus_items",
    "load_ground_truth",
    "run_eval",
    "run_eval_sync",
    "summary",
]
