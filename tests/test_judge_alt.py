"""C08: judge-alt — single candidate AI judgment with refine loop and budget.

Tests use the ``fake`` provider (no GEMINI_API_KEY required) so they run
deterministically in CI. The ``gemini`` provider is exercised only when a real
API key is present.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.config import reset_settings
from accessvision.core.schema import AltContext, Severity
from accessvision.vision.budget import AiBudget
from accessvision.vision.client import JudgeResult, VisionClient
from accessvision.vision.gate import is_filename_alt, is_generic_alt, should_gate
from accessvision.vision.judge import Judge

pytestmark = pytest.mark.c08


def _load_json_from_output(output: str) -> dict[str, Any]:
    """Load the last JSON object from CLI output.

    Rich console messages may be mixed with the JSON on stdout/stderr, and the
    JSON itself may contain nested braces (e.g. the ``raw`` field). We scan for
    each ``{`` and use ``raw_decode`` to find a complete JSON object.
    """
    decoder = json.JSONDecoder()
    idx = output.find("{")
    while idx >= 0:
        try:
            obj, _end = decoder.raw_decode(output[idx:])
            return obj
        except json.JSONDecodeError:
            idx = output.find("{", idx + 1)
    raise ValueError(f"No JSON object found in output: {output!r}")


def _make_temp_png() -> str:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        return f.name


# --------------------------------------------------------------------------
# Settings isolation
# --------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolate_settings():
    reset_settings()
    yield
    reset_settings()


# --------------------------------------------------------------------------
# Budget
# --------------------------------------------------------------------------


def test_budget_within_limits() -> None:
    b = AiBudget(max_cost_usd=1.0, max_requests=10)
    assert b.can_spend(0.001)
    assert b.can_spend(0.5)
    assert b.usage.within_budget(1.0)


def test_budget_blocks_over_cost() -> None:
    b = AiBudget(max_cost_usd=0.01, max_requests=None)
    b.record(0.009, "fake", "on")
    assert b.can_spend(0.0005) is True
    assert b.can_spend(0.002) is False


def test_budget_blocks_over_requests() -> None:
    b = AiBudget(max_cost_usd=10.0, max_requests=2)
    b.record(0.001, "fake", "on")
    b.record(0.001, "fake", "on")
    assert b.can_spend(0.001) is False


def test_budget_records_usage() -> None:
    b = AiBudget(max_cost_usd=1.0)
    b.record(0.005, "gemini-2.5-flash", "on")
    b.record(0.003, "gemini-2.5-flash", "on")
    assert b.usage.requests == 2
    assert b.usage.cost_usd == 0.008
    assert b.remaining_cost_usd() == 0.992


# --------------------------------------------------------------------------
# Gate
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("alt", "expected"),
    [
        ("IMG_2043.svg", True),
        ("IMG_2043.png", True),
        ("image.jpg", True),
        ("photo.jpeg", True),
        ("graphic.webp", True),
        ("", False),
        ("A chart showing revenue", False),
        ("IMG_2043", False),  # no extension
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


@pytest.mark.parametrize(
    ("context", "expected_reason"),
    [
        # Filename alt → gated
        (AltContext(alt="IMG_2043.svg", role="img"), "filename_alt"),
        # Generic alt → gated
        (AltContext(alt="image", role="img"), "generic_alt"),
        # Missing alt on img → gated (axe's job)
        (AltContext(alt="", role="img"), "missing_alt_axe"),
        # Empty alt on decorative → gated
        (AltContext(alt="", role="presentation"), "empty_alt_decorative"),
        # Descriptive alt → not gated
        (AltContext(alt="A chart showing Q3 revenue", role="img"), None),
        # Alt in a link, descriptive → not gated
        (
            AltContext(
                alt="View pricing",
                in_link=True,
                link_text="View pricing",
                role="img",
            ),
            None,
        ),
    ],
)
def test_should_gate(context: AltContext, expected_reason: str | None) -> None:
    assert should_gate(context) == expected_reason


# --------------------------------------------------------------------------
# Client (fake provider)
# --------------------------------------------------------------------------


def test_fake_client_empty_alt_fail() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake("img.png", "", AltContext(alt="", role="img"))
    assert result.verdict == "fail"
    assert result.confidence >= 0.9
    assert "no alt text" in result.reasoning.lower()


def test_fake_client_filename_alt_fail() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake(
        "img.png", "IMG_2043.svg", AltContext(alt="IMG_2043.svg", role="img")
    )
    assert result.verdict == "fail"
    assert result.confidence >= 0.9


def test_fake_client_generic_alt_fail() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake("img.png", "image", AltContext(alt="image", role="img"))
    assert result.verdict == "fail"
    assert result.confidence >= 0.9


def test_fake_client_descriptive_alt_pass() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake(
        "chart.png",
        "A bar chart showing quarterly revenue",
        AltContext(alt="A bar chart showing quarterly revenue", role="img"),
    )
    assert result.verdict == "pass"
    assert result.confidence >= 0.8


def test_fake_client_ambiguous_alt_uncertain() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake("img.png", "data", AltContext(alt="data", role="img"))
    assert result.verdict == "uncertain"
    assert result.confidence < 0.7


def test_fake_client_decorative_empty_alt_pass() -> None:
    client = VisionClient(provider="fake")
    result = client._judge_fake("divider.png", "", AltContext(alt="", role="presentation"))
    assert result.verdict == "pass"


# --------------------------------------------------------------------------
# Judge (refine loop)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_judge_confident_first_attempt_no_refine() -> None:
    """High confidence on attempt 1 → no refine loop."""
    client = VisionClient(provider="fake")
    budget = AiBudget(max_cost_usd=1.0)
    judge = Judge(client, budget)

    result = await judge.judge_alt(
        image_path="chart.png",
        alt="A bar chart showing quarterly revenue",
        context=AltContext(alt="A bar chart showing quarterly revenue", role="img"),
    )
    assert result.attempts == 1
    assert result.confidence >= 0.7
    assert result.verdict == "pass"
    assert budget.usage.requests == 1


@pytest.mark.asyncio
async def test_judge_refine_loop_up_to_3_attempts() -> None:
    """Low confidence triggers refine loop, capped at 3 attempts."""
    client = VisionClient(provider="fake")
    budget = AiBudget(max_cost_usd=1.0)
    judge = Judge(client, budget)

    # Ambiguous alt → uncertain on attempt 1 (confidence 0.5 < 0.7)
    result = await judge.judge_alt(
        image_path="img.png",
        alt="data",
        context=AltContext(alt="data", role="img"),
    )
    assert result.attempts <= 3
    assert budget.usage.requests <= 3


@pytest.mark.asyncio
async def test_judge_budget_exhaustion() -> None:
    """Budget exhaustion returns uncertain, doesn't call model."""
    client = VisionClient(provider="fake")
    budget = AiBudget(max_cost_usd=0.0, max_requests=0)  # zero budget
    judge = Judge(client, budget)

    result = await judge.judge_alt(
        image_path="img.png",
        alt="A descriptive alt text",
        context=AltContext(alt="A descriptive alt text", role="img"),
    )
    assert result.verdict == "uncertain"
    assert result.confidence == 0.0
    assert "budget exhausted" in result.reasoning.lower()
    assert budget.usage.requests == 0


def test_judge_to_ai_finding() -> None:
    """JudgeResult converts to an AiFinding-compatible dict."""
    client = VisionClient(provider="fake")
    budget = AiBudget(max_cost_usd=1.0)
    judge = Judge(client, budget)

    result = JudgeResult(
        verdict="fail",
        confidence=0.95,
        reasoning="Alt text is just a file name.",
        model="fake",
        attempts=2,
        cost_usd=0.0025,
    )
    finding = judge.to_ai_finding(
        result,
        check="alt_quality",
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        selector="img.hero",
        element_key="path:img.hero",
    )
    assert finding["source"] == "ai"
    assert finding["check"] == "alt_quality"
    assert finding["wcag"] == ["1.1.1"]
    assert finding["severity"] == Severity.SERIOUS.value
    assert finding["selector"] == "img.hero"
    assert finding["confidence"] == 0.95
    assert finding["attempts"] == 2


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_judge_alt_offline_mode() -> None:
    img_path = _make_temp_png()
    try:
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["judge-alt", img_path, "--alt", "test", "--ai-mode", "offline"],
        )
        assert result.exit_code == 0, result.output
        data = _load_json_from_output(result.output)
        assert data["source"] == "ai"
        assert data["model"] == "offline"
        assert data["attempts"] == 0
    finally:
        Path(img_path).unlink(missing_ok=True)


