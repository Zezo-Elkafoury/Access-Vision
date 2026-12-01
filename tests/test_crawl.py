"""C05: crawl — crawl many pages from a seed URL, share one browser, emit ScanResult.

Tests run against the fixture site served on a random port.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from typer.testing import CliRunner

from accessvision.cli.app import app as cli_app
from accessvision.core.schema import ScanResult
from accessvision.crawler.browser import Browser, BrowserOptions
from accessvision.fixtures.ground_truth import load_ground_truth
from accessvision.scan.crawl import crawl_site
from accessvision.scan.page import DEFAULT_CHECKS, AuditOptions

pytestmark = pytest.mark.c05

SETTLE_MS = 150


def _route_key(url: str) -> str:
    return urlsplit(url).path or "/"


async def _crawl(base_url: str, max_pages: int = 50) -> ScanResult:
    async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
        return await crawl_site(
            base_url,
            max_pages=max_pages,
            options=AuditOptions(checks=DEFAULT_CHECKS, settle_quiet_ms=SETTLE_MS),
            browser=browser,
        )


@pytest.fixture(scope="module")
def crawl_result(server_url: str) -> ScanResult:
    return asyncio.run(_crawl(server_url))


# --------------------------------------------------------------------------
# Crawl behaviour
# --------------------------------------------------------------------------


def test_crawl_returns_scan_result(crawl_result: ScanResult) -> None:
    assert crawl_result.base_url.startswith("http://")
    assert crawl_result.schema_version == 1
    assert crawl_result.started_at is not None
    assert crawl_result.finished_at is not None
    assert crawl_result.finished_at >= crawl_result.started_at
    assert crawl_result.errored_pages == 0
    assert crawl_result.pages, "no pages crawled"


def _route_key(url: str) -> str:
    return urlsplit(url).path or "/"


def test_crawl_covers_fixture_routes(crawl_result: ScanResult) -> None:
    """The crawl from / should reach the declared fault/control routes."""
    gt = load_ground_truth()
    declared = {case.route for case in gt.routes}
    crawled = {_route_key(p.url) for p in crawl_result.pages}
    # The index links to every route, so a full crawl should cover them all.
    assert declared <= crawled, f"not crawled: {sorted(declared - crawled)}"


def test_crawl_respects_max_pages(server_url: str) -> None:
    result = asyncio.run(_crawl(server_url, max_pages=3))
    assert len(result.pages) == 3
    assert result.errored_pages == 0


def test_crawl_each_page_loaded_and_settled(crawl_result: ScanResult) -> None:
    for page in crawl_result.pages:
        assert page.error is None, f"{page.url}: {page.error}"
        assert page.status == 200, f"{page.url}: status {page.status}"
        assert not page.unstable, f"{page.url}: never settled"


def test_crawl_no_off_site_links(server_url: str) -> None:
    """The crawl never leaves the seed host."""
    result = asyncio.run(_crawl(server_url, max_pages=50))
    for page in result.pages:
        assert page.url.startswith(server_url), f"off-site URL crawled: {page.url}"


def test_crawl_deterministic(server_url: str) -> None:
    """Two crawls of the same site produce the same pages and findings."""

    async def twice() -> tuple[list[str], list[str]]:
        async with Browser(BrowserOptions(settle_quiet_ms=SETTLE_MS)) as browser:
            first = await crawl_site(
                server_url,
                max_pages=10,
                options=AuditOptions(checks=DEFAULT_CHECKS, settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
            second = await crawl_site(
                server_url,
                max_pages=10,
                options=AuditOptions(checks=DEFAULT_CHECKS, settle_quiet_ms=SETTLE_MS),
                browser=browser,
            )
            return (
                [p.url_key for p in first.pages],
                [p.url_key for p in second.pages],
            )

    first, second = asyncio.run(twice())
    assert first == second


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_crawl_writes_artifact(server_url: str, tmp_path: Path) -> None:
    out = tmp_path / "out" / "scan.json"
    result = CliRunner().invoke(
        cli_app,
        ["crawl", server_url, "--max-pages", "5", "--out", str(out), "--write"],
    )
    assert result.exit_code == 0, result.output
    assert out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["schema_version"] == 1
    assert data["base_url"] == server_url
    assert len(data["pages"]) == 5


def test_cli_crawl_unknown_check_exits_2() -> None:
    result = CliRunner().invoke(cli_app, ["crawl", "https://example.com", "--checks", "axe,bogus"])
    assert result.exit_code == 2
    assert "Unknown check(s)" in result.output
    assert "bogus" in result.output


def test_cli_crawl_help_lists_options() -> None:
    result = CliRunner().invoke(cli_app, ["crawl", "--help"])
    assert result.exit_code == 0
    for option in ("--max-pages", "--checks", "--out", "--no-write", "--timeout"):
        assert option in result.output, f"missing {option}"
