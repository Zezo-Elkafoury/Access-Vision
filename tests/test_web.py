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
from accessvision.core.schema import (
    AiCandidate,
    AiFinding,
    CheckId,
    Finding,
    PageResult,
    ScanResult,
    Severity,
    Source,
)
from accessvision.web.app_core import (
    SEVERITY_COLOUR,
    SOURCE_COLOUR,
    counts_by_severity,
    counts_by_source,
    crop_map,
    findings_rows,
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


# --------------------------------------------------------------------------
# Findings table + crop previews
# --------------------------------------------------------------------------


def _scan_with_ai_finding(crop_path: str | None) -> ScanResult:
    finding = Finding(
        source=Source.AXE,
        rule_id="image-alt",
        wcag=["1.1.1"],
        severity=Severity.CRITICAL,
        title="Missing alt",
        selector="img.hero",
        element_key="img|hero|img",
    )
    candidate = AiCandidate(
        check=CheckId.ALT_QUALITY,
        selector='img[src="/img/chart.svg"]',
        element_key="img:/img/chart.svg",
        reason="needs judgement",
        crop_path=crop_path,
        image_hash="abc123",
    )
    ai_finding = AiFinding(
        check="alt_quality",
        selector='img[src="/img/chart.svg"]',
        element_key="img:/img/chart.svg",
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        title="AI judgement: 'Chart' is generic",
        confidence=0.95,
        reasoning="Too generic",
        model="gemini-3.5-flash",
    )
    page = PageResult(
        url="http://example.com/page",
        url_key="http://example.com/page",
        status=200,
        deterministic=[finding],
        ai_candidates=[candidate],
        ai_findings=[ai_finding],
    )
    return ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=[page],
    )


def test_findings_rows_include_both_sources() -> None:
    rows = findings_rows(_scan_with_ai_finding("out/crops/chart.png"))

    assert len(rows) == 2
    assert {row["Source"] for row in rows} == {"axe", "ai"}
    ai_row = next(row for row in rows if row["Source"] == "ai")
    assert ai_row["Rule"] == "alt_quality"
    assert ai_row["WCAG"] == "1.1.1"


def test_crop_map_keys_by_page_and_element() -> None:
    crops = crop_map(_scan_with_ai_finding("out/crops/chart.png"))

    assert crops[("http://example.com/page", "img:/img/chart.svg")] == "out/crops/chart.png"


def test_crop_map_skips_candidates_without_a_crop() -> None:
    assert crop_map(_scan_with_ai_finding(None)) == {}


def test_dashboard_renders_scan_with_ai_findings(tmp_path: Path, monkeypatch) -> None:
    import base64

    from streamlit.testing.v1 import AppTest

    from accessvision.review import store as store_mod

    crop = tmp_path / "crop.png"
    # A real 1x1 PNG so Streamlit's image loader accepts it.
    crop.write_bytes(
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
    )
    scan = _scan_with_ai_finding(str(crop))
    scan_file = tmp_path / "scan.json"
    scan_file.write_text(scan.model_dump_json(indent=2), encoding="utf-8")

    monkeypatch.setattr(store_mod, "STORE_FILE", tmp_path / "threads.json")

    app_path = Path(__file__).resolve().parents[1] / "src" / "accessvision" / "web" / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=60)
    at.session_state["scan_path"] = str(scan_file)
    at.run()

    assert not at.exception
    assert "AccessVision" in at.title[0].value
    assert any(metric.label == "Total findings" for metric in at.metric)
    assert len(at.dataframe) == 1
    assert len(at.image) >= 1
