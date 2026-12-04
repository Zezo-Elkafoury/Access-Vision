"""C09: LangGraph alt-text adjudication graph.

Tests use the ``fake`` provider (no GEMINI_API_KEY required) so they run
deterministically in CI. The graph processes ai_candidates from a scan.json
through gate → judge → collect → save, producing ai_findings.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.core.schema import (
    AiCandidate,
    PageResult,
    ScanResult,
    Source,
)
from accessvision.graph.alt_graph import build_graph, compile_graph
from accessvision.graph.nodes import (
    _route_after_collect,
    _route_after_gate,
    collect_node,
    gate_node,
    init_node,
    save_node,
)
from accessvision.graph.state import GraphState
from accessvision.vision.budget import AiBudget

pytestmark = pytest.mark.c09


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _make_candidate(
    selector: str = "img.hero",
    element_key: str = "path:img.hero",
    alt: str = "A descriptive alt text",
    check: str = "alt_quality",
    crop_path: str | None = None,
    context: dict | None = None,
) -> AiCandidate:
    return AiCandidate(
        check=check,
        selector=selector,
        element_key=element_key,
        reason="Needs alt-text judgement",
        crop_path=crop_path,
        context=context
        or {
            "alt": alt,
            "filename": "chart.svg",
            "role": "img",
            "width": 200,
            "height": 100,
        },
    )


def _make_page(candidates: list) -> PageResult:
    return PageResult(
        url="http://example.com/page",
        url_key="http://example.com/page",
        status=200,
        duration_ms=500,
        deterministic=[],
        ai_candidates=candidates,
    )


def _make_scan(candidates: list) -> ScanResult:
    page = _make_page(candidates)
    return ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=[page],
    )


def _cand(candidate: AiCandidate, page_index: int = 0) -> tuple:
    """Wrap a candidate with its page index for graph state."""
    return (page_index, candidate)


# --------------------------------------------------------------------------
# Graph compilation
# --------------------------------------------------------------------------


def test_build_graph_returns_state_graph() -> None:
    graph = build_graph()
    assert graph is not None


def test_compile_graph_returns_compiled_graph() -> None:
    compiled = compile_graph()
    assert compiled is not None


def test_judge_node_passes_api_key_from_state(monkeypatch) -> None:
    """Regression: judge_node used to hardcode api_key="".

    Every real Gemini run therefore reported "GEMINI_API_KEY not set" even
    when `.env` held a valid key. The key must come from graph state.
    """
    import asyncio

    from accessvision.graph import nodes
    from accessvision.vision.client import JudgeResult

    captured: dict = {}

    class CapturingClient:
        def __init__(self, *, provider: str, api_key: str, model: str) -> None:
            captured.update(provider=provider, api_key=api_key, model=model)
            self.provider = provider
            self.model = model

        async def judge_alt(self, image_path, alt, context) -> JudgeResult:
            return JudgeResult(
                verdict="pass",
                confidence=0.95,
                reasoning="alt matches the image",
                model=self.model,
                attempts=1,
            )

    monkeypatch.setattr(nodes, "VisionClient", CapturingClient)

    candidate = _make_candidate()
    state: GraphState = {
        "scan": _make_scan([candidate]),
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "gemini",
        "model": "gemini-3.5-flash",
        "api_key": "test-api-key",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
        "current_candidate": _cand(candidate),
    }

    asyncio.run(nodes.judge_node(state))

    assert captured == {
        "provider": "gemini",
        "api_key": "test-api-key",
        "model": "gemini-3.5-flash",
    }


def test_build_initial_state_resolves_key_and_model_from_settings() -> None:
    from accessvision.cli.graph import _build_initial_state
    from accessvision.config import get_settings

    settings = get_settings()
    state = _build_initial_state(
        _make_scan([]), [], provider="gemini", ai_mode="on", max_cost_usd=1.0
    )
    assert state["api_key"] == settings.gemini_api_key
    assert state["model"] == settings.ai_judge_model

    overridden = _build_initial_state(
        _make_scan([]),
        [],
        provider="gemini",
        ai_mode="on",
        max_cost_usd=1.0,
        model="custom-model",
    )
    assert overridden["model"] == "custom-model"


# --------------------------------------------------------------------------
# Nodes
# --------------------------------------------------------------------------


def test_init_node_initializes_progress() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 99,  # should be overwritten
        "results": ["should_be_overwritten"],
    }
    import asyncio

    result = asyncio.run(init_node(state))
    assert result["candidate_index"] == 0
    assert result["results"] == []
    assert "init" in result["trace"][0]


def test_gate_node_gated_filename() -> None:
    """Filename alt is gated, no model call."""
    candidate = _make_candidate(alt="IMG_2043.svg")
    state: GraphState = {
        "scan": _make_scan([candidate]),
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }
    import asyncio

    result = asyncio.run(gate_node(state))
    assert result["current_result"] is not None
    assert result["current_result"][1]["raw"]["gated"] is True
    assert result["current_result"][1]["raw"]["reason"] == "filename_alt"


def test_gate_node_offline_skips_model() -> None:
    """Offline mode skips the model entirely."""
    candidate = _make_candidate(alt="A descriptive alt text")
    state: GraphState = {
        "scan": _make_scan([candidate]),
        "candidates": [_cand(candidate)],
        "ai_mode": "offline",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }
    import asyncio

    result = asyncio.run(gate_node(state))
    assert result["current_result"] is not None
    assert result["current_result"][1]["model"] == "offline"
    assert result["current_result"][1]["attempts"] == 0


def test_gate_node_degraded_skips_model() -> None:
    """Degraded mode skips the model entirely."""
    candidate = _make_candidate(alt="A descriptive alt text")
    state: GraphState = {
        "scan": _make_scan([candidate]),
        "candidates": [_cand(candidate)],
        "ai_mode": "degraded",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }
    import asyncio

    result = asyncio.run(gate_node(state))
    assert result["current_result"] is not None
    assert result["current_result"][1]["model"] == "degraded"


def test_route_after_gate_gated_goes_to_collect() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
        "current_result": (0, {"source": "ai"}),  # already set by gate
    }
    assert _route_after_gate(state) == "collect"


def test_route_after_gate_not_gated_goes_to_judge() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
        "current_result": None,
    }
    assert _route_after_gate(state) == "judge"


def test_route_after_collect_more_candidates_goes_to_gate() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [None, None],  # 2 candidates
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,  # only 1 processed
        "results": [],
    }
    assert _route_after_collect(state) == "gate"


def test_route_after_collect_done_goes_to_save() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [None],  # 1 candidate
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 1,  # all processed
        "results": [],
    }
    assert _route_after_collect(state) == "save"


def test_collect_node_adds_result_and_advances() -> None:
    state: GraphState = {
        "scan": _make_scan([]),
        "candidates": [None, None],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
        "current_result": (0, {"source": "ai", "check": "alt_quality"}),
    }
    import asyncio

    result = asyncio.run(collect_node(state))
    assert len(result["results"]) == 1
    assert result["candidate_index"] == 1
    assert result["current_result"] is None


def test_save_node_attaches_ai_findings() -> None:
    candidate = _make_candidate()
    scan = _make_scan([candidate])
    state: GraphState = {
        "scan": scan,
        "candidates": [],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [
            (
                0,
                {
                    "source": "ai",
                    "check": "alt_quality",
                    "selector": "img.hero",
                    "element_key": "path:img.hero",
                    "wcag": ["1.1.1"],
                    "severity": "serious",
                    "title": "AI judgement: test",
                    "confidence": 0.9,
                    "reasoning": "test reasoning",
                    "model": "fake",
                    "attempts": 1,
                    "raw": {"verdict": "fail"},
                },
            )
        ],
    }
    import asyncio

    result = asyncio.run(save_node(state))
    assert result["updated_scan"] is not None
    assert len(result["updated_scan"].pages[0].ai_findings) == 1
    assert result["updated_scan"].pages[0].ai_findings[0].check == "alt_quality"


# --------------------------------------------------------------------------
# Full graph (fake provider)
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_graph_processes_single_candidate() -> None:
    candidate = _make_candidate(alt="A descriptive alt text")
    scan = _make_scan([candidate])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    assert final["updated_scan"] is not None
    assert len(final["updated_scan"].pages[0].ai_findings) == 1
    finding = final["updated_scan"].pages[0].ai_findings[0]
    assert finding.check == "alt_quality"
    assert finding.source == Source.AI


@pytest.mark.asyncio
async def test_graph_gates_filename_alt() -> None:
    """Filename alt should be gated, never reaching the model."""
    candidate = _make_candidate(alt="IMG_2043.svg")
    scan = _make_scan([candidate])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    finding = final["updated_scan"].pages[0].ai_findings[0]
    assert finding.raw["gated"] is True
    assert finding.raw["reason"] == "filename_alt"
    # Budget should not have been consumed (no model call)
    assert final["budget"].usage.requests == 0


@pytest.mark.asyncio
async def test_graph_multiple_candidates() -> None:
    c1 = _make_candidate(alt="A descriptive alt text", selector="img.one")
    c2 = _make_candidate(alt="IMG_2043.svg", selector="img.two")  # gated
    c3 = _make_candidate(alt="image", selector="img.three")  # gated (generic)
    scan = _make_scan([c1, c2, c3])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(c1), _cand(c2), _cand(c3)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    assert len(final["updated_scan"].pages[0].ai_findings) == 3
    # Only c1 should have consumed budget (c2 and c3 were gated)
    assert final["budget"].usage.requests == 1


@pytest.mark.asyncio
async def test_graph_offline_mode_no_model_calls() -> None:
    candidate = _make_candidate(alt="A descriptive alt text")
    scan = _make_scan([candidate])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(candidate)],
        "ai_mode": "offline",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    finding = final["updated_scan"].pages[0].ai_findings[0]
    assert finding.model == "offline"
    assert final["budget"].usage.requests == 0


@pytest.mark.asyncio
async def test_graph_trace_logged() -> None:
    candidate = _make_candidate(alt="A descriptive alt text")
    scan = _make_scan([candidate])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=1.0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    trace = final["trace"]
    assert "init" in trace[0]
    assert any("gate" in t for t in trace)
    assert any("collect" in t for t in trace)
    assert any("save" in t for t in trace)


# --------------------------------------------------------------------------
# Budget exhaustion in graph
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_graph_budget_exhaustion() -> None:
    """Zero budget → no model calls, all uncertain."""
    candidate = _make_candidate(alt="A descriptive alt text")
    scan = _make_scan([candidate])

    state: GraphState = {
        "scan": scan,
        "candidates": [_cand(candidate)],
        "ai_mode": "on",
        "provider": "fake",
        "model": "gemini-2.5-flash",
        "budget": AiBudget(max_cost_usd=0.0, max_requests=0),
        "trace": [],
        "candidate_index": 0,
        "results": [],
    }

    graph = compile_graph()
    final = await graph.ainvoke(state)

    finding = final["updated_scan"].pages[0].ai_findings[0]
    assert finding.raw["verdict"] == "uncertain"
    assert final["budget"].usage.requests == 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_graph_alt_writes_updated_scan(tmp_path: Path) -> None:
    scan = _make_scan([_make_candidate(alt="A descriptive alt text")])
    scan_file = tmp_path / "scan.json"
    scan_file.write_text(scan.model_dump_json(indent=2), encoding="utf-8")
    out = tmp_path / "out" / "scan.graph.json"

    runner = CliRunner()
    result = runner.invoke(
        cli_app,
        [
            "graph",
            "alt",
            "--candidates",
            str(scan_file),
            "--out",
            str(out),
            "--provider",
            "fake",
            "--ai-mode",
            "on",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()

    written = ScanResult.model_validate_json(out.read_text(encoding="utf-8"))
    assert len(written.pages[0].ai_findings) == 1
    assert written.pages[0].ai_findings[0].source == Source.AI


def test_cli_graph_alt_with_trace(tmp_path: Path) -> None:
    scan = _make_scan([_make_candidate(alt="A descriptive alt text")])
    scan_file = tmp_path / "scan.json"
    scan_file.write_text(scan.model_dump_json(indent=2), encoding="utf-8")
    out = tmp_path / "out" / "scan.graph.json"

    runner = CliRunner()
    result = runner.invoke(
        cli_app,
        [
            "graph",
            "alt",
            "--candidates",
            str(scan_file),
            "--out",
            str(out),
            "--provider",
            "fake",
            "--ai-mode",
            "on",
            "--trace",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "Trace:" in result.output
    assert "init" in result.output


def test_cli_graph_alt_missing_file_exits_2() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["graph", "alt", "--candidates", "no-such.json"])
    assert result.exit_code == 2
    assert "Not a file" in result.output


def test_cli_graph_alt_help_lists_options() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["graph", "alt", "--help"])
    assert result.exit_code == 0
    assert "--candidates" in result.output
    assert "--provider" in result.output
    assert "--trace" in result.output
    assert "--ai-mode" in result.output
    assert "--out" in result.output
