"""LangGraph nodes for the alt-text adjudication graph.

Each node is an async function that takes ``GraphState`` and returns a partial
state dict with the keys it updates. Nodes never raise on AI/provider errors —
they return an ``uncertain`` result so the graph can continue processing.

Node flow:

    init → gate → judge → collect → (gate | save)

``gate`` routes to ``judge`` when the candidate needs model judgement, or
directly to ``collect`` when it is gated (deterministic) or when AI mode is
offline/degraded. ``collect`` loops back to ``gate`` for the next candidate,
or proceeds to ``save`` when all candidates are done.
"""

from __future__ import annotations

from accessvision.core.schema import AltContext, Severity
from accessvision.graph.state import GraphState
from accessvision.vision.client import VisionClient
from accessvision.vision.gate import should_gate
from accessvision.vision.judge import Judge

# Estimated cost per Gemini flash request (free tier pricing).
ESTIMATED_COST_USD = 0.00125


def _log_trace(state: GraphState, node: str, detail: str = "") -> None:
    """Append a node transition to the trace log."""
    state["trace"].append(f"{node}: {detail}" if detail else node)


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------


async def init_node(state: GraphState) -> GraphState:
    """Validate inputs and initialize progress tracking."""
    _log_trace(state, "init", f"{len(state['candidates'])} candidates")
    return {
        "candidate_index": 0,
        "results": [],
        "trace": state["trace"],
    }


# --------------------------------------------------------------------------
# gate
# --------------------------------------------------------------------------


async def gate_node(state: GraphState) -> GraphState:
    """Decide whether a candidate needs model judgement.

    If AI mode is offline/degraded, or the candidate is gated (regex-detectable
    by deterministic rules), skip the judge and go straight to collect with a
    degraded/gated result. Otherwise route to judge.
    """
    idx = state["candidate_index"]

    # No candidates to process — skip to save.
    if idx >= len(state["candidates"]):
        state["current_result"] = None
        return {
            "current_result": None,
            "trace": state["trace"],
        }

    page_index, candidate = state["candidates"][idx]
    state["current_candidate"] = (page_index, candidate)

    ai_mode = state["ai_mode"]

    # Offline/degraded modes never call the model.
    if ai_mode in ("offline", "degraded"):
        _log_trace(state, "gate", f"mode={ai_mode}, skipping model")
        result = {
            "source": "ai",
            "check": candidate.check,
            "selector": candidate.selector,
            "element_key": candidate.element_key,
            "wcag": ["1.1.1"],
            "severity": Severity.SERIOUS.value,
            "title": f"AI judgement: {ai_mode} mode",
            "confidence": 0.0,
            "reasoning": f"AI mode is {ai_mode}; no model was called.",
            "model": ai_mode,
            "attempts": 0,
            "raw": {"verdict": "uncertain", "mode": ai_mode},
        }
        state["current_result"] = (page_index, result)
        return {
            "current_candidate": (page_index, candidate),
            "current_result": (page_index, result),
            "trace": state["trace"],
        }

    # Build AltContext from the candidate's context dict.
    ctx_dict = candidate.context or {}
    ctx = AltContext(
        alt=ctx_dict.get("alt", ""),
        in_link=ctx_dict.get("in_link", False),
        link_text=ctx_dict.get("link_text", ""),
        caption=ctx_dict.get("caption", ""),
        surrounding_text=ctx_dict.get("surrounding_text", ""),
        filename=ctx_dict.get("filename", ""),
        role=ctx_dict.get("role", ""),
        width=ctx_dict.get("width", 0),
        height=ctx_dict.get("height", 0),
    )

    # Gating: never send regex-detectable cases to the model.
    gate_reason = should_gate(ctx)
    if gate_reason:
        _log_trace(state, "gate", f"gated: {gate_reason}")
        result = {
            "source": "ai",
            "check": candidate.check,
            "selector": candidate.selector,
            "element_key": candidate.element_key,
            "wcag": ["1.1.1"],
            "severity": Severity.SERIOUS.value,
            "title": f"AI judgement: gated ({gate_reason})",
            "confidence": 1.0,
            "reasoning": f"Gated before model: {gate_reason}.",
            "model": "gate",
            "attempts": 0,
            "raw": {"verdict": "fail", "gated": True, "reason": gate_reason},
        }
        state["current_result"] = (page_index, result)
        return {
            "current_candidate": (page_index, candidate),
            "current_result": (page_index, result),
            "trace": state["trace"],
        }

    _log_trace(state, "gate", "sending to model")
    return {
        "current_candidate": (page_index, candidate),
        "trace": state["trace"],
    }


