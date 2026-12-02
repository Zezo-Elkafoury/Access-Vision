"""``accessvision persist`` - write a ScanResult JSON artefact into Postgres.

Reads a ``scan.json`` produced by ``accessvision crawl`` (or ``page``) and
normalizes it into the sites / scans / scan_pages / issues /
issue_occurrences tables. Nothing here calls a model; it is purely
deterministic persistence.

Uses the sync (psycopg) engine because it runs from the CLI.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import typer
from rich.console import Console
from sqlalchemy import select
from sqlalchemy.orm import Session

from accessvision.config import get_settings
from accessvision.core.schema import Finding
from accessvision.db import models
from accessvision.db.engine import sync_engine

console = Console()


def _parse_dt(value: str | None) -> datetime | None:
    """Parse an ISO-8601 datetime string from JSON, returning None if absent."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def _find_or_create_site(session: Session, base_url: str) -> models.Site:
    """Return the site for ``base_url``, inserting it if absent."""
    site = session.execute(
        select(models.Site).where(models.Site.base_url == base_url)
    ).scalar_one_or_none()
    if site is not None:
        return site
    site = models.Site(name=base_url, base_url=base_url)
    session.add(site)
    session.flush()
    return site


def _find_or_create_issue(session: Session, finding: Finding) -> models.Issue:
    """Return the canonical issue for a finding, inserting if absent.

    Issues are deduplicated by (rule_id, wcag, severity, source) so the same
    rule firing on many pages shares one row.
    """
    # We can't query by a computed key directly, so match on the columns.
    issue = session.execute(
        select(models.Issue).where(
            models.Issue.rule_id == finding.rule_id,
            models.Issue.wcag == finding.wcag,
            models.Issue.severity == finding.severity.value,
            models.Issue.source == finding.source.value,
        )
    ).scalar_one_or_none()
    if issue is not None:
        return issue
    issue = models.Issue(
        rule_id=finding.rule_id,
        wcag=finding.wcag,
        severity=finding.severity.value,
        source=finding.source.value,
        title=finding.title,
        dom_snippet=finding.dom_snippet,
    )
    session.add(issue)
    session.flush()
    return issue


def _persist_scan_result(session: Session, site: models.Site, scan_data: dict) -> models.Scan:
    """Insert one scan and all of its pages / findings."""
    scan = models.Scan(
        site_id=site.id,
        started_at=_parse_dt(scan_data.get("started_at")),
        finished_at=_parse_dt(scan_data.get("finished_at")),
        total_pages=scan_data.get("total_pages", len(scan_data.get("pages", []))),
        total_findings=scan_data.get("total_findings", 0),
        errored_pages=scan_data.get("errored_pages", 0),
        ai_mode=scan_data.get("ai_mode", "on"),
    )
    session.add(scan)
    session.flush()

    total_findings = 0
    for page_data in scan_data.get("pages", []):
        findings = page_data.get("deterministic", [])
        total_findings += len(findings)

        page = models.ScanPage(
            scan_id=scan.id,
            url=page_data.get("url", ""),
            url_key=page_data.get("url_key", ""),
            status=page_data.get("status", 0),
            duration_ms=page_data.get("duration_ms", 0),
            deterministic=findings,
            ai_candidates=page_data.get("ai_candidates", []),
            axe_incomplete=page_data.get("axe_incomplete", 0),
            tool_versions=page_data.get("tool_versions", {}),
            error=page_data.get("error"),
            unstable=page_data.get("unstable", False),
        )
        session.add(page)
        session.flush()

        for finding_raw in findings:
            finding = Finding(**finding_raw)
            issue = _find_or_create_issue(session, finding)
            occurrence = models.IssueOccurrence(
                issue_id=issue.id,
                scan_page_id=page.id,
                selector=finding.selector,
                element_key=finding.element_key,
                node_html=finding.node_html,
                raw=finding.raw,
                fingerprint=finding.fingerprint,
            )
            session.add(occurrence)

    scan.total_findings = total_findings
    session.flush()
    return scan


def register(app: typer.Typer) -> None:
    @app.command()
    def persist(
        artifact: Path = typer.Argument(..., help="scan.json to write into Postgres"),
    ) -> None:
        """Persist a ScanResult JSON artefact into Postgres."""
        if not artifact.is_file():
            console.print(f"[red]Not a file: {artifact}[/]")
            raise typer.Exit(2)

        scan_data = json.loads(artifact.read_text(encoding="utf-8"))
        base_url = scan_data.get("base_url", "")
        if not base_url:
            console.print("[red]scan.json has no base_url.[/]")
            raise typer.Exit(2)

        settings = get_settings()
        engine = sync_engine(settings)
        try:
            with Session(engine) as session:
                site = _find_or_create_site(session, base_url)
                scan = _persist_scan_result(session, site, scan_data)
                session.commit()
                console.print(
                    f"[green]Persisted scan id={scan.id}[/] "
                    f"({scan.total_pages} pages, {scan.total_findings} findings) "
                    f"into site id={site.id} ({site.base_url})"
                )
        except Exception as exc:
            console.print(f"[red]Persist failed:[/] {exc}")
            raise typer.Exit(2) from None
        finally:
            engine.dispose()


__all__ = ["register"]
