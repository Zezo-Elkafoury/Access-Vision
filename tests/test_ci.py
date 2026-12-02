"""C12: CI gate on new regressions.

Tests the gate logic (compare scans, detect new serious/critical regressions)
and the CLI command. No database or AI model required.
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from accessvision.ci.gate import gate_scan
from accessvision.cli.app import app as cli_app
from accessvision.core.schema import (
    Finding,
    PageResult,
    ScanResult,
    Severity,
    Source,
)

pytestmark = pytest.mark.c12


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _finding(
    *,
    rule_id: str = "image-alt",
    selector: str = "img.hero",
    wcag: list[str] | None = None,
    severity: Severity = Severity.SERIOUS,
    source: Source = Source.AXE,
    title: str = "Test finding",
) -> Finding:
    return Finding(
        source=source,
        rule_id=rule_id,
        wcag=wcag or ["1.1.1"],
        severity=severity,
        title=title,
        selector=selector,
        element_key="path:img.hero",
    )


def _page(url: str, findings: list[Finding]) -> PageResult:
    return PageResult(
        url=url,
        url_key=url,
        status=200,
        duration_ms=100,
        deterministic=findings,
    )


def _scan(pages: list[PageResult]) -> ScanResult:
    return ScanResult(
        schema_version=1,
        site_name="http://example.com/",
        base_url="http://example.com/",
        started_at="2026-12-01T10:00:00+00:00",
        pages=pages,
    )


# --------------------------------------------------------------------------
# gate_scan
# --------------------------------------------------------------------------


def test_gate_no_baseline_all_serious_are_regressions() -> None:
    """With no baseline, all current serious/critical findings are new."""
    current = _scan([_page("http://example.com/a", [_finding(severity=Severity.SERIOUS)])])
    result = gate_scan(None, current)
    assert not result.passed
    assert len(result.new_serious) == 1
    assert len(result.new_critical) == 0


def test_gate_no_baseline_moderate_not_blocking() -> None:
    """Moderate findings don't block CI even without a baseline."""
    current = _scan([_page("http://example.com/a", [_finding(severity=Severity.MODERATE)])])
    result = gate_scan(None, current)
    assert result.passed
    assert len(result.new_moderate) == 1


def test_gate_no_findings_passes() -> None:
    """Clean scan passes even without a baseline."""
    current = _scan([_page("http://example.com/a", [])])
    result = gate_scan(None, current)
    assert result.passed
    assert result.total_current == 0


def test_gate_same_findings_pass() -> None:
    """Same findings in baseline and current pass."""
    f = _finding(severity=Severity.SERIOUS)
    baseline = _scan([_page("http://example.com/a", [f])])
    current = _scan([_page("http://example.com/a", [f])])
    result = gate_scan(baseline, current)
    assert result.passed
    assert result.new_serious == []
    assert result.new_critical == []


def test_gate_new_critical_blocks() -> None:
    """A new critical finding blocks CI."""
    baseline = _scan([_page("http://example.com/a", [])])
    current = _scan([_page("http://example.com/a", [_finding(severity=Severity.CRITICAL)])])
    result = gate_scan(baseline, current)
    assert not result.passed
    assert len(result.new_critical) == 1


def test_gate_new_serious_blocks() -> None:
    """A new serious finding blocks CI."""
    baseline = _scan([_page("http://example.com/a", [])])
    current = _scan([_page("http://example.com/a", [_finding(severity=Severity.SERIOUS)])])
    result = gate_scan(baseline, current)
    assert not result.passed
    assert len(result.new_serious) == 1


def test_gate_different_rule_is_regression() -> None:
    """Same selector, different rule_id IS a new finding (regression)."""
    baseline_f = _finding(rule_id="image-alt", selector="img.hero")
    current_f = _finding(rule_id="color-contrast", selector="img.hero")
    baseline = _scan([_page("http://example.com/a", [baseline_f])])
    current = _scan([_page("http://example.com/a", [current_f])])
    result = gate_scan(baseline, current)
    assert not result.passed
    assert len(result.new_serious) == 1
    assert result.new_serious[0].rule_id == "color-contrast"


def test_gate_different_selector_is_regression() -> None:
    """Same rule_id, different selector IS a new finding (regression)."""
    baseline_f = _finding(selector="img.hero")
    current_f = _finding(selector="img.logo")
    baseline = _scan([_page("http://example.com/a", [baseline_f])])
    current = _scan([_page("http://example.com/a", [current_f])])
    result = gate_scan(baseline, current)
    assert not result.passed  # new serious finding on a different selector


def test_gate_ai_findings_never_gate() -> None:
    """AI findings are never considered for gating."""
    ai_finding = _finding(
        rule_id="alt_quality",
        source=Source.AI,
        severity=Severity.CRITICAL,
        title="AI critical finding",
    )
    baseline = _scan([_page("http://example.com/a", [])])
    current = _scan([_page("http://example.com/a", [ai_finding])])
    # AI findings go in ai_findings, not deterministic, so they're ignored
    current.pages[0].ai_findings = [ai_finding]
    current.pages[0].deterministic = []
    result = gate_scan(baseline, current)
    assert result.passed


def test_gate_mixed_severities() -> None:
    """Mixed new findings: critical+serious block, moderate/minor reported."""
    baseline = _scan([_page("http://example.com/a", [])])
    current = _scan(
        [
            _page(
                "http://example.com/a",
                [
                    _finding(severity=Severity.CRITICAL, rule_id="critical-1"),
                    _finding(severity=Severity.SERIOUS, rule_id="serious-1"),
                    _finding(severity=Severity.MODERATE, rule_id="moderate-1"),
                    _finding(severity=Severity.MINOR, rule_id="minor-1"),
                ],
            )
        ]
    )
    result = gate_scan(baseline, current)
    assert not result.passed
    assert len(result.new_critical) == 1
    assert len(result.new_serious) == 1
    assert len(result.new_moderate) == 1
    assert len(result.new_minor) == 1


def test_gate_result_blocking_findings() -> None:
    """blocking_findings returns critical + serious."""
    baseline = _scan([_page("http://example.com/a", [])])
    current = _scan(
        [
            _page(
                "http://example.com/a",
                [
                    _finding(severity=Severity.CRITICAL, rule_id="c1"),
                    _finding(severity=Severity.SERIOUS, rule_id="s1"),
                ],
            )
        ]
    )
    result = gate_scan(baseline, current)
    assert len(result.blocking_findings) == 2
    rule_ids = {f.rule_id for f in result.blocking_findings}
    assert rule_ids == {"c1", "s1"}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_ci_help() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["ci", "--help"])
    assert result.exit_code == 0
    assert "--url" in result.output
    assert "--baseline" in result.output
    assert "--ai-mode" in result.output
    assert "--max-pages" in result.output
    assert "--update-baseline" in result.output


def test_cli_ci_missing_url_exits_2() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["ci"])
    assert result.exit_code == 2


def test_cli_ci_unknown_check_exits_2() -> None:
    runner = CliRunner()
    result = runner.invoke(cli_app, ["ci", "--url", "http://example.com/", "--checks", "axe,bogus"])
    assert result.exit_code == 2
    assert "Unknown check(s)" in result.output
