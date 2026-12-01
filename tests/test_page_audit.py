"""C02: a real browser, real axe, one page — and a golden file that notices drift.

The golden file is the point. axe-core is a dependency whose output can change
on upgrade, and an auditor whose findings silently change is worse than one
that fails. Every route's axe output is pinned here; ``ACCESSVISION_UPDATE_GOLDEN=1``
rewrites it deliberately.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import socket
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from accessvision.checks import axe, vendor
from accessvision.cli import doctor
from accessvision.cli.app import app as cli_app
from accessvision.cli.page import to_url
from accessvision.core.schema import PageResult, Severity
from accessvision.crawler.browser import Browser, BrowserOptions
from accessvision.fixtures.ground_truth import load_ground_truth
from accessvision.scan.page import AuditOptions, audit_page

pytestmark = pytest.mark.c02

GOLDEN = Path(__file__).parent / "golden" / "C02-axe-fixture.json"
SETTLE_MS = 150


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _normalise(result: PageResult) -> dict[str, Any]:
    """Axe findings only. Custom checks (C03) also contribute to deterministic,
    but this golden file pins axe output, so non-axe findings are excluded."""
    findings = sorted(
        (
            {
                "rule_id": finding.rule_id,
                "wcag": finding.wcag,
                "severity": finding.severity.value,
                "selector": finding.selector,
                "element_key": finding.element_key,
            }
            for finding in result.deterministic
            if finding.source.value == "axe"
        ),
        key=lambda item: (item["rule_id"], item["selector"]),
    )
    return {
        "status": result.status,
        "incomplete": result.axe_incomplete,
        "violations": findings,
    }


def _axe_only(result: PageResult) -> list[Any]:
    """Findings produced by axe, excluding C03 custom checks."""
    return [f for f in result.deterministic if f.source.value == "axe"]


async def _sweep(base_url: str) -> dict[str, PageResult]:
    gt = load_ground_truth()
    async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
        results: dict[str, PageResult] = {}
        for case in gt.routes:
            results[case.route] = await audit_page(
                base_url + case.route,
                AuditOptions(settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
        return results


@pytest.fixture(scope="module")
def sweep(server_url: str) -> dict[str, PageResult]:
    """Every fixture route audited once, in one browser, for the whole module."""
    return asyncio.run(_sweep(server_url))


def _diff(expected: dict[str, Any], actual: dict[str, Any]) -> str:
    lines: list[str] = []
    for route in sorted(set(expected) | set(actual)):
        if route not in expected:
            lines.append(f"+ {route}: not in golden file")
            continue
        if route not in actual:
            lines.append(f"- {route}: missing from this run")
            continue
        if expected[route] == actual[route]:
            continue
        lines.append(f"~ {route}")
        lines.extend(
            difflib.unified_diff(
                json.dumps(expected[route], indent=2, sort_keys=True).splitlines(),
                json.dumps(actual[route], indent=2, sort_keys=True).splitlines(),
                "golden",
                "actual",
                lineterm="",
                n=2,
            )
        )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Vendored axe
# --------------------------------------------------------------------------


def test_vendored_axe_matches_its_checksum() -> None:
    assert vendor.verify_all() == []


def test_doctor_reports_axe_as_healthy() -> None:
    result = doctor._check_axe()
    assert result.status == "ok"
    assert "4.14.1" in result.detail


def test_vendored_axe_loads_and_reports_a_version() -> None:
    source = vendor.load("axe.min.js")
    assert "axe.run" in source
    assert vendor.asset("axe.min.js").version == "4.14.1"


def test_checksum_mismatch_is_fatal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A tampered file must raise, not warn. Nothing runs unverified JS."""
    (tmp_path / "axe.min.js").write_text("// not axe", encoding="utf-8")
    (tmp_path / "CHECKSUMS.txt").write_text(
        f"axe.min.js {'0' * 64} 4.14.1 https://example.invalid/axe.min.js\n", encoding="utf-8"
    )
    monkeypatch.setattr(vendor, "VENDOR_DIR", tmp_path)
    monkeypatch.setattr(vendor, "CHECKSUMS_FILE", tmp_path / "CHECKSUMS.txt")

    with pytest.raises(vendor.VendorIntegrityError, match="checksum mismatch"):
        vendor.load("axe.min.js")
    assert vendor.verify_all() != []


