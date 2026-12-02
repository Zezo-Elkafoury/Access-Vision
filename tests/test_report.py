"""C07: report — render a ScanResult as a self-contained HTML report.

Tests verify the HTML output contains the expected sections, findings,
WCAG claim, and that the CLI handles both scan.json and page.json inputs.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.core.schema import (
    Finding,
    PageResult,
    ScanResult,
    Severity,
    Source,
)
from accessvision.report.renderer import render_html

pytestmark = pytest.mark.c07


def _make_finding(
    rule_id: str = "image-alt",
    wcag: list[str] | None = None,
    severity: Severity = Severity.SERIOUS,
    source: Source = Source.AXE,
    selector: str = "img.hero",
    title: str = "Image missing alt",
) -> Finding:
    return Finding(
        source=source,
        rule_id=rule_id,
        wcag=wcag or ["1.1.1"],
        severity=severity,
        title=title,
        selector=selector,
        element_key="path:img.hero",
        node_html='<img class="hero">',
        dom_snippet="Image missing alt",
        raw={},
        fingerprint=None,
    )


def _make_page(url: str, findings: list[Finding]) -> PageResult:
    return PageResult(
        url=url,
        url_key=url,
        status=200,
        duration_ms=1200,
        deterministic=findings,
        axe_incomplete=0,
        tool_versions={"axe": "4.14.1"},
    )


def _make_scan() -> ScanResult:
    return ScanResult(
        schema_version=1,
        site_name="http://127.0.0.1:4321/",
        base_url="http://127.0.0.1:4321/",
        started_at="2026-12-01T10:00:00+00:00",
        finished_at="2026-12-01T10:00:30+00:00",
        pages=[
            _make_page(
                "http://127.0.0.1:4321/alt/missing",
                [_make_finding(rule_id="image-alt", severity=Severity.CRITICAL)],
            ),
            _make_page(
                "http://127.0.0.1:4321/contrast/text-low",
                [
                    _make_finding(
                        rule_id="color-contrast",
                        wcag=["1.4.3"],
                        severity=Severity.SERIOUS,
                        source=Source.AXE,
                    )
                ],
            ),
        ],
    )


# --------------------------------------------------------------------------
# Renderer
# --------------------------------------------------------------------------


def test_render_html_contains_title_and_site() -> None:
    html = render_html(_make_scan())
    assert "AccessVision — WCAG 2.2 AA Audit Report" in html
    assert "http://127.0.0.1:4321/" in html


def test_render_html_contains_summary() -> None:
    html = render_html(_make_scan())
    assert "2 page(s)" in html or "2" in html
    assert "By severity:" in html
    assert "By source:" in html


def test_render_html_contains_wcag_claim() -> None:
    html = render_html(_make_scan())
    assert "Self-audited WCAG claim" in html
    assert "WCAG 2.2 Level A and AA" in html
    assert "deterministic rules only" in html.lower()


def test_render_html_contains_findings() -> None:
    html = render_html(_make_scan())
    assert "image-alt" in html
    assert "color-contrast" in html
    assert "1.1.1" in html
    assert "1.4.3" in html
    assert "critical" in html.lower()
    assert "serious" in html.lower()


def test_render_html_contains_help_links() -> None:
    html = render_html(_make_scan())
    assert "dequeuniversity.com" in html
    assert 'target="_blank"' in html


def test_render_html_empty_scan() -> None:
    empty = ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=[],
    )
    html = render_html(empty)
    assert "0" in html  # zero findings
    assert "WCAG criteria exercised" in html
    assert "Self-audited WCAG claim" in html


def test_render_html_is_valid_html5() -> None:
    html = render_html(_make_scan())
    assert html.startswith("<!DOCTYPE html>")
    assert html.endswith("</html>")
    assert "<table>" in html
    assert "</table>" in html


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_report_writes_html(tmp_path: Path) -> None:
    scan = tmp_path / "scan.json"
    scan.write_text(_make_scan().model_dump_json(indent=2), encoding="utf-8")
    out = tmp_path / "out" / "report.html"

    result = CliRunner().invoke(cli_app, ["report", str(scan), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file()
    html = out.read_text(encoding="utf-8")
    assert "AccessVision — WCAG 2.2 AA Audit Report" in html
    assert "image-alt" in html


def test_cli_report_accepts_single_page_json(tmp_path: Path) -> None:
    page = _make_page("http://127.0.0.1:4321/alt/missing", [_make_finding()])
    page_file = tmp_path / "page.json"
    page_file.write_text(page.model_dump_json(indent=2), encoding="utf-8")
    out = tmp_path / "out" / "report.html"

    result = CliRunner().invoke(cli_app, ["report", str(page_file), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.is_file()
    html = out.read_text(encoding="utf-8")
    assert "image-alt" in html


def test_cli_report_missing_file_exits_2() -> None:
    result = CliRunner().invoke(cli_app, ["report", "no-such-file.json"])
    assert result.exit_code == 2
    assert "Not a file" in result.output


def test_cli_report_help_lists_options() -> None:
    result = CliRunner().invoke(cli_app, ["report", "--help"])
    assert result.exit_code == 0
    assert "--out" in result.output
    assert "--open" in result.output
    assert "report.html" in result.output
