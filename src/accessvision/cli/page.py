"""``accessvision page`` - audit one page with no database and no model."""

from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from accessvision.core.schema import PageResult
from accessvision.scan.page import (
    DEFAULT_CHECKS,
    SUPPORTED_CHECKS,
    AuditOptions,
    audit_page,
    unsupported,
)

console = Console()


def to_url(target: str) -> str:
    """Accept a URL, or a local file path for auditing generated HTML."""
    if target.startswith(("http://", "https://", "file://")):
        return target
    candidate = Path(target)
    if candidate.is_file():
        return candidate.resolve().as_uri()
    raise typer.BadParameter(f"not a URL and not an existing file: {target}")


def _render(result: PageResult) -> None:
    if result.error:
        console.print(f"[red]Could not load {result.url}[/]\n{result.error}")
        return

    by_source = Counter(finding.source.value for finding in result.deterministic)
    mixed = ", ".join(f"{count} {source}" for source, count in sorted(by_source.items()))
    console.print(
        f"[bold]{result.url}[/]  \u00b7  {result.status}  \u00b7  {result.duration_ms} ms  "
        f"\u00b7  {len(result.deterministic)} finding(s)" + (f" ({mixed})" if by_source else "")
    )
    if result.axe_incomplete:
        console.print(
            f"[yellow]{result.axe_incomplete} result(s) axe could not decide[/] "
            "- counted, not reported."
        )
    if result.unstable:
        console.print("[yellow]Page never settled; findings may be incomplete.[/]")

    if not result.deterministic:
        console.print("[green]No WCAG 2.2 A/AA violations found.[/]")
        return

    table = Table(show_lines=False, pad_edge=False)
    table.add_column("Severity", style="bold", no_wrap=True)
    table.add_column("Src", no_wrap=True)
    table.add_column("Rule", no_wrap=True)
    table.add_column("WCAG", no_wrap=True)
    table.add_column("Element", overflow="fold")
    table.add_column("Message", overflow="fold")

    colours = {
        "critical": "red",
        "serious": "yellow",
        "moderate": "cyan",
        "minor": "dim",
    }
    source_style = {"axe": "magenta", "custom": "blue", "ai": "green"}
    for finding in result.deterministic:
        table.add_row(
            f"[{colours[finding.severity.value]}]{finding.severity.value}[/]",
            f"[{source_style.get(finding.source.value, '')}]{finding.source.value}[/]",
            finding.rule_id,
            ", ".join(finding.wcag) or "-",
            finding.selector or "-",
            finding.title,
        )
    console.print(table)


def register(app: typer.Typer) -> None:
    @app.command()
    def page(
        url: str = typer.Argument(..., help="URL, or a local HTML file to audit"),
        out: Path = typer.Option(
            Path("out/page.json"), "--out", help="Where to write PageResult JSON"
        ),
        checks: str = typer.Option(
            "axe,names,headings,target-size,keyboard",
            "--checks",
            help="Comma-separated: axe,names,headings,target-size,keyboard",
        ),
        as_json: bool = typer.Option(False, "--json", help="Print JSON instead of a table"),
        write: bool = typer.Option(True, "--write/--no-write", help="Write the JSON artefact"),
        screenshot: Path | None = typer.Option(
            None, "--screenshot", help="Also save a full-page screenshot"
        ),
        timeout: int = typer.Option(20, "--timeout", help="Per-page timeout in seconds"),
        crops: bool = typer.Option(
            True, "--crops/--no-crops", help="Capture element crops for AI vision"
        ),
        crop_dir: Path = typer.Option(
            Path("out/crops"), "--crop-dir", help="Directory for element crops"
        ),
    ) -> None:
        """Audit a single page. No database, no AI."""
        target = to_url(url)
        if target.startswith("file:"):
            console.print(
                "[yellow]Local file:[/] root-relative assets such as /assets/site.css will not "
                "resolve, so contrast and layout findings may be wrong. Serve the folder instead "
                "(for example `accessvision fixtures serve`)."
            )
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
            screenshot=screenshot,
            crop_dir=crop_dir if crops else None,
        )

        result = asyncio.run(audit_page(target, options))

        if as_json:
            typer.echo(result.model_dump_json(indent=2))
        else:
            _render(result)

        if write:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(result.model_dump_json(indent=2), encoding="utf-8")
            if not as_json:
                console.print(f"\nWrote [bold]{out}[/]")

        raise typer.Exit(2 if result.error else 0)
