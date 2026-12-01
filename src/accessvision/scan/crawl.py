"""Crawl a site: discover links within the same host, audit each page.

The crawl is breadth-first from a seed URL. Only links whose host matches the
seed host are followed, so a crawl never wanders off-site. Each page is loaded
once: links are discovered, then the deterministic checks run on the same
loaded page before it is closed. Pages share a single browser, keeping memory
bounded while preserving deterministic output.

Nothing here touches the database or a model. The crawl emits a portable
``ScanResult`` JSON artefact that C06 persists and C07 diffs/reports.
"""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime
from urllib.parse import urlsplit

from playwright.async_api import Page

from accessvision.core.schema import PageResult, ScanResult
from accessvision.crawler.browser import Browser, BrowserOptions
from accessvision.scan.page import AuditOptions, _run_checks


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


def _normalize(url: str) -> str:
    """Drop the fragment so /page#section and /page are one URL."""
    parts = urlsplit(url)
    return parts._replace(fragment="").geturl()


async def _discover_links(page: Page, base_host: str) -> list[str]:
    """Return absolute, same-host URLs linked from the page, in document order."""
    hrefs: list[str] = await page.evaluate(
        "() => Array.from(document.querySelectorAll('a[href]')).map((a) => a.href)"
    )
    found: list[str] = []
    seen: set[str] = set()
    for href in hrefs:
        absolute = _normalize(href)
        if absolute in seen:
            continue
        seen.add(absolute)
        if _host(absolute) == base_host:
            found.append(absolute)
    return found


async def crawl_site(
    base_url: str,
    *,
    max_pages: int = 50,
    options: AuditOptions | None = None,
    browser: Browser | None = None,
) -> ScanResult:
    """Crawl `base_url` and its same-host links, auditing every page.

    Returns a ``ScanResult``. Passing a `browser` lets a caller (for example
    C06 persist) share one browser across many crawls.
    """
    opts = options or AuditOptions()
    base_host = _host(base_url)

    owns_browser = browser is None
    active = browser or Browser(
        BrowserOptions(
            timeout_ms=opts.timeout_ms,
            headless=opts.headless,
        )
    )
    if owns_browser:
        await active.start()

    started_at = datetime.now(UTC)
    queue: deque[str] = deque([base_url])
    visited: set[str] = set()
    pages: list[PageResult] = []
    errored_pages = 0

    try:
        while queue and len(pages) < max_pages:
            url = queue.popleft()
            normalized = _normalize(url)
            if normalized in visited:
                continue
            visited.add(normalized)

            try:
                loaded = await active.load(normalized)
            except Exception as exc:
                pages.append(
                    PageResult(
                        url=url,
                        url_key=normalized,
                        status=0,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
                errored_pages += 1
                continue

            try:
                # Discover links before running checks, so the page is loaded
                # only once per crawl.
                if len(pages) < max_pages:
                    try:
                        links = await _discover_links(loaded.page, base_host)
                        for link in links:
                            if link not in visited and link not in queue:
                                queue.append(link)
                    except Exception:
                        # Link discovery is best effort; never abort a crawl.
                        pass

                result = await _run_checks(loaded, opts)
                pages.append(result)
                if result.error:
                    errored_pages += 1
            finally:
                await loaded.close()

    finally:
        if owns_browser:
            await active.stop()

    finished_at = datetime.now(UTC)
    return ScanResult(
        schema_version=1,
        site_name=base_host,
        base_url=base_url,
        started_at=started_at,
        finished_at=finished_at,
        pages=pages,
        errored_pages=errored_pages,
        deferred_candidates=sum(len(page.ai_candidates) for page in pages),
    )
