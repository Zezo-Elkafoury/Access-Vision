"""Placeholders for the stages that arrive in later checkpoints.

These are registered from the very first commit so the whole pipeline shape is
visible (`accessvision --help`) from day one, and so every stage name is fixed
before any of them is written.

Each stub parses its real options and then exits 3 with the checkpoint that
will implement it. Nothing here is ever reached once the real command lands.
"""

from __future__ import annotations

from pathlib import Path
from typing import NoReturn

import typer
from rich.console import Console

console = Console()


def _pending(command: str, checkpoint: str, note: str = "") -> NoReturn:
    console.print(f"[yellow]{command}[/] is not built yet - it arrives in [bold]{checkpoint}[/].")
    if note:
        console.print(f"  {note}")
    console.print("  See docs/checkpoints/ for what is available now.")
    raise typer.Exit(3)


def register(app: typer.Typer) -> None:
    # ---- C01 ---------------------------------------------------------------
    fixtures_app = typer.Typer(
        help="Fixture site used for testing the auditor.", no_args_is_help=True
    )
    app.add_typer(fixtures_app, name="fixtures")

    @fixtures_app.command("serve")
    def fixtures_serve(port: int = typer.Option(4321, "--port")) -> None:
        """Serve the deliberately broken fixture site."""
        _pending("fixtures serve", "C01", f"will serve http://localhost:{port}")

    # ---- C02 ---------------------------------------------------------------
    @app.command()
    def page(
        url: str = typer.Argument(..., help="URL to audit"),
        out: Path = typer.Option(Path("out/page.json"), "--out", help="Write PageResult JSON here"),
        checks: str = typer.Option(
            "axe", "--checks", help="Comma-separated: axe,names,headings,target-size"
        ),
        as_json: bool = typer.Option(
            False, "--print", help="Print findings table instead of only writing JSON"
        ),
    ) -> None:
        """Audit a single page. No database, no AI."""
        _ = (url, out, checks, as_json)
        _pending("page", "C02")

    # ---- C04 ---------------------------------------------------------------
    @app.command()
    def keyboard(
        url: str = typer.Argument(..., help="URL to walk with the keyboard"),
        shots: Path = typer.Option(
            Path("out/shots"), "--shots", help="Directory for focus screenshots"
        ),
        open_sheet: bool = typer.Option(False, "--open", help="Open the focus contact sheet"),
    ) -> None:
        """Tab through a page, record focus order, capture focus states."""
        _ = (url, shots, open_sheet)
        _pending("keyboard", "C04")

    # ---- C05 ---------------------------------------------------------------
    @app.command()
    def crawl(
        site: Path = typer.Option(
            Path("fixtures/marketing.json"), "--site", help="Site config JSON"
        ),
        max_pages: int = typer.Option(50, "--max-pages"),
        out: Path = typer.Option(Path("out/scan.json"), "--out"),
        print_tree: bool = typer.Option(False, "--print-tree"),
    ) -> None:
        """Crawl many pages and emit one scan artifact."""
        _ = (site, max_pages, out, print_tree)
        _pending("crawl", "C05")

    # ---- C06 ---------------------------------------------------------------
    @app.command()
    def persist(
        artifact: Path = typer.Argument(..., help="scan.json to write into Postgres"),
    ) -> None:
        """Write a scan artifact into the database."""
        _ = artifact
        _pending("persist", "C06")

    @app.command()
    def diff(
        scan_a: int = typer.Option(..., "--scan-a"),
        scan_b: int = typer.Option(..., "--scan-b"),
    ) -> None:
        """Compare two stored scans: new / persistent / fixed."""
        _ = (scan_a, scan_b)
        _pending("diff", "C06")

    # ---- C07 ---------------------------------------------------------------
    @app.command()
    def report(
        scan: int = typer.Option(..., "--scan"),
        out: Path = typer.Option(Path("report.html"), "--out"),
        open_report: bool = typer.Option(False, "--open"),
    ) -> None:
        """Render a self-contained, self-audited report."""
        _ = (scan, out, open_report)
        _pending("report", "C07")

    # ---- C08 ---------------------------------------------------------------
    @app.command("judge-alt")
    def judge_alt(
        image: Path = typer.Argument(..., help="Cropped element image"),
        alt: str = typer.Option("", "--alt", help="Existing alt text"),
        context: Path | None = typer.Option(None, "--context", help="JSON AltContext"),
        dry_run: bool = typer.Option(False, "--dry-run", help="Print prompt, spend nothing"),
        explain: bool = typer.Option(False, "--explain", help="Print raw response and cost"),
    ) -> None:
        """Judge one image's alt text with a single model call."""
        _ = (image, alt, context, dry_run, explain)
        _pending("judge-alt", "C08")

    # ---- C09 ---------------------------------------------------------------
    graph_app = typer.Typer(help="LangGraph adjudication graphs.", no_args_is_help=True)
    app.add_typer(graph_app, name="graph")

    @graph_app.command("alt")
    def graph_alt(
        candidates: Path = typer.Option(Path("out/scan.json"), "--candidates"),
        provider: str = typer.Option("fake", "--provider", help="fake | gemini"),
        trace: bool = typer.Option(False, "--trace", help="Print every node transition"),
        ai_mode: str = typer.Option("on", "--ai-mode", help="on | degraded | offline"),
    ) -> None:
        """Run the alt-text graph over candidates."""
        _ = (candidates, provider, trace, ai_mode)
        _pending("graph alt", "C09")

    # ---- C10 ---------------------------------------------------------------
    review_app = typer.Typer(help="Human adjudication of AI findings.", no_args_is_help=True)
    app.add_typer(review_app, name="review")

    @review_app.command("list")
    def review_list() -> None:
        """List findings awaiting human review."""
        _pending("review list", "C10")

    @review_app.command("accept")
    def review_accept(thread: str = typer.Argument(...)) -> None:
        """Accept an AI finding and promote it to a canonical issue."""
        _ = thread
        _pending("review accept", "C10")

    @review_app.command("reject")
    def review_reject(
        thread: str = typer.Argument(...),
        reason: str = typer.Option("", "--reason"),
    ) -> None:
        """Reject an AI finding and record why."""
        _ = (thread, reason)
        _pending("review reject", "C10")

    # ---- C11 ---------------------------------------------------------------
    @app.command()
    def web(port: int = typer.Option(8501, "--port")) -> None:
        """Run the Streamlit dashboard."""
        _ = port
        _pending("web", "C11")

    # ---- C12 ---------------------------------------------------------------
    @app.command()
    def ci(
        url: str = typer.Option(..., "--url", help="Preview or staging URL"),
        baseline: Path = typer.Option(Path("accessvision.baseline.json"), "--baseline"),
        ai_mode: str = typer.Option("degraded", "--ai-mode"),
    ) -> None:
        """Run the audit and gate on new regressions."""
        _ = (url, baseline, ai_mode)
        _pending("ci", "C12")

    # ---- C13 ---------------------------------------------------------------
    @app.command("eval")
    def eval_cmd(
        corpus: str = typer.Option("fixture", "--corpus", help="fixture | synthetic"),
        runs: int = typer.Option(1, "--runs"),
    ) -> None:
        """Measure detection against the labelled corpus."""
        _ = (corpus, runs)
        _pending("eval", "C13")
