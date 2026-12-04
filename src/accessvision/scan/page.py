"""Audit a single page.

The orchestration is deliberately boring: open, settle, run the requested
checks, close. No database, no model. C05 reuses this per URL while sharing one
browser.
"""

from __future__ import annotations

import hashlib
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
    # When set, capture a PNG crop of every AI candidate element so the model
    # can see the image itself rather than only its alt text and filename.
    crop_dir: Path | None = None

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
    ai_candidates = await _detect_ai_candidates(
        loaded.page,
        crop_dir=opts.crop_dir,
        url_key=result.url_key,
    )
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


# JavaScript: collect img elements with their attributes and nearby text so
# the judge gets real DOM context (enclosing link, caption, surrounding block).
_COLLECT_IMG_JS = """
(() => {
  const clean = (el, cap) => {
    if (!el) return "";
    const value = (el.innerText || el.textContent || "").replace(/\\s+/g, " ").trim();
    return value.slice(0, cap);
  };
  return Array.from(document.querySelectorAll("img")).map((el) => {
    const link = el.closest("a");
    const figure = el.closest("figure");
    const captionEl = figure ? figure.querySelector("figcaption") : null;
    let block = el.parentElement;
    while (block && !["P", "LI", "TD", "DD", "BLOCKQUOTE"].includes(block.tagName)) {
      block = block.parentElement;
    }
    return {
      src: el.getAttribute("src") || "",
      alt: el.getAttribute("alt") || "",
      role: el.getAttribute("role") || "",
      ariaHidden: el.getAttribute("aria-hidden") || "",
      width: el.naturalWidth || el.width || 0,
      height: el.naturalHeight || el.height || 0,
      inLink: !!link,
      linkText: link
        ? (link.getAttribute("aria-label") || link.getAttribute("title") || clean(link, 200))
        : "",
      caption: clean(captionEl, 300),
      surroundingText: clean(block, 300),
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


async def _capture_crop(
    handle,
    crop_dir: Path,
    url_key: str,
    src: str,
    alt: str,
) -> tuple[str | None, str | None]:
    """Screenshot one ``<img>`` element and return ``(path, sha256)``.

    The crop is a PNG of the rendered element, so the model sees the actual
    pixels regardless of whether the source is SVG, JPEG, or a data URI.
    Failures (hidden/zero-size elements, detached nodes) are non-fatal.
    """
    try:
        crop_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{url_key}|{src}|{alt}".encode()).hexdigest()[:16]
        path = crop_dir / f"{digest}.png"
        if not path.is_file():
            await handle.screenshot(path=str(path), type="png")
        data = path.read_bytes()
        if not data:
            return None, None
        return str(path), hashlib.sha256(data).hexdigest()
    except Exception:
        return None, None


async def _detect_ai_candidates(
    page: Page,
    *,
    crop_dir: Path | None = None,
    url_key: str = "",
) -> list[AiCandidate]:
    """Collect img elements that need AI judgement.

    Returns a list of AiCandidate objects for images whose alt text cannot be
    decided by deterministic rules alone. When ``crop_dir`` is set, each
    candidate also gets a PNG crop and its SHA-256 so the judge can see the
    image itself.
    """
    items = await page.evaluate(_COLLECT_IMG_JS)
    handles = await page.query_selector_all("img") if crop_dir is not None else []
    candidates: list[AiCandidate] = []

    for index, item in enumerate(items):
        src = item.get("src", "")
        alt = item.get("alt", "")
        role = item.get("role", "")
        aria_hidden = item.get("ariaHidden", "")
        width = item.get("width", 0)
        height = item.get("height", 0)
        in_link = bool(item.get("inLink", False))
        link_text = item.get("linkText", "")
        caption = item.get("caption", "")
        surrounding_text = item.get("surroundingText", "")

        # Skip if aria-hidden=true (already hidden from AT)
        if aria_hidden == "true":
            continue

        # Skip if axe would handle it (no alt at all)
        if not alt and role == "img":
            continue

        # Skip if rules can handle it (decorative empty, filename alt, generic alt)
        if _should_gate(alt, role, aria_hidden):
            continue

        crop_path: str | None = None
        image_hash: str | None = None
        if crop_dir is not None and index < len(handles):
            crop_path, image_hash = await _capture_crop(handles[index], crop_dir, url_key, src, alt)

        # This needs AI judgement
        candidates.append(
            AiCandidate(
                check=CheckId.ALT_QUALITY,
                selector=f'img[src="{src}"]',
                element_key=f"img:{src}",
                reason="Accessible name needs AI judgement",
                crop_path=crop_path,
                full_page_path=None,
                image_hash=image_hash,
                dropped=False,
                context={
                    "alt": alt,
                    "in_link": in_link,
                    "link_text": link_text,
                    "caption": caption,
                    "surrounding_text": surrounding_text,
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
