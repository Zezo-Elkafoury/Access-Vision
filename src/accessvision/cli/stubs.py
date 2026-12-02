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
    # crawl is implemented in cli/crawl.py (C05). Stub removed.

    # ---- C06 ---------------------------------------------------------------
    # persist is implemented in cli/persist.py (C06). Stub removed.

    @app.command()
    def diff(
        scan_a: int = typer.Option(..., "--scan-a"),
        scan_b: int = typer.Option(..., "--scan-b"),
    ) -> None:
        """Compare two stored scans: new / persistent / fixed."""
        _ = (scan_a, scan_b)
        _pending("diff", "C06")

    # ---- C07 ---------------------------------------------------------------
    # report is implemented in cli/report.py (C07). Stub removed.

    # ---- C08 ---------------------------------------------------------------
    # judge-alt is implemented in cli/judge_alt.py (C08). Stub removed.

    # ---- C09 ---------------------------------------------------------------
    # graph alt is implemented in cli/graph.py (C09). Stub removed.

    # ---- C10 ---------------------------------------------------------------
    # review is implemented in cli/review.py (C10). Stub removed.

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
