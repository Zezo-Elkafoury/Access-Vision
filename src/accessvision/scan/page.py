"""Audit a single page.

The orchestration is deliberately boring: open, settle, run the requested
checks, close. No database, no model. C05 reuses this per URL while sharing one
browser.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from accessvision.checks import axe
from accessvision.core.schema import PageResult, PageTimings, Screenshots
from accessvision.core.url import normalize_url
from accessvision.crawler.browser import Browser, BrowserOptions

SUPPORTED_CHECKS: frozenset[str] = frozenset({"axe"})


@dataclass(frozen=True)
class AuditOptions:
    checks: tuple[str, ...] = ("axe",)
    timeout_ms: int = 20_000
    settle_quiet_ms: int = 500
    width: int = 1280
    height: int = 720
    headless: bool = True
    screenshot: Path | None = None

    def browser_options(self) -> BrowserOptions:
        return BrowserOptions(
            width=self.width,
            height=self.height,
            timeout_ms=self.timeout_ms,
            settle_quiet_ms=self.settle_quiet_ms,
            headless=self.headless,
        )


def unsupported(checks: tuple[str, ...]) -> list[str]:
    return [check for check in checks if check not in SUPPORTED_CHECKS]


async def audit_page(
    url: str,
    options: AuditOptions | None = None,
    *,
    browser: Browser | None = None,
) -> PageResult:
    """Audit one URL. Pass a browser to share it across pages."""
    opts = options or AuditOptions()
    url_key = normalize_url(url)

    owns_browser = browser is None
    active = browser or Browser(opts.browser_options())
    if owns_browser:
        await active.start()

    try:
        try:
            loaded = await active.load(url)
        except Exception as exc:
            return PageResult(url=url, url_key=url_key, error=f"{type(exc).__name__}: {exc}")

        try:
            timings = PageTimings(load_ms=loaded.duration_ms)
            result = PageResult(
                url=loaded.url,
                url_key=url_key,
                status=loaded.status,
                duration_ms=loaded.duration_ms,
                timings=timings,
                unstable=loaded.settle == "cap",
            )

            if "axe" in opts.checks:
                try:
                    axe_result = await axe.run(loaded.page)
                except Exception as exc:
                    # One uncooperative page must not abort a whole crawl.
                    result.error = f"axe failed: {type(exc).__name__}: {exc}"
                    return result
                result.deterministic.extend(axe_result.findings)
                result.axe_incomplete = axe_result.incomplete
                if axe_result.version:
                    result.tool_versions["axe"] = axe_result.version
                result.timings.axe_ms = axe_result.duration_ms

            if opts.screenshot is not None:
                await active.screenshot(loaded.page, opts.screenshot)
                result.screenshots = Screenshots(full_page=str(opts.screenshot))

            result.duration_ms = loaded.duration_ms + result.timings.axe_ms
            return result
        finally:
            await loaded.close()
    finally:
        if owns_browser:
            await active.stop()