def test_missing_asset_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "CHECKSUMS.txt").write_text(
        f"axe.min.js {'0' * 64} 4.14.1 https://example.invalid/axe.min.js\n", encoding="utf-8"
    )
    monkeypatch.setattr(vendor, "VENDOR_DIR", tmp_path)
    monkeypatch.setattr(vendor, "CHECKSUMS_FILE", tmp_path / "CHECKSUMS.txt")

    assert vendor.verify_all() == ["axe.min.js: missing"]
    with pytest.raises(vendor.VendorIntegrityError, match="missing"):
        vendor.load("axe.min.js")


# --------------------------------------------------------------------------
# Pure mapping code
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (["wcag2a", "wcag111"], ["1.1.1"]),
        (["wcag2aa", "wcag143"], ["1.4.3"]),
        (["wcag21aa", "wcag1410"], ["1.4.10"]),
        (["wcag22aa", "wcag258"], ["2.5.8"]),
        (["wcag2a", "wcag111", "best-practice"], ["1.1.1"]),
        (["best-practice", "cat.color"], []),
        (["wcag143", "wcag111"], ["1.1.1", "1.4.3"]),
    ],
)
def test_wcag_from_axe_tags(tags: list[str], expected: list[str]) -> None:
    assert axe.wcag_from_tags(tags) == expected


@pytest.mark.parametrize(
    ("impact", "expected"),
    [
        ("critical", Severity.CRITICAL),
        ("serious", Severity.SERIOUS),
        ("moderate", Severity.MODERATE),
        ("minor", Severity.MINOR),
        (None, Severity.MODERATE),
        ("nonsense", Severity.MODERATE),
    ],
)
def test_impact_maps_to_severity(impact: str | None, expected: Severity) -> None:
    assert axe.severity_from_impact(impact) is expected


def test_axe_tags_cover_wcag_22_aa() -> None:
    assert {"wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"} <= set(axe.AXE_TAGS)


# --------------------------------------------------------------------------
# One page, in detail
# --------------------------------------------------------------------------


def test_missing_alt_produces_exactly_one_finding(server_url: str) -> None:
    result = asyncio.run(
        audit_page(server_url + "/alt/missing", AuditOptions(settle_quiet_ms=SETTLE_MS))
    )

    assert result.error is None
    assert result.status == 200
    assert len(result.deterministic) == 1

    finding = result.deterministic[0]
    assert finding.rule_id == "image-alt"
    assert finding.wcag == ["1.1.1"]
    assert finding.severity is Severity.CRITICAL
    assert finding.selector.endswith("img.hero")
    assert finding.element_key.startswith("path:")
    assert finding.node_html and "<img" in finding.node_html
    assert finding.help_url and finding.help_url.startswith("https://dequeuniversity.com")
    assert result.tool_versions["axe"] == "4.14.1"


def test_page_result_survives_a_json_round_trip(server_url: str) -> None:
    result = asyncio.run(
        audit_page(server_url + "/names/empty-link", AuditOptions(settle_quiet_ms=SETTLE_MS))
    )
    restored = PageResult.model_validate_json(result.model_dump_json())
    assert restored == result


