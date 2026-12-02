"""C11: Streamlit dashboard.

Tests for the web CLI command and dashboard module.
No Streamlit runtime is needed - we test CLI argument handling
and that the dashboard module can be imported.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.core.schema import Finding, PageResult, ScanResult, Severity, Source
from accessvision.web.app_core import (
    SEVERITY_COLOUR,
    SOURCE_COLOUR,
    counts_by_severity,
    counts_by_source,
    load_scan,
    severity_badge,
    source_badge,
    wcag_criteria,
)

pytestmark = pytest.mark.c11


# --------------------------------------------------------------------------
# CLI: web
# --------------------------------------------------------------------------


def test_cli_web_help() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["web", "--help"])
    assert result.exit_code == 0
    assert "--port" in result.output
    assert "8501" in result.output


def test_cli_web_command_exists() -> None:
    """Verify the web subcommand is registered."""
    runner = CliRunner()
    result = runner.invoke(cli_app, ["web", "--help"])
    assert result.exit_code == 0
    assert "Run the Streamlit dashboard" in result.output


# --------------------------------------------------------------------------
# Dashboard module helpers
# --------------------------------------------------------------------------


def test_dashboard_module_importable() -> None:
    """The dashboard module should be importable without a Streamlit runtime."""
    from accessvision.web import app as web_app

    assert web_app is not None


def test_severity_colours_exist() -> None:
    assert "critical" in SEVERITY_COLOUR
    assert "serious" in SEVERITY_COLOUR
    assert "moderate" in SEVERITY_COLOUR
    assert "minor" in SEVERITY_COLOUR


def test_source_colours_exist() -> None:
    assert "axe" in SOURCE_COLOUR
    assert "custom" in SOURCE_COLOUR
    assert "ai" in SOURCE_COLOUR


def test_severity_badge_html() -> None:
    html = severity_badge("critical")
    assert "critical" in html
    assert "dc2626" in html  # red colour

    html = severity_badge("serious")
    assert "serious" in html
    assert "eab308" in html  # yellow colour


def test_source_badge_html() -> None:
    html = source_badge("axe")
    assert "axe" in html
    assert "7c3aed" in html  # purple colour

    html = source_badge("ai")
    assert "ai" in html
    assert "059669" in html  # green colour


# --------------------------------------------------------------------------
# Scan loading
# --------------------------------------------------------------------------


def test_load_scan_valid(tmp_path: Path) -> None:
    scan_data = {
        "schema_version": 1,
        "site_name": "http://example.com/",
        "base_url": "http://example.com/",
        "started_at": "2026-12-01T10:00:00+00:00",
        "finished_at": "2026-12-01T10:00:30+00:00",
        "pages": [],
        "errored_pages": 0,
        "deferred_candidates": 0,
    }
    scan_file = tmp_path / "scan.json"
    scan_file.write_text(json.dumps(scan_data), encoding="utf-8")

    result = load_scan(scan_file)
    assert result is not None
    assert result.base_url == "http://example.com/"
    assert len(result.pages) == 0
    assert result.total_findings() == 0


def test_load_scan_invalid(tmp_path: Path) -> None:
    scan_file = tmp_path / "bad.json"
    scan_file.write_text("not valid json{{{", encoding="utf-8")

    result = load_scan(scan_file)
    assert result is None


def test_load_scan_missing(tmp_path: Path) -> None:
    result = load_scan(tmp_path / "no-such-file.json")
    assert result is None


# --------------------------------------------------------------------------
# Helper aggregation functions
# --------------------------------------------------------------------------


def test_counts_by_severity() -> None:

    finding = Finding(
        source=Source.AXE,
        rule_id="image-alt",
        wcag=["1.1.1"],
        severity=Severity.CRITICAL,
        title="Missing alt",
        selector="img.hero",
    )
    page = PageResult(
        url="http://example.com/page",
        url_key="http://example.com/page",
        status=200,
        duration_ms=100,
        deterministic=[finding],
    )
    scan = ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=[page],
    )

    counts = counts_by_severity(scan)
    assert counts.get("critical") == 1

    counts = counts_by_source(scan)
    assert counts.get("axe") == 1


def test_wcag_criteria() -> None:

    finding = Finding(
        source=Source.AXE,
        rule_id="image-alt",
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        title="Missing alt",
        selector="img.hero",
    )
    page = PageResult(
        url="http://example.com/page",
        url_key="http://example.com/page",
        status=200,
        duration_ms=100,
        deterministic=[finding],
    )
    scan = ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=[page],
    )

    criteria = wcag_criteria(scan)
    assert "1.1.1" in criteria
