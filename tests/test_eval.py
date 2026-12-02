"""C13: Eval harness + synthetic corpus.

Tests the eval pipeline: synthetic image generation, ground truth loading,
harness execution (fake provider), and metric computation.

No GEMINI_API_KEY required - uses the fake provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from accessvision.cli.app import app as cli_app
from accessvision.eval.corpus import corpus_items, load_ground_truth, summary
from accessvision.eval.harness import run_eval_sync
from accessvision.vision.gate import is_filename_alt, is_generic_alt, should_gate

pytestmark = pytest.mark.c13


# --------------------------------------------------------------------------
# Corpus generation
# --------------------------------------------------------------------------


def test_generate_creates_12_images(tmp_path: Path) -> None:
    """generate_corpus.py creates exactly 12 synthetic images."""
    # Use a temp dir instead of the real one
    import accessvision.eval.generate_corpus as gen_mod
    from accessvision.eval.generate_corpus import generate_all

    original_dir = gen_mod.SYNTHETIC_DIR
    gen_mod.SYNTHETIC_DIR = tmp_path / "synthetic"
    try:
        generate_all()
        images = list((tmp_path / "synthetic").glob("*.png"))
        assert len(images) == 12, f"expected 12 images, got {len(images)}"
    finally:
        gen_mod.SYNTHETIC_DIR = original_dir


# --------------------------------------------------------------------------
# Ground truth loading
# --------------------------------------------------------------------------


def test_ground_truth_loads() -> None:
    gt = load_ground_truth()
    assert gt["version"] == 1
    assert gt["corpus"] == "synthetic"
    assert len(gt["items"]) == 12


def test_ground_truth_summary() -> None:
    s = summary()
    assert s["total_items"] == 12
    assert s["expected_fails"] == 5
    assert s["expected_passes"] == 4
    assert s["expected_uncertain"] == 2
    assert s["expected_gated"] == 3


def test_corpus_items_have_resolved_paths() -> None:
    items = corpus_items()
    assert len(items) == 12
    for item in items:
        assert "resolved_path" in item
        assert Path(item["resolved_path"]).is_file(), f"missing: {item['image']}"


# --------------------------------------------------------------------------
# Gate logic on corpus items
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("item_id", "expected_gated", "expected_reason"),
    [
        # should_gate returns True for these (deterministic, not model)
        ("syn-01", True, "missing_alt_axe"),  # missing_alt, role=img
        ("syn-02", True, "empty_alt_decorative"),  # decorative_empty, role=presentation
        ("syn-03", True, "filename_alt"),  # IMG_2043.svg
        ("syn-04", True, "generic_alt"),  # "image"
        ("syn-05", False, None),  # descriptive -> not gated
        ("syn-06", True, "missing_alt_axe"),  # text_in_image, alt="", role=img
        ("syn-07", False, None),  # complex_chart -> ai, not gated
        ("syn-08", False, None),  # link_descriptive -> not gated
        ("syn-09", False, None),  # ambiguous_short -> not gated
        ("syn-10", True, "missing_alt_axe"),  # no_alt, role=img
        ("syn-11", True, "filename_alt"),  # banner.png
        ("syn-12", False, None),  # detailed_alt -> not gated
    ],
)
def test_gate_on_corpus_items(item_id, expected_gated, expected_reason) -> None:
    items = corpus_items()
    item = next(i for i in items if i["id"] == item_id)
    from accessvision.core.schema import AltContext

    ctx = AltContext(
        alt=item.get("alt") or "",
        in_link=item["context"].get("in_link", False),
        link_text=item["context"].get("link_text", ""),
        caption=item["context"].get("caption", ""),
        surrounding_text=item["context"].get("surrounding_text", ""),
        filename=item["context"].get("filename", ""),
        role=item["context"].get("role", ""),
        width=item["context"].get("width", 0),
        height=item["context"].get("height", 0),
    )
    reason = should_gate(ctx)
    assert (reason is not None) == expected_gated, (
        f"{item_id}: expected gated={expected_gated}, got {reason}"
    )
    if expected_gated:
        assert reason == expected_reason, (
            f"{item_id}: expected reason={expected_reason}, got {reason}"
        )


# --------------------------------------------------------------------------
# Is filename/generic alt helpers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alt", "expected"),
    [
        ("IMG_2043.svg", True),
        ("IMG_2043.png", True),
        ("image.jpg", True),
        ("banner.png", True),
        ("", False),
        ("A chart showing revenue", False),
        ("IMG_2043", False),
    ],
)
def test_is_filename_alt(alt: str, expected: bool) -> None:
    assert is_filename_alt(alt) is expected


@pytest.mark.parametrize(
    ("alt", "expected"),
    [
        ("image", True),
        ("photo", True),
        ("picture", True),
        ("graphic", True),
        ("placeholder", True),
        ("A descriptive alt text", False),
        ("", False),
    ],
)
def test_is_generic_alt(alt: str, expected: bool) -> None:
    assert is_generic_alt(alt) is expected


# --------------------------------------------------------------------------
# Eval harness (fake provider)
# --------------------------------------------------------------------------


def test_eval_run_produces_results() -> None:
    result = run_eval_sync(provider="fake", max_cost_usd=1.50)
    assert result.total_items == 12
    assert result.gated_count == 3  # filename + generic alts are gated
    assert result.judged_count == 9  # rest are judged
    assert result.true_positives >= 0
    assert result.false_positives >= 0
    assert result.false_negatives >= 0
    assert result.true_negatives >= 0


def test_eval_metrics_in_range() -> None:
    result = run_eval_sync(provider="fake", max_cost_usd=1.50)
    assert 0.0 <= result.precision <= 1.0
    assert 0.0 <= result.recall <= 1.0
    assert 0.0 <= result.f1 <= 1.0
    assert 0.0 <= result.ai_spend_saved_percent <= 1.0


def test_eval_gated_count() -> None:
    result = run_eval_sync(provider="fake", max_cost_usd=1.50)
    # Ground truth says 3 items are gated (syn-03, syn-04, syn-11)
    assert result.gated_count == 3
    assert abs(result.ai_spend_saved_percent - 0.25) < 0.01  # 3/12 = 25%


def test_eval_all_items_have_results() -> None:
    result = run_eval_sync(provider="fake", max_cost_usd=1.50)
    assert len(result.items) == 12
    for item in result.items:
        assert item.item_id
        assert item.image
        assert item.expected_verdict in ("pass", "fail", "uncertain")
        assert item.expected_detector in ("axe", "custom", "ai", "manual")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_eval_help() -> None:
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(cli_app, ["eval", "--help"])
    assert result.exit_code == 0
    assert "--corpus" in result.output
    assert "--runs" in result.output
    assert "--provider" in result.output
    assert "--max-cost-usd" in result.output


def test_cli_eval_unknown_corpus_exits_2() -> None:
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(cli_app, ["eval", "--corpus", "bogus"])
    assert result.exit_code == 2
    assert "Unknown corpus" in result.output


def test_cli_eval_fake_provider() -> None:
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(
        cli_app,
        ["eval", "--corpus", "synthetic", "--provider", "fake", "--runs", "1"],
    )
    assert result.exit_code == 0, result.output
    assert "Precision:" in result.output
    assert "Recall:" in result.output
    assert "F1:" in result.output


def test_eval_budget_not_exceeded() -> None:
    result = run_eval_sync(provider="fake", max_cost_usd=1.50)
    assert result.total_cost_usd <= 1.50
