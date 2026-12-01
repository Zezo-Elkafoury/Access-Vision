"""Database lifecycle commands. Everything shells out or talks to Postgres,
so no Docker knowledge is needed beyond `accessvision db up`.
"""

from __future__ import annotations

import subprocess

import typer
from rich.console import Console
from sqlalchemy import create_engine, text

from accessvision.config import get_settings
from accessvision.core.paths import project_root

app = typer.Typer(help="Local Postgres lifecycle.", no_args_is_help=True)
console = Console()


def _compose(*args: str, timeout: float = 180) -> subprocess.CompletedProcess[str]:
    root = project_root()
    if not (root / "docker-compose.yml").is_file():
        console.print(f"[red]No docker-compose.yml at {root}[/]")
        raise typer.Exit(2)
    try:
        return subprocess.run(
            ["docker", "compose", *args],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        console.print("[red]docker is not on PATH.[/] Install Docker Desktop.")
        raise typer.Exit(2) from None
    except subprocess.TimeoutExpired:
        console.print("[red]docker compose timed out.[/]")
        raise typer.Exit(2) from None


@app.command()
def up() -> None:
    """Start Postgres and wait for it to be healthy."""
    console.print("Starting Postgres (host port 5433)...")
    proc = _compose("up", "-d", "--wait", "db")
    if proc.returncode != 0:
        console.print((proc.stderr or proc.stdout).strip())
        console.print(
            "[red]Could not start Postgres.[/] Is Docker Desktop running? "
            "Run `accessvision doctor`."
        )
        raise typer.Exit(2)
    settings = get_settings()
    console.print(f"[green]Up.[/] {settings.database_url}")


@app.command()
def down() -> None:
    """Stop Postgres. Data is kept in the named volume."""
    proc = _compose("down")
    if proc.returncode != 0:
        console.print((proc.stderr or proc.stdout).strip())
        raise typer.Exit(2)
    console.print("[green]Stopped.[/]")


@app.command()
def psql() -> None:
    """Open an interactive psql shell inside the container."""
    root = project_root()
    subprocess.run(
        ["docker", "compose", "exec", "db", "psql", "-U", "accessvision", "-d", "accessvision"],
        cwd=root,
        check=False,
    )


def _alembic_config() -> object:
    from alembic.config import Config

    root = project_root()
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src" / "accessvision" / "db" / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().sync_database_url)
    return cfg


@app.command()
def migrate() -> None:
    """Apply all migrations up to head."""
    from alembic import command

    try:
        command.upgrade(_alembic_config(), "head")  # type: ignore[arg-type]
    except Exception as exc:
        console.print(f"[red]Migration failed:[/] {exc}")
        raise typer.Exit(2) from None
    console.print("[green]Schema at head.[/]")


@app.command()
def reset() -> None:
    """Drop the public schema, recreate it, then migrate. Dev only."""
    settings = get_settings()
    engine = create_engine(settings.sync_database_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            conn.execute(text("drop schema if exists public cascade"))
            conn.execute(text("create schema public"))
    except Exception as exc:
        console.print(f"[red]Could not reset:[/] {exc}")
        raise typer.Exit(2) from None
    finally:
        engine.dispose()
    console.print("[green]Schema dropped.[/] Migrating...")
    migrate()


@app.command()
def status() -> None:
    """Show the current migration revision."""
    from alembic.runtime.migration import MigrationContext

    settings = get_settings()
    engine = create_engine(settings.sync_database_url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    except Exception as exc:
        console.print(f"[red]Cannot reach database:[/] {exc}")
        raise typer.Exit(2) from None
    finally:
        engine.dispose()
    console.print(f"current revision: [bold]{current or '(none)'}[/]")


__all__ = ["app"]
