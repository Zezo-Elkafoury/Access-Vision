"""``accessvision crawl`` - crawl a site and emit a ScanResult JSON artefact.

No database, no AI. Discovers same-host links breadth-first from a seed URL,
audits every page sharing one browser, and writes one portable ScanResult JSON.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console

from accessvision.cli.page import SUPPORTED_CHECKS, to_url
from accessvision.core.schema import ScanResult
from accessvision.scan.crawl import crawl_site
from accessvision.scan.page import DEFAULT_CHECKS, AuditOptions, unsupported

console = Console()


def _render(summary: ScanResult) -> None:
    console.print(
        f"[bold]{summary.base_url}[/]  \u00b7  "
        f"{len(summary.pages)} page(s)  \u00b7  "
        f"{summary.total_findings()} finding(s)  \u00b7  "
        f"{summary.errored_pages} errored"
    )
    if summary.deferred_candidates:
        console.print(
            f"[yellow]{summary.deferred_candidates} AI candidate(s) deferred to review[/]"
        )
    by_severity = summary.counts_by_severity()
    parts = [f"{count} {sev}" for sev, count in sorted(by_severity.items()) if count]
    if parts:
        console.print("  " + ", ".join(parts))


def register(app: typer.Typer) -> None:
    @app.command()
    def crawl(
        url: str = typer.Argument(..., help="Seed URL to crawl"),
        max_pages: int = typer.Option(50, "--max-pages", help="Maximum number of pages to crawl"),
        checks: str = typer.Option(
            "axe,names,headings,target-size,keyboard",
            "--checks",
            help=f"Comma-separated: {', '.join(sorted(SUPPORTED_CHECKS))}",
        ),
        out: Path = typer.Option(
            Path("out/scan.json"), "--out", help="Where to write ScanResult JSON"
        ),
        write: bool = typer.Option(True, "--write/--no-write", help="Write the JSON artefact"),
        timeout: int = typer.Option(20, "--timeout", help="Per-page timeout in seconds"),
        crops: bool = typer.Option(
            True, "--crops/--no-crops", help="Capture element crops for AI vision"
        ),
        crop_dir: Path = typer.Option(
            Path("out/crops"), "--crop-dir", help="Directory for element crops"
        ),
    ) -> None:
        """Crawl a site and emit one ScanResult JSON artefact. No database, no AI."""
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
            crop_dir=crop_dir if crops else None,
        )

        result = asyncio.run(crawl_site(target, max_pages=max_pages, options=options))

        _render(result)

        if write:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            console.print(f"\nWrote [bold]{out}[/]")

        raise typer.Exit(1 if result.errored_pages else 0)
