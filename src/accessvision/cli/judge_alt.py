"""``accessvision judge-alt`` - judge one image's alt text with AI.

Takes a cropped element image, existing alt text, and optional JSON context,
and returns an AI judgment. The result is an ``AiFinding``-compatible dict
that is kept structurally separate from deterministic findings.

No database. The model is called at most once per invocation (single
candidate judge; the graph-based multi-candidate flow arrives at C09).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
from rich.console import Console

from accessvision.config import get_settings
from accessvision.core.schema import AltContext, Severity
from accessvision.vision.budget import AiBudget
from accessvision.vision.client import VisionClient
from accessvision.vision.gate import should_gate
from accessvision.vision.judge import Judge

console = Console(stderr=True)


def register(app: typer.Typer) -> None:
    @app.command()
    def judge_alt(
        image: Path = typer.Argument(..., help="Cropped element image path"),
        alt: str = typer.Option("", "--alt", help="Existing alt text"),
        context: Path | None = typer.Option(None, "--context", help="JSON AltContext file"),
        dry_run: bool = typer.Option(False, "--dry-run", help="Print prompt, spend nothing"),
        explain: bool = typer.Option(False, "--explain", help="Print raw response and cost"),
        provider: str = typer.Option("gemini", "--provider", help="gemini | fake"),
        model: str = typer.Option("", "--model", help="Override model id from .env"),
        ai_mode: str = typer.Option("on", "--ai-mode", help="on | degraded | offline"),
        max_cost_usd: float = typer.Option(1.50, "--max-cost-usd", help="Hard cost ceiling in USD"),
    ) -> None:
        """Judge one image's alt text with a single model call.

        The result is printed as JSON and kept in ``ai_findings`` — it never
        becomes a canonical issue without human review (C10).
        """
        if not image.is_file():
            console.print(f"[red]Not a file: {image}[/]")
            raise typer.Exit(2)

        # Load context.
        ctx = AltContext(alt=alt)
        if context is not None:
            if not context.is_file():
                console.print(f"[red]Not a file: {context}[/]")
                raise typer.Exit(2)
            ctx = AltContext.model_validate_json(context.read_text(encoding="utf-8"))
            # Override alt from --alt if explicitly provided.
            if alt:
                ctx.alt = alt

        settings = get_settings()

        # --- AI mode handling ---
        if ai_mode == "offline":
            console.print(
                "[yellow]AI mode: offline[/] — no model calls. Returning degraded result."
            )
            result = {
                "source": "ai",
                "check": "alt_quality",
                "selector": "",
                "element_key": "",
                "wcag": ["1.1.1"],
                "severity": Severity.SERIOUS.value,
                "title": "AI judgement: offline mode",
                "confidence": 0.0,
                "reasoning": "AI mode is offline; no model was called.",
                "model": "offline",
                "attempts": 0,
                "raw": {"verdict": "uncertain"},
            }
            typer.echo(json.dumps(result, indent=2))
            raise typer.Exit(0)

        if ai_mode == "degraded":
            console.print(
                "[yellow]AI mode: degraded[/] — no model calls. Returning degraded result."
            )
            result = {
                "source": "ai",
                "check": "alt_quality",
                "selector": "",
                "element_key": "",
                "wcag": ["1.1.1"],
                "severity": Severity.SERIOUS.value,
                "title": "AI judgement: degraded mode",
                "confidence": 0.0,
                "reasoning": ("AI mode is degraded; no model was called (CI safe)."),
                "model": "degraded",
                "attempts": 0,
                "raw": {"verdict": "uncertain"},
            }
            typer.echo(json.dumps(result, indent=2))
            raise typer.Exit(0)

        # ai_mode == "on"

        # --- Gating: never send regex-detectable cases to the model ---
        gate_reason = should_gate(ctx)
        if gate_reason:
            console.print(f"[yellow]Gated[/] — {gate_reason}. Not sent to model.")
            result = {
                "source": "ai",
                "check": "alt_quality",
                "selector": "",
                "element_key": "",
                "wcag": ["1.1.1"],
                "severity": Severity.SERIOUS.value,
                "title": f"AI judgement: gated ({gate_reason})",
                "confidence": 1.0,
                "reasoning": f"Gated before model: {gate_reason}.",
                "model": "gate",
                "attempts": 0,
                "raw": {
                    "verdict": "fail",
                    "gated": True,
                    "reason": gate_reason,
                },
            }
            typer.echo(json.dumps(result, indent=2))
            raise typer.Exit(0)

        # --- Dry run: print prompt, spend nothing ---
        if dry_run:
            client = VisionClient(
                provider=provider,
                api_key=settings.gemini_api_key,
                model=settings.ai_judge_model,
            )
            prompt = client._build_prompt(image, alt, ctx)
            console.print("[bold]Dry run — prompt only, no model call:[/]")
            console.print(prompt)
            raise typer.Exit(0)

        # --- Actual model call ---
        budget = AiBudget(max_cost_usd=max_cost_usd)
        client = VisionClient(
            provider=provider,
            api_key=settings.gemini_api_key,
            model=model or settings.ai_judge_model,
        )
        judge = Judge(client, budget)

        result = asyncio.run(
            judge.judge_alt(
                image_path=str(image),
                alt=alt,
                context=ctx,
                check="alt_quality",
                wcag=["1.1.1"],
                severity=Severity.SERIOUS,
                selector="",
                element_key="",
            )
        )

        finding = judge.to_ai_finding(
            result,
            check="alt_quality",
            wcag=["1.1.1"],
            severity=Severity.SERIOUS,
            selector="",
            element_key="",
        )

        if explain:
            console.print(f"[bold]Model:[/] {result.model}")
            console.print(f"[bold]Attempts:[/] {result.attempts}")
            console.print(f"[bold]Cost:[/] ${result.cost_usd:.6f}")
            console.print(f"[bold]Budget remaining:[/] ${budget.remaining_cost_usd():.6f}")
            console.print(f"[bold]Raw verdict:[/] {result.verdict}")

        typer.echo(json.dumps(finding, indent=2))
        raise typer.Exit(0)


__all__ = ["register"]
