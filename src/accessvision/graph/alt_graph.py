"""LangGraph compilation for the alt-text adjudication graph.

Builds and compiles a ``StateGraph`` that processes alt-text candidates
through gate → judge → collect, looping until all candidates are done, then
saves the results back into the scan.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from accessvision.graph.nodes import (
    _route_after_collect,
    _route_after_gate,
    collect_node,
    gate_node,
    init_node,
    judge_node,
    save_node,
)
from accessvision.graph.state import GraphState


def build_graph() -> StateGraph:
    """Build the alt-text adjudication StateGraph."""
    builder = StateGraph(GraphState)

    # Nodes
    builder.add_node("init", init_node)
    builder.add_node("gate", gate_node)
    builder.add_node("judge", judge_node)
    builder.add_node("collect", collect_node)
    builder.add_node("save", save_node)

    # Edges
    builder.add_edge("init", "gate")

    # Conditional: gate → judge (needs model) or collect (gated/degraded)
    builder.add_conditional_edges(
        "gate",
        _route_after_gate,
        {
            "judge": "judge",
            "collect": "collect",
        },
    )

    # judge → collect
    builder.add_edge("judge", "collect")

    # Conditional: collect → gate (more candidates) or save (done)
    builder.add_conditional_edges(
        "collect",
        _route_after_collect,
        {
            "gate": "gate",
            "save": "save",
        },
    )

    # save → END
    builder.add_edge("save", END)

    # Entry point
    builder.set_entry_point("init")

    return builder


def compile_graph() -> object:
    """Build and compile the graph, returning the compiled Runnable."""
    return build_graph().compile()
