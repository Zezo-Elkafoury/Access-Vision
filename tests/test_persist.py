"""C06: persist — write a ScanResult JSON artefact into Postgres.

Tests run without a live database by mocking the SQLAlchemy Session and engine.
They verify model structure, the persist logic (site/issue dedup, page/occurrence
insertion), and CLI argument handling.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.cli.persist import (
    _find_or_create_issue,
    _find_or_create_site,
    _persist_scan_result,
)
from accessvision.core.schema import Finding, Severity, Source
from accessvision.db import models

pytestmark = pytest.mark.c06

SCAN_JSON = {
    "schema_version": 1,
    "site_name": "127.0.0.1:4321",
    "base_url": "http://127.0.0.1:4321/",
    "started_at": "2026-12-01T10:00:00+00:00",
    "finished_at": "2026-12-01T10:00:30+00:00",
    "total_pages": 2,
    "total_findings": 2,
    "errored_pages": 0,
    "ai_mode": "on",
    "pages": [
        {
            "url": "http://127.0.0.1:4321/alt/missing",
            "url_key": "http://127.0.0.1:4321/alt/missing",
            "status": 200,
            "duration_ms": 1200,
            "deterministic": [
                {
                    "source": "axe",
                    "rule_id": "image-alt",
                    "wcag": ["1.1.1"],
                    "severity": "serious",
                    "title": "Image missing alt",
                    "selector": "img.hero",
                    "element_key": "path:img.hero",
                    "node_html": '<img class="hero">',
                    "dom_snippet": "Image missing alt",
                    "raw": {},
                    "fingerprint": None,
                }
            ],
            "ai_candidates": [],
            "axe_incomplete": 0,
            "tool_versions": {"axe": "4.14.1"},
            "error": None,
            "unstable": False,
        },
        {
            "url": "http://127.0.0.1:4321/contrast/text-low",
            "url_key": "http://127.0.0.1:4321/contrast/text-low",
            "status": 200,
            "duration_ms": 900,
            "deterministic": [
                {
                    "source": "axe",
                    "rule_id": "color-contrast",
                    "wcag": ["1.4.3"],
                    "severity": "serious",
                    "title": "Low contrast",
                    "selector": "p.low-contrast",
                    "element_key": "path:p.low-contrast",
                    "node_html": "<p>text</p>",
                    "dom_snippet": "Low contrast",
                    "raw": {},
                    "fingerprint": None,
                }
            ],
            "ai_candidates": [],
            "axe_incomplete": 0,
            "tool_versions": {},
            "error": None,
            "unstable": False,
        },
    ],
}


# --------------------------------------------------------------------------
# Model structure
# --------------------------------------------------------------------------


def test_site_model_has_expected_columns() -> None:
    cols = {c.name for c in models.Site.__table__.columns}
    assert {"id", "name", "base_url", "created_at"} <= cols


def test_scan_model_has_expected_columns() -> None:
    cols = {c.name for c in models.Scan.__table__.columns}
    assert {
        "id",
        "site_id",
        "started_at",
        "finished_at",
        "total_pages",
        "total_findings",
        "errored_pages",
        "ai_mode",
        "created_at",
    } <= cols


def test_scan_page_model_has_expected_columns() -> None:
    cols = {c.name for c in models.ScanPage.__table__.columns}
    assert {
        "id",
        "scan_id",
        "url",
        "url_key",
        "status",
        "duration_ms",
        "deterministic",
        "ai_candidates",
        "axe_incomplete",
        "tool_versions",
        "error",
        "unstable",
    } <= cols


def test_issue_model_has_expected_columns() -> None:
    cols = {c.name for c in models.Issue.__table__.columns}
    assert {"id", "rule_id", "wcag", "severity", "source", "title", "dom_snippet"} <= cols


def test_issue_occurrence_model_has_expected_columns() -> None:
    cols = {c.name for c in models.IssueOccurrence.__table__.columns}
    assert {
        "id",
        "issue_id",
        "scan_page_id",
        "selector",
        "element_key",
        "node_html",
        "raw",
        "fingerprint",
    } <= cols


def test_relationships_are_configured() -> None:
    assert hasattr(models.Site, "scans")
    assert hasattr(models.Scan, "site")
    assert hasattr(models.Scan, "pages")
    assert hasattr(models.ScanPage, "scan")
    assert hasattr(models.ScanPage, "occurrences")
    assert hasattr(models.Issue, "occurrences")
    assert hasattr(models.IssueOccurrence, "issue")
    assert hasattr(models.IssueOccurrence, "page")


# --------------------------------------------------------------------------
# Persist logic (mocked session)
# --------------------------------------------------------------------------


def _fake_session() -> SimpleNamespace:
    """Return a fake session that records what was added."""
    added: list = []

    class FakeQuery:
        def __init__(self, model: type) -> None:
            self.model = model
            self.filters: list = []

        def where(self, *criteria: object) -> FakeQuery:
            self.filters.extend(criteria)
            return self

        def scalar_one_or_none(self) -> object:
            return None

    class FakeSession:
        def add(self, obj: object) -> None:
            added.append(obj)

        def flush(self) -> None:
            pass

        def commit(self) -> None:
            pass

        def execute(self, stmt: object) -> FakeQuery:
            # Return a query that yields None (nothing exists yet).
            return FakeQuery(model=None)

    return SimpleNamespace(session=FakeSession(), added=added)


def test_find_or_create_site_creates_new_site() -> None:
    fx = _fake_session()
    site = _find_or_create_site(fx.session, "http://example.com/")
    assert isinstance(site, models.Site)
    assert site.base_url == "http://example.com/"
    assert site.name == "http://example.com/"
    assert site in fx.added


def test_find_or_create_issue_creates_new_issue() -> None:
    fx = _fake_session()
    finding = Finding(
        source=Source.AXE,
        rule_id="image-alt",
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        title="Image missing alt",
        selector="img.hero",
        element_key="path:img.hero",
    )
    issue = _find_or_create_issue(fx.session, finding)
    assert isinstance(issue, models.Issue)
    assert issue.rule_id == "image-alt"
    assert issue.wcag == ["1.1.1"]
    assert issue.severity == "serious"
    assert issue.source == "axe"
    assert issue.title == "Image missing alt"
    assert issue in fx.added


def test_persist_scan_result_inserts_site_scan_pages_occurrences() -> None:
    fx = _fake_session()
    site = models.Site(name="http://127.0.0.1:4321/", base_url="http://127.0.0.1:4321/")
    scan = _persist_scan_result(fx.session, site, SCAN_JSON)

    assert isinstance(scan, models.Scan)
    assert scan.total_pages == 2
    assert scan.total_findings == 2
    assert scan.errored_pages == 0

    # Two pages added.
    pages = [o for o in fx.added if isinstance(o, models.ScanPage)]
    assert len(pages) == 2

    # Two occurrences added (one finding per page).
    occurrences = [o for o in fx.added if isinstance(o, models.IssueOccurrence)]
    assert len(occurrences) == 2

    # Check the findings made it into the pages.
    assert pages[0].url_key == "http://127.0.0.1:4321/alt/missing"
    assert len(pages[0].deterministic) == 1
    assert pages[0].deterministic[0]["rule_id"] == "image-alt"

    assert pages[1].url_key == "http://127.0.0.1:4321/contrast/text-low"
    assert pages[1].deterministic[0]["rule_id"] == "color-contrast"


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_persist_unknown_file_exits_2() -> None:
    result = CliRunner().invoke(cli_app, ["persist", "no-such-file.json"])
    assert result.exit_code == 2
    assert "Not a file" in result.output


def test_cli_persist_missing_base_url_exits_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"schema_version": 1}', encoding="utf-8")
    result = CliRunner().invoke(cli_app, ["persist", str(bad)])
    assert result.exit_code == 2
    assert "no base_url" in result.output


def test_cli_persist_help_lists_argument() -> None:
    result = CliRunner().invoke(cli_app, ["persist", "--help"])
    assert result.exit_code == 0
    assert "artifact" in result.output
    assert "scan.json" in result.output