def test_cli_judge_alt_degraded_mode() -> None:
    img_path = _make_temp_png()
    try:
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["judge-alt", img_path, "--alt", "test", "--ai-mode", "degraded"],
        )
        assert result.exit_code == 0, result.output
        data = _load_json_from_output(result.output)
        assert data["source"] == "ai"
        assert data["model"] == "degraded"
        assert data["attempts"] == 0
    finally:
        Path(img_path).unlink(missing_ok=True)


def test_cli_judge_alt_gated_filename() -> None:
    """Filename alt text is gated, never reaches the model."""
    img_path = _make_temp_png()
    try:
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            [
                "judge-alt",
                img_path,
                "--alt",
                "IMG_2043.svg",
                "--provider",
                "fake",
                "--ai-mode",
                "on",
            ],
        )
        assert result.exit_code == 0, result.output
        data = _load_json_from_output(result.output)
        assert data.get("raw", {}).get("gated") is True
        assert data.get("raw", {}).get("reason") == "filename_alt"
    finally:
        Path(img_path).unlink(missing_ok=True)


def test_cli_judge_alt_missing_file_exits_2() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["judge-alt", "no-such-file.png"])
    assert result.exit_code == 2
    assert "Not a file" in result.output


def test_cli_judge_alt_dry_run() -> None:
    img_path = _make_temp_png()
    try:
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            ["judge-alt", img_path, "--alt", "test", "--dry-run", "--provider", "fake"],
        )
        assert result.exit_code == 0, result.output
        assert "Dry run" in result.output
        assert "Image path:" in result.output
    finally:
        Path(img_path).unlink(missing_ok=True)


