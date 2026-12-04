"""``accessvision graph alt`` - run the alt-text LangGraph over candidates.

Loads a scan.json produced by ``accessvision crawl`` (or ``page``), extracts
all ``ai_candidates`` from every page, and runs each through the LangGraph
adjudication flow (gate → judge → collect → save). Results are written back
as ``ai_findings`` on the scan.

No database. The graph shares one budget across all candidates, so the hard
cost ceiling applies to the whole batch.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console

from accessvision.config import get_settings
from accessvision.core.schema import ScanResult
from accessvision.graph.alt_graph import compile_graph
from accessvision.graph.state import GraphState

console = Console(stderr=True)

app = typer.Typer(help="LangGraph adjudication graphs.", no_args_is_help=True)


def _extract_candidates(scan: ScanResult) -> list:
    """Flatten all ai_candidates from every page, tracking page index."""
    candidates: list = []
    for page_index, page in enumerate(scan.pages):
        for candidate in page.ai_candidates:
            candidates.append((page_index, candidate))
    return candidates


def _build_initial_state(
    scan: ScanResult,
    candidates: list,
    *,
    provider: str,
    ai_mode: str,
    max_cost_usd: float,
    model: str = "",
) -> GraphState:
    """Build the initial GraphState from a scan and its candidates."""
    from accessvision.vision.budget import AiBudget

    settings = get_settings()

    return GraphState(
        scan=scan,
        candidates=candidates,
        ai_mode=ai_mode,
        provider=provider,
        model=model or settings.ai_judge_model,
        api_key=settings.gemini_api_key,
        budget=AiBudget(max_cost_usd=max_cost_usd),
        trace=[],
        candidate_index=0,
        results=[],
    )


@app.command()
def alt(
    candidates: Path = typer.Option(
        Path("out/scan.json"), "--candidates", help="scan.json containing ai_candidates"
    ),
    provider: str = typer.Option("fake", "--provider", help="fake | gemini"),
    trace: bool = typer.Option(False, "--trace", help="Print every node transition"),
    ai_mode: str = typer.Option("on", "--ai-mode", help="on | degraded | offline"),
    max_cost_usd: float = typer.Option(1.50, "--max-cost-usd", help="Hard cost ceiling in USD"),
    model: str = typer.Option(
        "", "--model", help="Override AI_JUDGE_MODEL from .env (e.g. gemini-3.5-flash)"
    ),
    out: Path = typer.Option(
        Path("out/scan.graph.json"), "--out", help="Where to write updated scan.json"
    ),
) -> None:
    """Run the alt-text graph over all candidates in a scan.json.

    Each candidate flows through gate → judge → collect. Gated candidates
    (regex-detectable) never reach the model. Results are written as
    ``ai_findings`` on the output scan.
    """
    if not candidates.is_file():
        console.print(f"[red]Not a file: {candidates}[/]")
        raise typer.Exit(2)

    scan_data = json.loads(candidates.read_text(encoding="utf-8"))
    scan = ScanResult.model_validate(scan_data)

    cand_list = _extract_candidates(scan)
    console.print(
        f"[bold]{len(cand_list)} candidate(s)[/] from {candidates} "
        f"(provider={provider}, ai_mode={ai_mode})"
    )

    initial_state = _build_initial_state(
        scan,
        cand_list,
        provider=provider,
        ai_mode=ai_mode,
        max_cost_usd=max_cost_usd,
        model=model,
    )

    if not cand_list:
        console.print("[yellow]No candidates to process.[/] No AI findings to adjudicate.")
        raise typer.Exit(0)

    graph = compile_graph()

    # Run the graph.
    final_state = asyncio.run(graph.ainvoke(initial_state))

    updated_scan = final_state.get("updated_scan")
    if updated_scan is None:
        console.print("[red]Graph did not produce an updated scan.[/]")
        raise typer.Exit(2)

    if trace:
        console.print("\n[bold]Trace:[/]")
        for entry in final_state.get("trace", []):
            console.print(f"  {entry}")

    budget = final_state.get("budget")
    if budget is not None:
        u = budget.usage
        total_findings = sum(len(p.ai_findings) for p in updated_scan.pages)
        console.print(
            f"[green]Done[/] — {total_findings} ai_finding(s), "
            f"{u.requests} request(s), ${u.cost_usd:.4f} spent, "
            f"${budget.remaining_cost_usd():.4f} remaining"
        )

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(updated_scan.model_dump_json(indent=2), encoding="utf-8")
    console.print(f"Wrote [bold]{out}[/]")

    raise typer.Exit(0)


__all__ = ["app"]
