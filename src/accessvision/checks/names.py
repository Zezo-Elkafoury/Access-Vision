"""Link-name quality (SC 2.4.4).

axe's ``link-name`` only asks whether a name exists. This check asks whether the
name tells you where the link goes. That is judgement, but it does not need a
model: the failures are a closed set of filler phrases, and several links with
the same name pointing at different destinations.

Accessible names come from the vendored ``dom-accessibility-api`` bundle via
``window.__av.name``, so ``aria-label``, ``aria-labelledby`` and hidden text are
handled the way a browser handles them.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import Page

from accessvision.core.schema import Finding, Severity, Source

GENERIC_RULE = "link-name-generic"
DUPLICATE_RULE = "link-name-duplicate"

# Normalised (lowercase, punctuation stripped, whitespace collapsed). Only
# phrases whose meaning is genuinely independent of context belong here:
# "Next" and "Download" are ambiguous-looking but often perfectly clear.
GENERIC_NAMES: frozenset[str] = frozenset(
    {
        "click",
        "click here",
        "click this link",
        "continue reading",
        "details",
        "find out more",
        "full story",
        "here",
        "learn more",
        "link",
        "more",
        "more info",
        "more information",
        "read more",
        "read this",
        "see more",
        "tap here",
        "this",
        "this article",
        "this link",
        "this page",
        "view more",
    }
)

_NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)

_COLLECT_JS = """
() => Array.from(document.querySelectorAll("a[href]")).map((el) => ({
  selector: window.__av.selector(el),
  key: window.__av.key(el),
  name: window.__av.name(el),
  text: (el.innerText || "").trim().replace(/\\s+/g, " ").slice(0, 160),
  href: el.href,
  html: (el.outerHTML || "").slice(0, 300),
}))
"""


@dataclass(frozen=True)
class Link:
    selector: str
    element_key: str
    name: str
    text: str
    href: str
    node_html: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> Link:
        return cls(
            selector=str(raw.get("selector", "")),
            element_key=str(raw.get("key", "")),
            name=str(raw.get("name", "")).strip(),
            text=str(raw.get("text", "")),
            href=str(raw.get("href", "")),
            node_html=str(raw.get("html", "")),
        )


def normalise_name(text: str) -> str:
    """Lowercase, drop punctuation, collapse whitespace."""
    return " ".join(_NON_WORD.sub(" ", text.lower()).split())


def is_generic_name(name: str) -> bool:
    return normalise_name(name) in GENERIC_NAMES


def destination(href: str) -> str:
    """Where a link goes, ignoring the fragment and a trailing slash."""
    parts = urlsplit(href)
    path = parts.path.rstrip("/") or "/"
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.netloc.lower()}{path}{query}"


def _generic_finding(link: Link) -> Finding:
    return Finding(
        source=Source.CUSTOM,
        rule_id=GENERIC_RULE,
        wcag=["2.4.4"],
        severity=Severity.MODERATE,
        title="Link name is generic and does not describe the destination",
        selector=link.selector,
        element_key=link.element_key,
        node_html=link.node_html,
        dom_snippet=f'Link text: "{link.name}"',
        raw={"link_text": link.name, "href": link.href},
    )


def _duplicate_finding(link: Link, shared_with: int, destinations: int) -> Finding:
    return Finding(
        source=Source.CUSTOM,
        rule_id=DUPLICATE_RULE,
        wcag=["2.4.4"],
        severity=Severity.MODERATE,
        title="Several links share this name but lead to different pages",
        selector=link.selector,
        element_key=link.element_key,
        node_html=link.node_html,
        dom_snippet=(
            f'"{link.name}" is used by {shared_with} links pointing to '
            f"{destinations} different destinations"
        ),
        raw={"link_text": link.name, "href": link.href},
    )


def findings(links: list[Link]) -> list[Finding]:
    """Turn collected links into findings. Pure, so it is cheap to test."""
    results: list[Finding] = []

    for link in links:
        # An absent name is axe's ``link-name``. Reporting it twice would
        # double-count the same defect.
        if not link.name:
            continue
        if is_generic_name(link.name):
            results.append(_generic_finding(link))

    groups: dict[str, list[Link]] = defaultdict(list)
    for link in links:
        if link.name and not is_generic_name(link.name) and destination(link.href):
            groups[normalise_name(link.name)].append(link)

    for group in groups.values():
        places = {destination(link.href) for link in group}
        if len(group) < 2 or len(places) < 2:
            continue
        for link in group:
            results.append(_duplicate_finding(link, len(group), len(places)))

    results.sort(key=lambda finding: (finding.rule_id, finding.selector))
    return results


async def run(page: Page) -> list[Finding]:
    raw: list[dict[str, Any]] = await page.evaluate(_COLLECT_JS)
    return findings([Link.from_raw(item) for item in raw])
