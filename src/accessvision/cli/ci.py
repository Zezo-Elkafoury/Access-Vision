"""``accessvision ci`` - run the CI gate on new regressions.

Crawls a URL, compares findings against a baseline, and fails on new
serious/critical deterministic findings. AI findings never gate CI.

Runs in ``degraded`` AI mode by default (no model calls).

Usage:

    accessvision ci --url http://staging.example.com/ \
        --baseline accessvision.baseline.json --ai-mode degraded
"""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from accessvision.ci.gate import GateResult, gate_scan
from accessvision.cli.page import SUPPORTED_CHECKS, to_url
from accessvision.core.schema import ScanResult
from accessvision.scan.crawl import crawl_site
from accessvision.scan.page import DEFAULT_CHECKS, AuditOptions, unsupported

console = Console()


def _load_baseline(path: Path) -> ScanResult | None:
    """Load a baseline ScanResult from JSON, or None if it doesn't exist."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return ScanResult.model_validate(data)
    except Exception:
        return None


def _render_gate_result(result: GateResult) -> None:
    """Render the CI gate outcome as a Rich table."""
    if result.passed:
        console.print("[green]CI gate PASSED[/] - no new serious/critical regressions.")
    else:
        console.print("[red]CI gate FAILED[/] - new serious/critical regressions found.")

    console.print(
        f"  Current scan: {result.total_current} finding(s)  "
        f"Baseline: {result.total_baseline} finding(s)"
    )

    if result.new_critical:
        console.print(f"\n[red]New critical ({len(result.new_critical)}):[/]")
        for f in result.new_critical:
            console.print(f"  • {f.rule_id} · {f.selector}")
            console.print(f"    {f.title}  ({', '.join(f.wcag) if f.wcag else '-'})")

    if result.new_serious:
        console.print(f"\n[yellow]New serious ({len(result.new_serious)}):[/]")
        for f in result.new_serious:
            console.print(f"  • {f.rule_id} · {f.selector}")
            console.print(f"    {f.title}  ({', '.join(f.wcag) if f.wcag else '-'})")

    if result.new_moderate:
        console.print(
            f"\n[cyan]New moderate ({len(result.new_moderate)}):[/] (reported, not gating)"
        )

    if result.new_minor:
        console.print(f"\n[dim]New minor ({len(result.new_minor)}):[/] (reported, not gating)")


def register(app: typer.Typer) -> None:
    @app.command()
    def ci(
        url: str = typer.Option(..., "--url", help="Preview or staging URL to crawl"),
        baseline: Path = typer.Option(
            Path("accessvision.baseline.json"),
            "--baseline",
            help="Baseline scan.json to compare against",
        ),
        ai_mode: str = typer.Option("degraded", "--ai-mode", help="on | degraded | offline"),
        max_pages: int = typer.Option(50, "--max-pages", help="Maximum number of pages to crawl"),
        checks: str = typer.Option(
            "axe,names,headings,target-size,keyboard",
            "--checks",
            help=f"Comma-separated: {', '.join(sorted(SUPPORTED_CHECKS))}",
        ),
        out: Path = typer.Option(
            Path("out/scan.ci.json"), "--out", help="Where to write current scan.json"
        ),
        write: bool = typer.Option(
            True, "--write/--no-write", help="Write the current scan JSON artefact"
        ),
        update_baseline: bool = typer.Option(
            False, "--update-baseline", help="Update baseline after a passing gate"
        ),
        timeout: int = typer.Option(20, "--timeout", help="Per-page timeout in seconds"),
    ) -> None:
        """Crawl a URL and gate on new serious/critical regressions vs baseline.

        AI findings never gate CI. Only deterministic findings (axe + custom)
        at serious/critical severity cause a non-zero exit.
        """
        target = to_url(url)
        requested = tuple(part.strip() for part in checks.split(",") if part.strip())
        unknown = unsupported(requested)
        if unknown:
            console.print(
                f"[red]Unknown check(s): {', '.join(unknown)}[/]\n"
                f"Known checks: {', '.join(sorted(SUPPORTED_CHECKS))}"
            )
            raise typer.Exit(2)
        supported = (
            tuple(check for check in requested if check in SUPPORTED_CHECKS) or DEFAULT_CHECKS
        )

        options = AuditOptions(
            checks=supported,
            timeout_ms=max(1, timeout) * 1000,
        )

        console.print(f"[bold]Crawling[/] {target} (max {max_pages} pages, ai_mode={ai_mode})")
        result = crawl_site(target, max_pages=max_pages, options=options)

        if write:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"Wrote [bold]{out}[/]")

        baseline = _load_baseline(baseline)
        gate = gate_scan(baseline, result)

        _render_gate_result(gate)

        if gate.passed and update_baseline:
            baseline.parent.mkdir(parents=True, exist_ok=True)
            baseline.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"Updated baseline [bold]{baseline}[/]")

        if gate.passed:
            raise typer.Exit(0)
        else:
            raise typer.Exit(1)


__all__ = ["GateResult", "gate_scan", "register"]