def test_cli_judge_alt_fake_provider_pass() -> None:
    """Fake provider produces a valid AiFinding-compatible output."""
    img_path = _make_temp_png()
    try:
        runner = CliRunner()
        result = runner.invoke(
            cli_app,
            [
                "judge-alt",
                img_path,
                "--alt",
                "A chart showing Q3 revenue",
                "--provider",
                "fake",
                "--ai-mode",
                "on",
                "--explain",
            ],
        )
        assert result.exit_code == 0, result.output
        data = _load_json_from_output(result.output)
        assert data["source"] == "ai"
        assert data["check"] == "alt_quality"
        assert data["wcag"] == ["1.1.1"]
        assert "confidence" in data
        assert "attempts" in data
        assert "model" in data
    finally:
        Path(img_path).unlink(missing_ok=True)


# --------------------------------------------------------------------------
# Gemini response parsing (regression: truncated JSON used to lose verdicts)
# --------------------------------------------------------------------------


def _envelope(text: str) -> str:
    return json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_parse_gemini_response_plain_json() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    raw = _envelope('{"verdict": "pass", "confidence": 0.9, "reasoning": "ok"}')
    result = client._parse_gemini_response(raw)
    assert result.verdict == "pass"
    assert result.confidence == pytest.approx(0.9)
    assert result.reasoning == "ok"


def test_parse_gemini_response_strips_code_fences() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    text = '```json\n{"verdict": "fail", "confidence": 0.8, "reasoning": "generic"}\n```'
    result = client._parse_gemini_response(_envelope(text))
    assert result.verdict == "fail"
    assert result.confidence == pytest.approx(0.8)


def test_parse_gemini_response_salvages_truncated_output() -> None:
    """A MAX_TOKENS cut-off must not throw away an intact verdict."""
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    text = '{"verdict": "fail", "confidence": 0.85, "reasoning": "The alt text is generic'
    result = client._parse_gemini_response(_envelope(text))
    assert result.verdict == "fail"
    assert result.confidence == pytest.approx(0.85)
    assert "generic" in result.reasoning


def test_parse_gemini_response_rejects_unknown_verdict() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    text = '{"verdict": "maybe", "confidence": 5, "reasoning": "hmm"}'
    result = client._parse_gemini_response(_envelope(text))
    assert result.verdict == "uncertain"
    assert result.confidence == 1.0  # clamped


def test_parse_gemini_response_invalid_envelope() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    result = client._parse_gemini_response("not json at all")
    assert result.verdict == "uncertain"
    assert result.confidence == 0.0
    assert "envelope" in result.reasoning