def test_repeat_audit_is_identical(server_url: str) -> None:
    """The same page twice must produce the same findings, keys and selectors."""

    async def twice() -> tuple[dict[str, Any], dict[str, Any]]:
        async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
            first = await audit_page(
                server_url + "/contrast/text-low",
                AuditOptions(settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
            second = await audit_page(
                server_url + "/contrast/text-low",
                AuditOptions(settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
            return _normalise(first), _normalise(second)

    first, second = asyncio.run(twice())
    assert first == second


def test_strict_csp_does_not_silence_axe(tmp_path: Path) -> None:
    """A CSP that blocks inline scripts must not turn findings into silence."""
    page = tmp_path / "csp.html"
    page.write_text(
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'
        '<title>csp</title></head><body><img src="x.png"></body></html>',
        encoding="utf-8",
    )

    result = asyncio.run(audit_page(page.as_uri(), AuditOptions(settle_quiet_ms=SETTLE_MS)))

    assert result.error is None
    assert [finding.rule_id for finding in result.deterministic] == ["image-alt"]


def test_screenshot_option_writes_a_png(server_url: str, tmp_path: Path) -> None:
    shot = tmp_path / "shots" / "index.png"
    result = asyncio.run(
        audit_page(
            server_url + "/",
            AuditOptions(settle_quiet_ms=SETTLE_MS, screenshot=shot),
        )
    )

    assert shot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert result.screenshots.full_page == str(shot)
    assert result.screenshots.viewport is None


def test_unreachable_url_is_data_not_a_crash() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    result = asyncio.run(audit_page(f"http://127.0.0.1:{port}/", AuditOptions(timeout_ms=3000)))

    assert result.error is not None
    assert result.deterministic == []
    assert result.status == 0


# --------------------------------------------------------------------------
# Whole corpus
# --------------------------------------------------------------------------


def test_axe_output_matches_golden(sweep: dict[str, PageResult]) -> None:
    actual = {route: _normalise(result) for route, result in sweep.items()}
    axe_version = next(
        (result.tool_versions.get("axe") for result in sweep.values() if result.tool_versions),
        "",
    )

    if os.environ.get("ACCESSVISION_UPDATE_GOLDEN"):
        GOLDEN.parent.mkdir(parents=True, exist_ok=True)
        payload = {"axe_version": axe_version, "routes": actual}
        GOLDEN.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip(f"golden file rewritten: {GOLDEN}")

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert golden["axe_version"] == axe_version, "axe version changed; review and re-pin"
    difference = _diff(golden["routes"], actual)
    assert not difference, (
        "axe output differs from tests/golden/C02-axe-fixture.json.\n"
        "If the change is intended, re-run with ACCESSVISION_UPDATE_GOLDEN=1.\n" + difference
    )


def test_declared_axe_faults_are_found_exactly_once(sweep: dict[str, PageResult]) -> None:
    gt = load_ground_truth()
    for case in gt.routes:
        result = sweep[case.route]
        axe_faults = [fault for fault in case.faults if fault.detector == "axe"]

        if not axe_faults:
            assert _axe_only(result) == [], (
                f"{case.route}: {len(_axe_only(result))} unexpected axe finding(s) on a route "
                "with no axe-detector fault"
            )
            continue

        axe_findings = _axe_only(result)
        assert len(axe_findings) == len(axe_faults), (
            f"{case.route}: expected {len(axe_faults)} axe finding(s), "
            f"got {len(axe_findings)}: {[f.rule_id for f in axe_findings]}"
        )
        expected_wcag = {criterion for fault in axe_faults for criterion in fault.wcag}
        found_wcag = {criterion for finding in axe_findings for criterion in finding.wcag}
        assert expected_wcag & found_wcag, (
            f"{case.route}: axe findings {sorted(found_wcag)} miss the declared criteria "
            f"{sorted(expected_wcag)}"
        )


def test_every_route_loaded_and_settled(sweep: dict[str, PageResult]) -> None:
    for route, result in sweep.items():
        assert result.error is None, f"{route}: {result.error}"
        assert result.status == 200, f"{route}: status {result.status}"
        assert not result.unstable, f"{route}: page never settled"


def test_controls_that_need_a_browser_are_out_of_scope_but_clean(
    sweep: dict[str, PageResult],
) -> None:
    """axe passes the AI/custom/manual pages, which is why those detectors exist."""
    gt = load_ground_truth()
    for case in gt.routes:
        if any(fault.detector == "axe" for fault in case.faults):
            continue
        assert _axe_only(sweep[case.route]) == [], (
            f"{case.route} is labelled non-axe but axe reported findings; "
            "either the fixture leaks a second fault or the label is wrong"
        )


# --------------------------------------------------------------------------
# CLI argument handling (no browser)
# --------------------------------------------------------------------------


def test_to_url_accepts_urls_and_files(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<html lang=en><title>t</title>", encoding="utf-8")

    assert to_url("https://example.com/a") == "https://example.com/a"
    assert to_url(str(page)).startswith("file:///")
    with pytest.raises(typer.BadParameter, match="not a URL"):
        to_url("no-such-page.html")


def test_cli_page_help_lists_the_options() -> None:
    result = CliRunner().invoke(cli_app, ["page", "--help"])
    assert result.exit_code == 0
    for option in ("--out", "--checks", "--json", "--no-write", "--screenshot", "--timeout"):
        assert option in result.output, f"missing {option}"


def test_cli_writes_a_page_artifact(server_url: str, tmp_path: Path) -> None:
    out = tmp_path / "out" / "page.json"
    result = CliRunner().invoke(
        cli_app, ["page", server_url + "/alt/missing", "--out", str(out), "--json"]
    )

    assert result.exit_code == 0, result.output
    assert out.is_file()

    written = PageResult.model_validate_json(out.read_text(encoding="utf-8"))
    assert written.url_key == server_url + "/alt/missing"
    assert [finding.rule_id for finding in written.deterministic] == ["image-alt"]