def _route_after_gate(state: GraphState) -> str:
    """Return the next node name after gate."""
    # If current_result is already set (gated/degraded), skip judge.
    if state.get("current_result") is not None:
        return "collect"
    return "judge"


# --------------------------------------------------------------------------
# judge
# --------------------------------------------------------------------------


async def judge_node(state: GraphState) -> GraphState:
    """Run the same-model refine loop judge on the current candidate."""
    current = state.get("current_candidate")
    if current is None:
        _log_trace(state, "judge", "no candidate, skipping")
        return {"trace": state["trace"]}

    page_index, candidate = current

    ctx_dict = candidate.context or {}
    ctx = AltContext(
        alt=ctx_dict.get("alt", ""),
        in_link=ctx_dict.get("in_link", False),
        link_text=ctx_dict.get("link_text", ""),
        caption=ctx_dict.get("caption", ""),
        surrounding_text=ctx_dict.get("surrounding_text", ""),
        filename=ctx_dict.get("filename", ""),
        role=ctx_dict.get("role", ""),
        width=ctx_dict.get("width", 0),
        height=ctx_dict.get("height", 0),
    )

    client = VisionClient(
        provider=state["provider"],
        api_key=state.get("api_key", ""),
        model=state["model"],
    )
    judge = Judge(client, state["budget"])

    image_path = candidate.crop_path or ""
    result = await judge.judge_alt(
        image_path=image_path,
        alt=ctx.alt,
        context=ctx,
        check=candidate.check,
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        selector=candidate.selector,
        element_key=candidate.element_key,
    )

    _log_trace(
        state,
        "judge",
        f"verdict={result.verdict}, confidence={result.confidence:.2f}, attempts={result.attempts}",
    )

    finding = judge.to_ai_finding(
        result,
        check=candidate.check,
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        selector=candidate.selector,
        element_key=candidate.element_key,
    )

    state["current_result"] = (page_index, finding)
    return {
        "current_candidate": (page_index, candidate),
        "current_result": (page_index, finding),
        "trace": state["trace"],
    }


# --------------------------------------------------------------------------
# collect
# --------------------------------------------------------------------------


async def collect_node(state: GraphState) -> GraphState:
    """Add the current result to results, advance index, and route."""
    result = state.get("current_result")
    if result is not None:
        state["results"].append(result)

    state["candidate_index"] += 1

    # If more candidates, loop back to gate. Otherwise save.
    if state["candidate_index"] < len(state["candidates"]):
        _log_trace(state, "collect", f"next candidate {state['candidate_index']}")
        return {
            "candidate_index": state["candidate_index"],
            "results": state["results"],
            "current_result": None,
            "trace": state["trace"],
        }

    _log_trace(state, "collect", "all candidates processed")
    return {
        "candidate_index": state["candidate_index"],
        "results": state["results"],
        "current_result": None,
        "trace": state["trace"],
    }


def _route_after_collect(state: GraphState) -> str:
    """Return the next node name after collect."""
    if state["candidate_index"] < len(state["candidates"]):
        return "gate"
    return "save"


# --------------------------------------------------------------------------
# save
# --------------------------------------------------------------------------


async def save_node(state: GraphState) -> GraphState:
    """Attach ai_findings to the correct pages and mark complete."""
    scan = state["scan"]
    results = state["results"]  # list of (page_index, finding_dict)

    from accessvision.core.schema import AiFinding

    # Build ai_findings per page.
    pages = list(scan.pages)
    for page_index, finding_dict in results:
        ai_finding = AiFinding.model_validate(finding_dict)
        page = pages[page_index]
        page.ai_findings.append(ai_finding)

    updated = scan.model_copy(update={"pages": pages})
    state["updated_scan"] = updated

    total = len(results)
    _log_trace(
        state,
        "save",
        (
            f"{total} ai_findings, "
            f"budget: {state['budget'].usage.requests} requests, "
            f"${state['budget'].usage.cost_usd:.4f}"
        ),
    )
    return {"updated_scan": updated, "trace": state["trace"]}
