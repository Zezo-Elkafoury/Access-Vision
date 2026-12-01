"""One Chromium per scan, deterministic pages out of it.

Determinism matters more than it looks: every later stage compares this scan to
the last one, so the same page must render the same way twice or the diff fills
up with noise. That means a fixed viewport, a fixed locale and timezone,
reduced motion, animations neutralised, and an explicit settle instead of a
sleep.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

import playwright.async_api as pw

from accessvision.checks import vendor
from accessvision.crawler.inpage import INIT_SCRIPT, SETTLE_JS

DEFAULT_TIMEOUT_MS = 20_000
NETWORK_IDLE_CAP_MS = 5_000


@dataclass(frozen=True)
class BrowserOptions:
    width: int = 1280
    height: int = 720
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    settle_quiet_ms: int = 500
    headless: bool = True


@dataclass
class LoadedPage:
    page: pw.Page
    url: str
    status: int
    duration_ms: int
    settle: str

    async def close(self) -> None:
        await self.page.close()


class Browser:
    """Async browser lifecycle. Use as a context manager."""

    def __init__(self, options: BrowserOptions | None = None) -> None:
        self.options = options or BrowserOptions()
        self._playwright: pw.Playwright | None = None
        self._browser: pw.Browser | None = None
        self._context: pw.BrowserContext | None = None

    async def __aenter__(self) -> Browser:
        await self.start()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.stop()

    async def start(self) -> None:
        self._playwright = await pw.async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self.options.headless)
        self._context = await self._browser.new_context(
            viewport={"width": self.options.width, "height": self.options.height},
            device_scale_factor=1,
            locale="en-US",
            timezone_id="UTC",
            reduced_motion="reduce",
            color_scheme="light",
            # A strict Content-Security-Policy would block the injected axe
            # script and the page would silently report zero findings.
            bypass_csp=True,
        )
        # Accessible names must be spec-correct everywhere, including inside
        # element keys, so the bundle is injected into every frame before any
        # page script runs. Both scripts are checksum-verified on load.
        await self._context.add_init_script(script=vendor.load("dom-accessibility-api.iife.js"))
        await self._context.add_init_script(script=INIT_SCRIPT)

    async def stop(self) -> None:
        if self._context is not None:
            await self._context.close()
            self._context = None
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None

    @property
    def context(self) -> pw.BrowserContext:
        if self._context is None:
            raise RuntimeError("browser is not started")
        return self._context

    async def load(self, url: str) -> LoadedPage:
        """Open a URL, settle it, and return the loaded page."""
        started = time.perf_counter()
        page = await self.context.new_page()
        page.set_default_timeout(self.options.timeout_ms)
        page.set_default_navigation_timeout(self.options.timeout_ms)

        response = await page.goto(url, wait_until="load")
        status = response.status if response is not None else 0

        # Fonts first: fallback fonts change metrics, which changes wrapping.
        await page.evaluate(
            "() => (document.fonts && document.fonts.ready"
            " ? document.fonts.ready.then(() => true) : true)"
        )

        with contextlib.suppress(pw.TimeoutError):
            # Long-polling apps never go idle; the settle below covers them.
            await page.wait_for_load_state("networkidle", timeout=NETWORK_IDLE_CAP_MS)

        settle = await page.evaluate(SETTLE_JS, self.options.settle_quiet_ms)

        return LoadedPage(
            page=page,
            url=page.url,
            status=status,
            duration_ms=int((time.perf_counter() - started) * 1000),
            settle=str(settle),
        )

    async def screenshot(self, page: pw.Page, path: Path, *, full_page: bool = True) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(path), full_page=full_page)
        return path
