"""C04: keyboard focus checks — tab-walk, unreachable elements, focus outline.

Each fault family lives on its own keyboard route with a clean control route.
Assertions pin rule_id, wcag criterion and severity.
"""

from __future__ import annotations

import asyncio

import pytest
from typer.testing import CliRunner

from accessvision.checks import keyboard
from accessvision.cli.app import app as cli_app
from accessvision.core.schema import PageResult, Severity
from accessvision.crawler.browser import Browser, BrowserOptions
from accessvision.scan.page import DEFAULT_CHECKS, SUPPORTED_CHECKS, AuditOptions, audit_page

pytestmark = pytest.mark.c04

SETTLE_MS = 150

FAULT_ROUTES = {
    "/keyboard/focus-trap": {
        "rule_id": keyboard.FOCUS_TRAP_RULE,
        "wcag": ["2.1.2"],
        "severity": Severity.CRITICAL,
        "min_count": 1,
    },
    "/keyboard/unreachable": {
        "rule_id": keyboard.UNREACHABLE_RULE,
        "wcag": ["2.1.1"],
        "severity": Severity.SERIOUS,
        "min_count": 1,
    },
    "/keyboard/focus-invisible": {
        "rule_id": keyboard.FOCUS_INVISIBLE_RULE,
        "wcag": ["2.4.7"],
        "severity": Severity.SERIOUS,
        "min_count": 1,
    },
}

CONTROL_ROUTES = ["/keyboard/control"]


def _rule_ids(result) -> list[str]:
    return sorted(f"{f.rule_id}:{f.selector}" for f in result.deterministic)


async def _audit(base_url: str, route: str, browser=None) -> object:
    owns_browser = browser is None
    active = browser or Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS))
    if owns_browser:
        await active.start()
    try:
        return await audit_page(
            base_url + route,
            AuditOptions(settle_quiet_ms=SETTLE_MS),
            browser=active,
        )
    finally:
        if owns_browser:
            await active.stop()


async def _sweep(base_url: str) -> dict[str, object]:
    async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
        results: dict[str, object] = {}
        for route in [*FAULT_ROUTES, *CONTROL_ROUTES]:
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
# Fault routes
# --------------------------------------------------------------------------


def test_fault_routes_provide_expected_keyboard_findings(
    sweep: dict[str, object],
) -> None:
    for route, expectation in FAULT_ROUTES.items():
        result = sweep[route]
        assert result.error is None, f"{route}: {result.error}"
        findings = [f for f in result.deterministic if f.rule_id == expectation["rule_id"]]
        assert len(findings) >= expectation["min_count"], (
            f"{route}: expected at least {expectation['min_count']} "
            f"{expectation['rule_id']} finding(s), got {_rule_ids(result)}"
        )
        for finding in findings:
            assert finding.wcag == expectation["wcag"], f"{route}: wcag {finding.wcag}"
            assert finding.severity == expectation["severity"], f"{route}: {finding.severity}"
            assert finding.source.value == "custom", f"{route}: {finding.source}"


def test_control_stays_clean(sweep: dict[str, object]) -> None:
    result = sweep["/keyboard/control"]
    assert result.error is None, f"{result.error}"
    keyboard_findings = [f for f in result.deterministic if f.source.value == "custom"]
    assert keyboard_findings == [], (
        f"/keyboard/control: unexpected keyboard finding(s): {_rule_ids(result)}"
    )


def test_focus_trap_targets_cycled_inputs(sweep: dict[str, object]) -> None:
    result = sweep["/keyboard/focus-trap"]
    findings = [f for f in result.deterministic if f.rule_id == keyboard.FOCUS_TRAP_RULE]
    assert findings, "expected at least one focus-trap finding"
    joined = " ".join(f.selector for f in findings)
    assert "trap" in joined or "input" in joined, f"unexpected selectors: {joined}"


def test_unreachable_targets_fake_button(sweep: dict[str, object]) -> None:
    result = sweep["/keyboard/unreachable"]
    findings = [f for f in result.deterministic if f.rule_id == keyboard.UNREACHABLE_RULE]
    assert findings, "expected at least one unreachable finding"
    joined = " ".join(f.selector for f in findings)
    assert "fake-delete" in joined, f"expected #fake-delete, got {joined}"


def test_focus_invisible_targets_button(sweep: dict[str, object]) -> None:
    result = sweep["/keyboard/focus-invisible"]
    findings = [f for f in result.deterministic if f.rule_id == keyboard.FOCUS_INVISIBLE_RULE]
    assert findings, "expected at least one focus-invisible finding"
    joined = " ".join(f.selector for f in findings)
    assert "focus-target" in joined, f"expected #focus-target, got {joined}"


def test_repeat_audit_is_identical(server_url: str) -> None:
    async def twice() -> tuple[list[str], list[str]]:
        async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
            first = await _audit(server_url, "/keyboard/focus-trap", browser=browser)
            second = await _audit(server_url, "/keyboard/focus-trap", browser=browser)
            return _rule_ids(first), _rule_ids(second)

    first, second = asyncio.run(twice())
    assert first == second


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("visited", "expected"),
    [
        (["a", "b", "c", "a", "b", "c"], ["a", "b", "c"]),
        (["a", "b", "a", "b"], ["a", "b"]),
        (["a", "b", "c", "d"], None),
        (["a", "a", "a"], ["a"]),
        ([], None),
        (["a"], None),
    ],
)
def test_cycle_suffix(visited: list[str], expected: list[str] | None) -> None:
    assert keyboard._cycle_suffix(list(visited)) == expected


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_unknown_check_exits_2() -> None:
    result = CliRunner().invoke(cli_app, ["page", "https://example.com", "--checks", "axe,bogus"])
    assert result.exit_code == 2
    assert "Unknown check(s)" in result.output
    assert "bogus" in result.output


def test_cli_keyboard_check_runs(server_url: str, tmp_path) -> None:
    out = tmp_path / "out" / "page.json"
    result = CliRunner().invoke(
        cli_app,
        [
            "page",
            server_url + "/keyboard/unreachable",
            "--out",
            str(out),
            "--checks",
            "keyboard",
            "--json",
        ],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()
    written = PageResult.model_validate_json(out.read_text(encoding="utf-8"))
    rule_ids = [f.rule_id for f in written.deterministic]
    assert keyboard.UNREACHABLE_RULE in rule_ids


def test_cli_help_exposes_checks_option() -> None:
    result = CliRunner().invoke(cli_app, ["page", "--help"])
    assert result.exit_code == 0
    assert "--checks" in result.output


def test_keyboard_is_a_supported_and_default_check() -> None:
    assert "keyboard" in SUPPORTED_CHECKS
    assert "keyboard" in DEFAULT_CHECKS
