"""``accessvision fixtures`` - serve and verify the labelled fixture site."""

from __future__ import annotations

import json as jsonlib
import webbrowser
from dataclasses import asdict

import typer
from rich.console import Console
from rich.table import Table

from accessvision.fixtures.ground_truth import load_ground_truth, stats, to_json, verify
from accessvision.fixtures.site import serve_blocking, site_dir

app = typer.Typer(help="Fixture site used for testing the auditor.", no_args_is_help=True)
console = Console()


@app.command("serve")
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(4321, "--port"),
    open_browser: bool = typer.Option(False, "--open", help="Open the index in a browser"),
) -> None:
    """Serve the deliberately broken fixture site."""
    gt = load_ground_truth()
    st = stats(gt)
    url = f"http://{host}:{port}/"

    console.print(f"Serving [bold]{site_dir()}[/]")
    console.print(
        f"{st.routes} routes, {st.faults} declared faults, {st.controls} control elements"
    )
    console.print(f"[green]{url}[/]   (Ctrl+C to stop)")

    if open_browser:
        webbrowser.open(url)

    try:
        serve_blocking(host=host, port=port)
    except OSError as exc:
        console.print(f"[red]Could not bind {host}:{port}[/] - {exc.strerror or exc}")
        console.print(
            "Another server may still be listening. Find it with:\n"
            f"  [bold]Get-NetTCPConnection -LocalPort {port} -State Listen "
            "| Select-Object OwningProcess[/]\n"
            "Or serve on a different port with [bold]--port[/]."
        )
        raise typer.Exit(2) from None
    except KeyboardInterrupt:
        console.print("\nStopped.")


@app.command("verify")
def verify_cmd(
    as_json: bool = typer.Option(False, "--json", help="Machine-readable output"),
) -> None:
    """Check the ground truth against the actual files. No browser needed."""
    gt = load_ground_truth()
    problems = verify(gt)
    st = stats(gt)

    if as_json:
        payload = {
            "stats": asdict(st),
            "problems": [asdict(problem) for problem in problems],
            "ok": not problems,
        }
        console.print_json(jsonlib.dumps(payload))
        raise typer.Exit(1 if problems else 0)

    table = Table(title=f"Fixture site: {gt.site}")
    table.add_column("Route", style="bold")
    table.add_column("Faults", justify="right")
    table.add_column("Detectors")
    table.add_column("Controls", justify="right")
    table.add_column("", justify="center")

    failing_routes = {problem.route for problem in problems}

    for case in gt.routes:
        detectors = ", ".join(sorted({fault.detector for fault in case.faults})) or "-"
        status = "[red]CHECK[/]" if case.route in failing_routes else "[green]OK[/]"
        table.add_row(
            case.route,
            str(len(case.faults)),
            detectors,
            str(len(case.controls)),
            status,
        )
    console.print(table)

    detector_counts = ", ".join(f"{name} {count}" for name, count in st.by_detector.items())
    severity_counts = ", ".join(f"{name} {count}" for name, count in st.by_severity.items())
    console.print(
        f"\n{st.routes} routes, {st.faults} faults, {st.controls} controls\n"
        f"by detector: {detector_counts}\n"
        f"by severity: {severity_counts}"
    )

    if problems:
        console.print("\n[bold red]Problems[/]")
        for problem in problems:
            console.print(f"  [red]{problem.route}[/] {problem.kind}: {problem.detail}")
        raise typer.Exit(1)

    console.print("\n[green]Ground truth verified.[/] Every selector resolves to a real element.")
    raise typer.Exit(0)


@app.command("dump")
def dump() -> None:
    """Print the ground truth as JSON."""
    console.print_json(to_json(load_ground_truth()))
