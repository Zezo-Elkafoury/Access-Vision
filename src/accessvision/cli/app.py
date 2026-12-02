"""Command line entry point."""

from __future__ import annotations

import typer
from rich.console import Console

from accessvision import __version__
from accessvision.cli import ci as ci_cli
from accessvision.cli import crawl as crawl_cli
from accessvision.cli import db as db_cli
from accessvision.cli import doctor as doctor_cli
from accessvision.cli import eval as eval_cli
from accessvision.cli import fixtures as fixtures_cli
from accessvision.cli import graph as graph_cli
from accessvision.cli import judge_alt as judge_alt_cli
from accessvision.cli import page as page_cli
from accessvision.cli import persist as persist_cli
from accessvision.cli import report as report_cli
from accessvision.cli import review as review_cli
from accessvision.cli import stubs
from accessvision.cli import web as web_cli

console = Console()

app = typer.Typer(
    name="accessvision",
    help=(
        "Deterministic-first accessibility auditor.\n\n"
        "Rules where rules work, a model only where judgement is required,\n"
        "and a human adjudicating anything the model is unsure about."
    ),
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)

app.add_typer(db_cli.app, name="db")
app.add_typer(fixtures_cli.app, name="fixtures")
page_cli.register(app)
crawl_cli.register(app)
persist_cli.register(app)
report_cli.register(app)
judge_alt_cli.register(app)
app.add_typer(review_cli.app, name="review")
app.add_typer(graph_cli.app, name="graph")
web_cli.register(app)
ci_cli.register(app)
eval_cli.register(app)


@app.callback(invoke_without_command=True)
def _root(
    show_version: bool = typer.Option(
        False,
        "--version",
        "-V",
        help="Print the version and exit.",
        is_eager=True,
    ),
) -> None:
    if show_version:
        console.print(f"accessvision {__version__}")
        raise typer.Exit()


@app.command()
def version() -> None:
    """Print the version."""
    console.print(f"accessvision {__version__}")


@app.command()
def doctor(
    strict: bool = typer.Option(False, "--strict", help="Exit 1 on any non-ok check"),
) -> None:
    """Check the local environment and say how to fix anything missing."""
    results = doctor_cli.run_checks()
    doctor_cli.render(results, console)
    raise typer.Exit(doctor_cli.exit_code(results, strict))


stubs.register(app)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
