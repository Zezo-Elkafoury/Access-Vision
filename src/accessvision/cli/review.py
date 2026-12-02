"""``accessvision review`` - human adjudication of AI findings.

Three commands:

- ``review list`` - List pending AI findings awaiting review.
- ``review accept <thread>`` - Accept an AI finding and promote it to a
  canonical issue.
- ``review reject <thread> [--reason]`` - Reject an AI finding and record why.

Threads are stored in ``.accessvision/review_threads.json`` and persist across
CLI invocations. No database or AI model is needed.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from accessvision.core.paths import project_root
from accessvision.review.store import ReviewStore
from accessvision.review.threads import ReviewThread, ThreadStatus

console = Console()

STORE_DIR = project_root() / ".accessvision"
THREADS_FILE = STORE_DIR / "review_threads.json"


def _thread_id_from_finding(*, page_url: str, finding: dict) -> str:
    """Stable thread ID from page URL + selector + check."""
    import hashlib

    raw = f"{page_url}|{finding.get('selector', '')}|{finding.get('check', '')}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _threads_from_scan(scan_path: Path) -> list[ReviewThread]:
    """Extract all pending AI findings from a scan.json as review threads."""
    import json as _json

    data = _json.loads(scan_path.read_text(encoding="utf-8"))
    pages = data.get("pages", [])
    threads: list[ReviewThread] = []
    for page in pages:
        page_url = page.get("url", "")
        for finding in page.get("ai_findings", []):
            thread_id = _thread_id_from_finding(page_url=page_url, finding=finding)
            threads.append(
                ReviewThread.from_ai_finding(
                    thread_id=thread_id,
                    page_url=page_url,
                    finding=finding,
                )
            )
    return threads


app = typer.Typer(help="Human adjudication of AI findings.", no_args_is_help=True)


@app.command()
def list(
    scan: Path | None = typer.Option(None, "--scan", help="scan.json to import AI findings from"),
    status: str = typer.Option("pending", "--status", help="pending | accepted | rejected | all"),
) -> None:
    """List review threads awaiting (or already) human adjudication.

    If ``--scan`` is given, AI findings from that scan are imported as new
    threads (skipping duplicates by thread ID).
    """
    store = ReviewStore()

    if scan is not None:
        if not scan.is_file():
            console.print(f"[red]Not a file: {scan}[/]")
            raise typer.Exit(2)
        new_threads = _threads_from_scan(scan)
        existing_ids = {t.thread_id for t in store.list_all()}
        imported = 0
        for thread in new_threads:
            if thread.thread_id not in existing_ids:
                store.add(thread)
                imported += 1
        if imported:
            console.print(f"[green]Imported {imported} new thread(s) from {scan}[/]")

    all_threads = store.list_all()
    if status != "all":
        all_threads = [t for t in all_threads if t.status.value == status]

    if not all_threads:
        console.print("[yellow]No review threads.[/]")
        raise typer.Exit(0)

    table = Table(title="Review threads")
    table.add_column("Thread ID", style="bold", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Check", no_wrap=True)
    table.add_column("Severity", no_wrap=True)
    table.add_column("Confidence", no_wrap=True)
    table.add_column("Page URL", overflow="fold")
    table.add_column("Selector", overflow="fold")
    table.add_column("Reasoning", overflow="fold")

    status_style = {
        "pending": "yellow",
        "accepted": "green",
        "rejected": "red",
    }
    for t in all_threads:
        table.add_row(
            t.thread_id,
            f"[{status_style.get(t.status.value, '')}]{t.status.value}[/]",
            t.check,
            t.severity.value,
            f"{t.confidence:.2f}",
            t.page_url,
            t.selector or "-",
            t.reasoning[:80] + ("…" if len(t.reasoning) > 80 else ""),
        )
    console.print(table)

    counts = store.count_by_status()
    console.print(
        f"\npending: {counts.get('pending', 0)}  "
        f"accepted: {counts.get('accepted', 0)}  "
        f"rejected: {counts.get('rejected', 0)}"
    )
    raise typer.Exit(0)


@app.command()
def accept(
    thread_id: str = typer.Argument(..., help="Review thread ID"),
) -> None:
    """Accept an AI finding and promote it to a canonical issue."""
    store = ReviewStore()
    thread = store.get(thread_id)
    if thread is None:
        console.print(f"[red]Thread not found: {thread_id}[/]")
        raise typer.Exit(2)

    if thread.status != ThreadStatus.PENDING:
        console.print(f"[yellow]Thread {thread_id} is already {thread.status.value}.[/]")
        raise typer.Exit(1)

    thread.accept()
    store.update(thread)
    console.print(f"[green]Accepted[/] thread {thread_id} - promoted to canonical issue.")
    raise typer.Exit(0)


@app.command()
def reject(
    thread_id: str = typer.Argument(..., help="Review thread ID"),
    reason: str = typer.Option("", "--reason", help="Reason for rejection"),
) -> None:
    """Reject an AI finding and record why."""
    store = ReviewStore()
    thread = store.get(thread_id)
    if thread is None:
        console.print(f"[red]Thread not found: {thread_id}[/]")
        raise typer.Exit(2)

    if thread.status != ThreadStatus.PENDING:
        console.print(f"[yellow]Thread {thread_id} is already {thread.status.value}.[/]")
        raise typer.Exit(1)

    thread.reject(reason=reason)
    store.update(thread)
    console.print(
        f"[red]Rejected[/] thread {thread_id}" + (f" - reason: {reason}" if reason else "")
    )
    raise typer.Exit(0)


__all__ = ["app"]
