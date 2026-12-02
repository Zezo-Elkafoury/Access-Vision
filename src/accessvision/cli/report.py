"""``accessvision report`` - render a ScanResult as a self-contained HTML report.

Reads a ``scan.json`` (or a single-page ``page.json``) produced by
``accessvision crawl`` / ``accessvision page`` and writes a self-contained
``report.html`` — the self-audited WCAG 2.2 AA claim for the scanned site.

No database, no AI. Pure transformation of deterministic findings into HTML.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import typer
from rich.console import Console

from accessvision.core.schema import PageResult, ScanResult
from accessvision.report.renderer import render_html

console = Console()


def _load_result(path: Path) -> ScanResult:
    """Load a scan.json or page.json and normalise to a ScanResult."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if "pages" in data:
        return ScanResult.model_validate(data)
    # Single page result -> wrap into a one-page scan.
    page = PageResult.model_validate(data)
    return ScanResult(
        schema_version=1,
        site_name=page.url,
        base_url=page.url,
        started_at=datetime.now(),
        finished_at=None,
        pages=[page],
    )


def register(app: typer.Typer) -> None:
    @app.command()
    def report(
        scan: Path = typer.Argument(..., help="scan.json or page.json to render"),
        out: Path = typer.Option(Path("report.html"), "--out", help="Where to write report.html"),
        open_report: bool = typer.Option(
            False, "--open", help="Open the report in the default browser"
        ),
    ) -> None:
        """Render a ScanResult JSON artefact as a self-contained HTML report."""
        if not scan.is_file():
            console.print(f"[red]Not a file: {scan}[/]")
            raise typer.Exit(2)

        result = _load_result(scan)
        html = render_html(result)

        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
        console.print(
            f"[green]Wrote report[/] {out} "
            f"({result.total_findings()} finding(s) across {len(result.pages)} page(s))"
        )

        if open_report:
            import webbrowser

            webbrowser.open(str(out.resolve()))

        raise typer.Exit(0)
