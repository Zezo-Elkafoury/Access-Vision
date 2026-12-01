"""Heading structure (SC 1.3.1, 2.4.6).

axe's ``heading-order`` rule is best-practice rather than a success criterion, so
it is excluded from our axe run. The two failures that genuinely map onto WCAG
are implemented here: a skipped level (h2 straight to h4) and an empty heading.

Level is taken from ``aria-level`` when present, because a ``role=heading``
element without it is an h2 by specification.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from playwright.async_api import Page

from accessvision.core.schema import Finding, Severity, Source

SKIP_RULE = "heading-level-skip"
EMPTY_RULE = "heading-empty"

_COLLECT_JS = """
() => Array.from(document.querySelectorAll("h1,h2,h3,h4,h5,h6,[role='heading']")).map((el) => {
  const explicit = parseInt(el.getAttribute("aria-level") || "", 10);
  const tag = el.tagName.toLowerCase();
  const fromTag = /^h[1-6]$/.test(tag) ? Number(tag[1]) : 2;
  return {
    level: Number.isFinite(explicit) && explicit > 0 ? explicit : fromTag,
    text: window.__av.name(el),
    selector: window.__av.selector(el),
    key: window.__av.key(el),
    html: (el.outerHTML || "").slice(0, 300),
  };
})
"""


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    selector: str
    element_key: str
    node_html: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> Heading:
        return cls(
            level=int(raw.get("level", 0)),
            text=str(raw.get("text", "")).strip(),
            selector=str(raw.get("selector", "")),
            element_key=str(raw.get("key", "")),
            node_html=str(raw.get("html", "")),
        )


def empty_headings(headings: list[Heading]) -> list[Heading]:
    return [heading for heading in headings if not heading.text]


def skipped_levels(headings: list[Heading]) -> list[Heading]:
    """Headings that jump more than one level deeper than the one before.

    A page whose first heading is an h2 is not flagged: starting below h1 is a
    style question, not a WCAG failure. Only an actual jump is.
    """
    off: list[Heading] = []
    previous: Heading | None = None
    for heading in headings:
        if previous is not None and heading.level > previous.level + 1:
            off.append(heading)
        previous = heading
    return off


def findings(headings: list[Heading]) -> list[Finding]:
    results: list[Finding] = []

    for heading in skipped_levels(headings):
        results.append(
            Finding(
                source=Source.CUSTOM,
                rule_id=SKIP_RULE,
                wcag=["1.3.1"],
                severity=Severity.SERIOUS,
                title=f"Heading level jumps to h{heading.level}",
                selector=heading.selector,
                element_key=heading.element_key,
                node_html=heading.node_html,
                dom_snippet=f"h{heading.level}: {heading.text}",
                raw={"level": heading.level, "text": heading.text},
            )
        )

    for heading in empty_headings(headings):
        results.append(
            Finding(
                source=Source.CUSTOM,
                rule_id=EMPTY_RULE,
                wcag=["2.4.6"],
                severity=Severity.MODERATE,
                title="Heading has no text",
                selector=heading.selector,
                element_key=heading.element_key,
                node_html=heading.node_html,
                dom_snippet=f"Empty h{heading.level}",
                raw={"level": heading.level},
            )
        )

    results.sort(key=lambda finding: (finding.rule_id, finding.selector))
    return results


async def run(page: Page) -> list[Finding]:
    raw: list[dict[str, Any]] = await page.evaluate(_COLLECT_JS)
    return findings([Heading.from_raw(item) for item in raw])
