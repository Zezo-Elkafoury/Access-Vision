"""C03: custom checks — names, headings, target-size — against the fixture site.

Each fault family lives on its own route and each has a clean control route. The
assertions below pin the exact rule_id, wcag criterion and severity so that a
silent change in any check fails loudly instead of drifting.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from typer.testing import CliRunner

from accessvision.checks import headings, names, target_size, vendor
from accessvision.cli.app import app as cli_app
from accessvision.core.schema import PageResult, Severity
from accessvision.crawler.browser import Browser, BrowserOptions
from accessvision.scan.page import AuditOptions, audit_page

pytestmark = pytest.mark.c03

SETTLE_MS = 150

FAULT_ROUTES = {
    "/names/click-here": {
        "rule_id": names.GENERIC_RULE,
        "wcag": ["2.4.4"],
        "severity": Severity.MODERATE,
        "count": 1,
    },
    "/names/duplicate": {
        "rule_id": names.DUPLICATE_RULE,
        "wcag": ["2.4.4"],
        "severity": Severity.MODERATE,
        "count": 2,
    },
    "/headings/skipped-level": {
        "rule_id": headings.SKIP_RULE,
        "wcag": ["1.3.1"],
        "severity": Severity.SERIOUS,
        "count": 1,
    },
    "/headings/empty-heading": {
        "rule_id": headings.EMPTY_RULE,
        "wcag": ["2.4.6"],
        "severity": Severity.MODERATE,
        "count": 1,
    },
    "/target/too-small": {
        "rule_id": target_size.RULE_ID,
        "wcag": ["2.5.8"],
        "severity": Severity.MODERATE,
        "count": 2,
    },
}

CONTROL_ROUTES = [
    "/names/control",
    "/target/control",
    "/headings/control",
]


def _finding_ids(result) -> list[str]:
    return sorted(f"{f.rule_id}:{f.selector}" for f in result.deterministic)


async def _audit(
    base_url: str,
    route: str,
    *,
    checks=("axe", "names", "headings", "target-size"),
    browser=None,
) -> object:
    owns_browser = browser is None
    active = browser or Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS))
    if owns_browser:
        await active.start()
    try:
        return await audit_page(
            base_url + route,
            AuditOptions(checks=checks, settle_quiet_ms=SETTLE_MS),
            browser=active,
        )
    finally:
        if owns_browser:
            await active.stop()


async def _sweep(base_url: str) -> dict[str, object]:
    async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
        results: dict[str, object] = {}
        for route in [*FAULT_ROUTES, *CONTROL_ROUTES, "/names/empty-link"]:
            results[route] = await audit_page(
                base_url + route,
                AuditOptions(settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
        return results


@pytest.fixture(scope="module")
def sweep(server_url: str) -> dict[str, object]:
    return asyncio.run(_sweep(server_url))


# --------------------------------------------------------------------------
# Vendored dom-accessibility-api
# --------------------------------------------------------------------------


def test_vendored_dapi_matches_its_checksum() -> None:
    assert vendor.verify_all() == []


def test_vendored_dapi_loads_and_exposes_api() -> None:
    source = vendor.load("dom-accessibility-api.iife.js")
    assert "DomAccessibilityAPI" in source
    assert "computeAccessibleName" in source
    assert vendor.asset("dom-accessibility-api.iife.js").version == "0.7.1"


# --------------------------------------------------------------------------
# Pure mapping code
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("click here", True),
        ("Click here", True),
        ("read more", True),
        ("CLICK HERE", True),
        ("See the refund policy", False),
        ("", False),
    ],
)
def test_is_generic_name(name: str, expected: bool) -> None:
    assert names.is_generic_name(name) is expected


@pytest.mark.parametrize(
    ("levels", "expected_skips"),
    [
        ([1, 2, 3], 0),
        ([1, 3], 1),
        ([2, 4], 1),
        ([2], 0),
        ([], 0),
    ],
)
def test_skipped_levels(levels: list[int], expected_skips: int) -> None:

    headings_list = [
        type(
            "H",
            (),
            {
                "level": level,
                "text": f"h{level}",
                "selector": f"h{level}",
                "element_key": f"h{level}",
                "node_html": f"<h{level}>h{level}</h{level}>",
            },
        )()
        for level in levels
    ]
    assert len(headings.skipped_levels(headings_list)) == expected_skips


def test_empty_headings() -> None:

    h = type(
        "H",
        (),
        {"level": 2, "text": "", "selector": "h2", "element_key": "h2", "node_html": "<h2></h2>"},
    )()
    assert len(headings.empty_headings([h])) == 1


@pytest.mark.parametrize(
    ("width", "height", "gap", "inline", "expected"),
    [
        (12, 12, 5, False, True),
        (24, 24, 5, False, False),
        (12, 12, 30, False, False),
        (12, 12, 5, True, False),
    ],
)
def test_target_violations(width, height, gap, inline, expected) -> None:
    target = target_size.Target(
        selector="a.tiny",
        element_key="a:view-pricing",
        tag="a",
        width=float(width),
        height=float(height),
        centre_x=0.0,
        centre_y=0.0,
        inline_in_text=inline,
        text="View pricing",
        node_html="<a>View pricing</a>",
    )
    other = target_size.Target(
        selector="a.tiny2",
        element_key="a:edit-item",
        tag="a",
        width=12.0,
        height=12.0,
        centre_x=float(gap),
        centre_y=0.0,
        inline_in_text=False,
        text="Edit item",
        node_html="<a>Edit item</a>",
    )
    assert (
        target.undersized
        and not target.inline_in_text
        and target.distance_to(other) < target_size.MIN_TARGET_PX
    ) == expected


# --------------------------------------------------------------------------
# One route, in detail
# --------------------------------------------------------------------------


def test_fault_routes_produce_expected_custom_findings(sweep: dict[str, object]) -> None:
    for route, expectation in FAULT_ROUTES.items():
        result = sweep[route]
        assert result.error is None, f"{route}: {result.error}"
        findings = [f for f in result.deterministic if f.rule_id == expectation["rule_id"]]
        assert len(findings) == expectation["count"], (
            f"{route}: expected {expectation['count']} {expectation['rule_id']} finding(s), "
            f"got {len(findings)}: {_finding_ids(result)}"
        )
        for finding in findings:
            assert finding.wcag == expectation["wcag"], f"{route}: wcag {finding.wcag}"
            assert finding.severity == expectation["severity"], (
                f"{route}: severity {finding.severity}"
            )
            assert finding.source.value == "custom", f"{route}: source {finding.source}"


def test_controls_stay_clean(sweep: dict[str, object]) -> None:
    for route in CONTROL_ROUTES:
        result = sweep[route]
        assert result.error is None, f"{route}: {result.error}"
        custom = [f for f in result.deterministic if f.source.value == "custom"]
        assert custom == [], f"{route}: unexpected custom finding(s): {_finding_ids(result)}"


def test_names_duplicate_is_per_link(sweep: dict[str, object]) -> None:
    """Each of the two "Read more" links gets its own finding."""
    result = sweep["/names/duplicate"]
    findings = [f for f in result.deterministic if f.rule_id == names.DUPLICATE_RULE]
    assert len(findings) == 2, f"expected 2 duplicate findings, got {len(findings)}"
    selectors = {f.selector for f in findings}
    assert len(selectors) == 2, f"expected 2 distinct selectors, got {selectors}"


def test_names_click_here_is_generic(sweep: dict[str, object]) -> None:
    result = sweep["/names/click-here"]
    findings = [f for f in result.deterministic if f.rule_id == names.GENERIC_RULE]
    assert findings, f"expected a generic-name finding on {result.url}"
    assert findings[0].dom_snippet == 'Link text: "click here"'


def test_headings_skip_reports_jumped_level(sweep: dict[str, object]) -> None:
    result = sweep["/headings/skipped-level"]
    findings = [f for f in result.deterministic if f.rule_id == headings.SKIP_RULE]
    assert findings, f"expected a skip finding on {result.url}"
    assert "h3" in findings[0].dom_snippet


def test_headings_empty_reports_empty(sweep: dict[str, object]) -> None:
    result = sweep["/headings/empty-heading"]
    findings = [f for f in result.deterministic if f.rule_id == headings.EMPTY_RULE]
    assert findings, f"expected an empty-heading finding on {result.url}"
    assert "Empty h2" in findings[0].dom_snippet


def test_target_too_small_reports_size_and_gap(sweep: dict[str, object]) -> None:
    result = sweep["/target/too-small"]
    findings = [f for f in result.deterministic if f.rule_id == target_size.RULE_ID]
    assert len(findings) == 2, f"expected 2 target findings, got {len(findings)}"
    for finding in findings:
        assert "12x12 px" in finding.dom_snippet


def test_names_empty_link_stays_axe_only(sweep: dict[str, object]) -> None:
    """The empty link is named by neither generic nor duplicate rules."""
    result = sweep["/names/empty-link"]
    custom = [f for f in result.deterministic if f.source.value == "custom"]
    assert custom == [], (
        f"/names/empty-link: expected no custom finding, got {_finding_ids(result)}"
    )


def test_repeat_audit_is_identical(server_url: str) -> None:
    async def twice() -> tuple[list[str], list[str]]:
        async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
            first = await _audit(server_url, "/names/duplicate", browser=browser)
            second = await _audit(server_url, "/names/duplicate", browser=browser)
            return _finding_ids(first), _finding_ids(second)

    first, second = asyncio.run(twice())
    assert first == second


# --------------------------------------------------------------------------
# CLI argument handling
# --------------------------------------------------------------------------


def test_cli_unknown_check_exits_2() -> None:
    result = CliRunner().invoke(cli_app, ["page", "https://example.com", "--checks", "axe,bogus"])
    assert result.exit_code == 2
    assert "Unknown check(s)" in result.output
    assert "bogus" in result.output


def test_cli_known_custom_checks_run(server_url: str, tmp_path: Path) -> None:
    out = tmp_path / "out" / "page.json"
    result = CliRunner().invoke(
        cli_app,
        [
            "page",
            server_url + "/names/click-here",
            "--out",
            str(out),
            "--checks",
            "names",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()
    from accessvision.core.schema import PageResult

    written = PageResult.model_validate_json(out.read_text(encoding="utf-8"))
    rule_ids = [f.rule_id for f in written.deterministic]
    assert names.GENERIC_RULE in rule_ids


def test_cli_help_lists_all_checks() -> None:
    result = CliRunner().invoke(cli_app, ["page", "--help"])
    assert result.exit_code == 0
    for check in ("axe", "names", "headings", "target-size"):
        assert check in result.output, f"missing {check}"


def test_cli_writes_artifact_for_fault_route(server_url: str, tmp_path: Path) -> None:
    out = tmp_path / "out" / "page.json"
    result = CliRunner().invoke(
        cli_app, ["page", server_url + "/target/too-small", "--out", str(out), "--json"]
    )
    assert result.exit_code == 0, result.output
    written = PageResult.model_validate_json(out.read_text(encoding="utf-8"))
    assert [f.rule_id for f in written.deterministic if f.source.value == "custom"] == [
        target_size.RULE_ID,
        target_size.RULE_ID,
    ]
