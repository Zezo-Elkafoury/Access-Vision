"""``accessvision web`` - run the Streamlit dashboard.

Launches the local-only Streamlit dashboard for browsing scan results and
adjudicating AI findings. No hosted demo — runs entirely on the user's machine.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import typer
from rich.console import Console

console = Console()


def register(app: typer.Typer) -> None:
    @app.command()
    def web(
        port: int = typer.Option(8501, "--port", help="Port to run the Streamlit dashboard on"),
    ) -> None:
        """Run the Streamlit dashboard for browsing scan results and AI findings."""
        app_path = Path(__file__).resolve().parent.parent / "web" / "app.py"
        if not app_path.is_file():
            console.print(f"[red]Dashboard not found: {app_path}[/]")
            raise typer.Exit(2)

        console.print(
            f"[green]Starting Streamlit dashboard[/] on port {port}…\n"
            f"  Open: [bold]http://localhost:{port}[/]\n"
            f"  [dim]Press Ctrl+C to stop.[/dim]"
        )

        try:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "streamlit",
                    "run",
                    str(app_path),
                    "--server.port",
                    str(port),
                ],
                check=True,
            )
        except KeyboardInterrupt:
            console.print("\n[yellow]Dashboard stopped.[/]")
            raise typer.Exit(0) from None
        except subprocess.CalledProcessError as exc:
            console.print(f"[red]Dashboard failed to start:[/] {exc}")
            raise typer.Exit(1) from None


__all__ = ["register"]
