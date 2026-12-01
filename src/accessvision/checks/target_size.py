"""Target size (SC 2.5.8, WCAG 2.2).

The criterion is size *or* spacing *or* an exception. Implementing only the size
half would flag every inline link in a paragraph, and every link in a tight list,
which is how target-size checkers earn their reputation for noise.

So this check reports a target only when all three are true:

1. it is smaller than 24 by 24 CSS pixels,
2. it is not an inline target inside a sentence,
3. a 24 px diameter circle centred on it intersects another target's.

That is the wording of the criterion, and it is why ``/target/too-small`` fires
(two 12 px targets touching) while a lone small link does not.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Page

from accessvision.core.schema import Finding, Severity, Source

RULE_ID = "target-size"
MIN_TARGET_PX = 24.0

_COLLECT_JS = """
() => {
  const SELECTOR = [
    "a[href]", "button", "input", "select", "textarea", "summary",
    "[role='button']", "[role='link']", "[role='checkbox']", "[role='radio']",
    "[role='switch']", "[role='tab']", "[role='menuitem']",
  ].join(",");

  const hasAdjacentText = (el) => {
    const hasText = (node) => {
      if (node.nodeType === 3) return node.textContent.trim().length > 0;
      if (node.nodeType === 1) return (node.innerText || "").trim().length > 0;
      return false;
    };
    for (let n = el.previousSibling; n; n = n.previousSibling) {
      if (hasText(n)) return true;
    }
    for (let n = el.nextSibling; n; n = n.nextSibling) {
      if (hasText(n)) return true;
    }
    return false;
  };

  const seen = new Set();
  const items = [];
  for (const el of document.querySelectorAll(SELECTOR)) {
    if (seen.has(el)) continue;
    seen.add(el);

    const type = (el.getAttribute("type") || "").toLowerCase();
    if (el.tagName === "INPUT" && type === "hidden") continue;
    if (el.disabled === true || el.getAttribute("aria-disabled") === "true") continue;

    const style = getComputedStyle(el);
    if (style.display === "none" || style.visibility === "hidden") continue;

    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;

    items.push({
      selector: window.__av.selector(el),
      key: window.__av.key(el),
      tag: el.tagName.toLowerCase(),
      width: rect.width,
      height: rect.height,
      centreX: rect.left + rect.width / 2,
      centreY: rect.top + rect.height / 2,
      inlineInText: style.display === "inline" && hasAdjacentText(el),
      text: (el.innerText || el.value || el.getAttribute("aria-label") || "")
        .trim().replace(/\\s+/g, " ").slice(0, 80),
      html: (el.outerHTML || "").slice(0, 300),
    });
  }
  return items;
}
"""


@dataclass(frozen=True)
class Target:
    selector: str
    element_key: str
    tag: str
    width: float
    height: float
    centre_x: float
    centre_y: float
    inline_in_text: bool
    text: str
    node_html: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> Target:
        return cls(
            selector=str(raw.get("selector", "")),
            element_key=str(raw.get("key", "")),
            tag=str(raw.get("tag", "")),
            width=float(raw.get("width", 0.0)),
            height=float(raw.get("height", 0.0)),
            centre_x=float(raw.get("centreX", 0.0)),
            centre_y=float(raw.get("centreY", 0.0)),
            inline_in_text=bool(raw.get("inlineInText", False)),
            text=str(raw.get("text", "")),
            node_html=str(raw.get("html", "")),
        )

    @property
    def undersized(self) -> bool:
        return self.width < MIN_TARGET_PX or self.height < MIN_TARGET_PX

    def distance_to(self, other: Target) -> float:
        return math.hypot(self.centre_x - other.centre_x, self.centre_y - other.centre_y)


def _nearest(target: Target, targets: list[Target]) -> float:
    others = [other.distance_to(target) for other in targets if other is not target]
    return min(others) if others else math.inf


def violations(targets: list[Target]) -> list[Target]:
    """Targets that fail size *and* spacing and have no exception."""
    return [
        target
        for target in targets
        if target.undersized
        and not target.inline_in_text
        and _nearest(target, targets) < MIN_TARGET_PX
    ]


def findings(targets: list[Target]) -> list[Finding]:
    results: list[Finding] = []
    for target in violations(targets):
        gap = _nearest(target, targets)
        results.append(
            Finding(
                source=Source.CUSTOM,
                rule_id=RULE_ID,
                wcag=["2.5.8"],
                severity=Severity.MODERATE,
                title="Target is smaller than 24 by 24 CSS pixels and too close to another",
                selector=target.selector,
                element_key=target.element_key,
                node_html=target.node_html,
                dom_snippet=(
                    f"{target.width:.0f}x{target.height:.0f} px, "
                    f"{gap:.0f} px from the nearest target"
                ),
                raw={
                    "width": round(target.width, 1),
                    "height": round(target.height, 1),
                    "nearest_px": round(gap, 1),
                },
            )
        )
    results.sort(key=lambda finding: finding.selector)
    return results


async def run(page: Page) -> list[Finding]:
    raw: list[dict[str, Any]] = await page.evaluate(_COLLECT_JS)
    return findings([Target.from_raw(item) for item in raw])
