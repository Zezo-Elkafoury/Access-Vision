"""Synthetic corpus for C13 eval.

Loads the labelled ground truth from eval/ground_truth.json and provides
helpers to iterate over corpus items with resolved image paths.
"""

from __future__ import annotations

import json
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent.parent.parent.parent / "eval"
GROUND_TRUTH_PATH = EVAL_DIR / "ground_truth.json"
SYNTHETIC_DIR = EVAL_DIR / "synthetic"


def load_ground_truth(path: Path | None = None) -> dict:
    """Load the labelled ground truth from eval/ground_truth.json."""
    source = path or GROUND_TRUTH_PATH
    return json.loads(source.read_text(encoding="utf-8"))


def corpus_items(path: Path | None = None) -> list[dict]:
    """Return the list of corpus items with resolved image paths."""
    gt = load_ground_truth(path)
    items = []
    for item in gt["items"]:
        image_path = SYNTHETIC_DIR / item["image"]
        items.append({**item, "resolved_path": str(image_path)})
    return items


def summary(path: Path | None = None) -> dict:
    """Return the summary stats from ground truth."""
    return load_ground_truth(path)["summary"]
