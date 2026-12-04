"""Audit a single page.

The orchestration is deliberately boring: open, settle, run the requested
checks, close. No database, no model. C05 reuses this per URL while sharing one
browser.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from playwright.async_api import Page

from accessvision.checks import axe, headings, keyboard, names, target_size
from accessvision.core.schema import (
    AiCandidate,
    CheckId,
    Finding,
    PageResult,
    PageTimings,
    Screenshots,
)
from accessvision.core.url import normalize_url
from accessvision.crawler.browser import Browser, BrowserOptions

CheckRunner = Callable[[Page], Awaitable[list[Finding]]]

CUSTOM_CHECKS: dict[str, CheckRunner] = {
    "names": names.run,
    "headings": headings.run,
    "target-size": target_size.run,
    "keyboard": keyboard.run,
}

SUPPORTED_CHECKS: frozenset[str] = frozenset({"axe", *CUSTOM_CHECKS})
DEFAULT_CHECKS: tuple[str, ...] = (
    "axe",
    "names",
    "headings",
    "target-size",
    "keyboard",
)


@dataclass(frozen=True)
class AuditOptions:
    checks: tuple[str, ...] = DEFAULT_CHECKS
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


async def _run_checks(
    loaded,
    opts: AuditOptions,
) -> PageResult:
    """Run the requested checks on an already-loaded page.

    Returns a ``PageResult`` with findings populated. The caller is responsible
    for closing ``loaded.page``.
    """
    result = PageResult(
        url=loaded.url,
        url_key=normalize_url(loaded.url),
        status=loaded.status,
        duration_ms=loaded.duration_ms,
        timings=PageTimings(load_ms=loaded.duration_ms),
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

    custom_started = time.perf_counter()
    for name, runner in CUSTOM_CHECKS.items():
        if name not in opts.checks:
            continue
        try:
            result.deterministic.extend(await runner(loaded.page))
        except Exception as exc:
            result.error = f"{name} failed: {type(exc).__name__}: {exc}"
            return result
    result.timings.custom_ms = int((time.perf_counter() - custom_started) * 1000)

    # ------------------------------------------------------------------
    # AI candidate detection: find images that need AI judgement
    # --------------------------------------------------------------------------
    ai_candidates = await _detect_ai_candidates(loaded.page)
    result.ai_candidates.extend(ai_candidates)

    # Severity first, then a stable tie-break, so the table and the artefact
    # agree no matter which check produced a finding.
    result.deterministic.sort(
        key=lambda finding: (finding.severity.rank, finding.rule_id, finding.selector)
    )

    result.duration_ms = loaded.duration_ms + result.timings.axe_ms + result.timings.custom_ms
    return result


# --------------------------------------------------------------------------
# AI candidate detection
# --------------------------------------------------------------------------


# JavaScript: collect img elements with their attributes so we can decide
# which ones need AI judgement.
_COLLECT_IMG_JS = """
(() => {
  return Array.from(document.querySelectorAll("img")).map((el) => {
    return {
      src: el.getAttribute("src") || "",
      alt: el.getAttribute("alt") || "",
      role: el.getAttribute("role") || "",
      ariaHidden: el.getAttribute("aria-hidden") || "",
      width: el.naturalWidth || el.width || 0,
      height: el.naturalHeight || el.height || 0,
    };
  });
})
"""


def _should_gate(alt: str, role: str, aria_hidden: str) -> bool:
    """Return True if the image can be handled deterministically (no AI needed)."""
    alt = (alt or "").strip()

    # No alt at all on an image is axe's job.
    if alt == "" and role == "img":
        return True

    # Empty alt on a purely decorative image is correctly handled by rules.
    if alt == "" and role == "presentation":
        return True

    # Alt text that is just a file name is regex-detectable.
    _FILENAME_RE = re.compile(r"^[\w\-]+\.(svg|png|jpg|jpeg|gif|webp)$", re.IGNORECASE)
    stem = PurePosixPath(alt).stem
    if _FILENAME_RE.match(alt) or _FILENAME_RE.match(stem):
        return True

    # Generic alt text is regex-detectable.
    _GENERIC = {
        "image",
        "picture",
        "photo",
        "graphic",
        "placeholder",
        "image1",
        "image2",
        "img",
        "photo1",
        "photo2",
    }
    return alt.lower() in _GENERIC


async def _detect_ai_candidates(page: Page) -> list[AiCandidate]:
    """Collect img elements that need AI judgement.

    Returns a list of AiCandidate objects for images whose alt text cannot be
    decided by deterministic rules alone.
    """
    items = await page.evaluate(_COLLECT_IMG_JS)
    candidates: list[AiCandidate] = []

    for item in items:
        src = item.get("src", "")
        alt = item.get("alt", "")
        role = item.get("role", "")
        aria_hidden = item.get("ariaHidden", "")
        width = item.get("width", 0)
        height = item.get("height", 0)

        # Skip if aria-hidden=true (already hidden from AT)
        if aria_hidden == "true":
            continue

        # Skip if axe would handle it (no alt at all)
        if not alt and role == "img":
            continue

        # Skip if rules can handle it (decorative empty, filename alt, generic alt)
        if _should_gate(alt, role, aria_hidden):
            continue

        # This needs AI judgement
        candidates.append(
            AiCandidate(
                check=CheckId.ALT_QUALITY,
                selector=f'img[src="{src}"]',
                element_key=f"img:{src}",
                reason="Accessible name needs AI judgement",
                crop_path=None,
                full_page_path=None,
                image_hash=None,
                dropped=False,
                context={
                    "alt": alt,
                    "in_link": False,
                    "link_text": "",
                    "caption": "",
                    "surrounding_text": "",
                    "filename": src.split("/")[-1] if src else "",
                    "role": role,
                    "width": width,
                    "height": height,
                },
            )
        )

    return candidates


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
            result = await _run_checks(loaded, opts)
            if opts.screenshot is not None:
                await active.screenshot(loaded.page, opts.screenshot)
                result.screenshots = Screenshots(full_page=str(opts.screenshot))
            return result
        finally:
            await loaded.close()
    finally:
        if owns_browser:
            await active.stop()
