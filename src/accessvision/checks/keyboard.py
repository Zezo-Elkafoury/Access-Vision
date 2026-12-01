"""Keyboard access (SC 2.1.1, 2.1.2, 2.4.7).

Three checks that axe does not cover reliably:

1. ``keyboard-focus-trap`` (2.1.2) - a scripted Tab walk that detects when
   focus cycles inside a subset of the page and never reaches the rest.
2. ``keyboard-unreachable`` (2.1.1) - an interactive element (role button/link,
   an onclick handler, or a pointer cursor) that is not in the Tab order.
3. ``keyboard-focus-invisible`` (2.4.7) - a focusable element whose focus
   outline is removed by CSS, so a keyboard user cannot tell where they are.

The Tab walk drives the real browser keyboard (``page.keyboard.press``) so
``preventDefault`` in page scripts is honoured - that is exactly how a focus
trap is built, and it is the only way to detect one deterministically.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Page

from accessvision.core.schema import Finding, Severity, Source

FOCUS_TRAP_RULE = "keyboard-focus-trap"
UNREACHABLE_RULE = "keyboard-unreachable"
FOCUS_INVISIBLE_RULE = "keyboard-focus-invisible"

# Elements that can be interactive or focusable.
_FOCUSABLE_SELECTOR = ",".join(
    [
        "a[href]",
        "button",
        "input",
        "select",
        "textarea",
        "summary",
        "[role='button']",
        "[role='link']",
        "[role='checkbox']",
        "[role='radio']",
        "[role='switch']",
        "[role='tab']",
        "[role='menuitem']",
        "[tabindex]",
    ]
)

# Maximum Tab presses: enough to walk every focusable element twice.
_TAB_MAX_STEPS_PER_ELEMENT = 2
_TAB_EXTRA_STEPS = 10

_SELECTOR_JS = json.dumps(_FOCUSABLE_SELECTOR)

# Plain strings (not f-strings) so the JS braces are literal. The selector is
# spliced in with json.dumps, which is also valid JavaScript.
_COLLECT_JS = (
    "(() => {\n"
    f"  const SELECTOR = {_SELECTOR_JS};\n"
    "  const seen = new Set();\n"
    "  const items = [];\n"
    "  for (const el of document.querySelectorAll(SELECTOR)) {\n"
    "    if (seen.has(el)) continue;\n"
    "    seen.add(el);\n"
    '    const type = (el.getAttribute("type") || "").toLowerCase();\n'
    '    if (el.tagName === "INPUT" && type === "hidden") continue;\n'
    '    if (el.disabled === true || el.getAttribute("aria-disabled") === "true") continue;\n'
    "    const style = getComputedStyle(el);\n"
    '    if (style.display === "none" || style.visibility === "hidden") continue;\n'
    "    const rect = el.getBoundingClientRect();\n"
    "    if (rect.width <= 0 || rect.height <= 0) continue;\n"
    '    const role = (el.getAttribute("role") || "").trim();\n'
    '    const onclick = el.getAttribute("onclick") || "";\n'
    "    const clickable =\n"
    '      role === "button" || role === "link" || !!onclick || style.cursor === "pointer";\n'
    "    // tabIndex >= 0 means reachable by Tab; < 0 means not in the Tab order.\n"
    "    items.push({\n"
    "      selector: window.__av.selector(el),\n"
    "      key: window.__av.key(el),\n"
    "      tag: el.tagName.toLowerCase(),\n"
    "      role,\n"
    "      tabIndex: el.tabIndex,\n"
    "      focusable: el.tabIndex >= 0,\n"
    "      clickable,\n"
    '      text: (el.innerText || el.value || el.getAttribute("aria-label") || "")\n'
    '        .trim().replace(/\\\\s+/g, " ").slice(0, 80),\n'
    '      html: (el.outerHTML || "").slice(0, 300),\n'
    "    });\n"
    "  }\n"
    "  return items;\n"
    "})();\n"
)

# Focus every focusable element and read its computed focus styles.
_FOCUS_STYLE_JS = (
    "(() => {\n"
    f"  const SELECTOR = {_SELECTOR_JS};\n"
    "  const results = [];\n"
    "  for (const el of document.querySelectorAll(SELECTOR)) {\n"
    '    const type = (el.getAttribute("type") || "").toLowerCase();\n'
    '    if (el.tagName === "INPUT" && type === "hidden") continue;\n'
    '    if (el.disabled === true || el.getAttribute("aria-disabled") === "true") continue;\n'
    "    const style = getComputedStyle(el);\n"
    '    if (style.display === "none" || style.visibility === "hidden") continue;\n'
    "    const rect = el.getBoundingClientRect();\n"
    "    if (rect.width <= 0 || rect.height <= 0) continue;\n"
    "    // Only elements in the Tab order need a visible focus indicator.\n"
    "    if (el.tabIndex < 0) continue;\n"
    "    el.focus({ preventScroll: true });\n"
    "    const cs = window.getComputedStyle(el);\n"
    '    const outline = (cs.outline || "").trim();\n'
    '    const outlineStyle = (cs.outlineStyle || "").trim();\n'
    '    const outlineWidth = (cs.outlineWidth || "").trim();\n'
    '    const boxShadow = (cs.boxShadow || "").trim();\n'
    '    const noOutline = outlineStyle === "none" || outlineWidth === "0px";\n'
    '    if (noOutline && boxShadow === "none") {\n'
    "      results.push({\n"
    "        selector: window.__av.selector(el),\n"
    "        key: window.__av.key(el),\n"
    "        tag: el.tagName.toLowerCase(),\n"
    '        html: (el.outerHTML || "").slice(0, 300),\n'
    "      });\n"
    "    }\n"
    "  }\n"
    "  return results;\n"
    "})();\n"
)


@dataclass(frozen=True)
class Interactive:
    selector: str
    element_key: str
    tag: str
    role: str
    tab_index: int
    focusable: bool
    clickable: bool
    text: str
    node_html: str

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> Interactive:
        return cls(
            selector=str(raw.get("selector", "")),
            element_key=str(raw.get("key", "")),
            tag=str(raw.get("tag", "")),
            role=str(raw.get("role", "")),
            tab_index=int(raw.get("tabIndex", 0)),
            focusable=bool(raw.get("focusable", False)),
            clickable=bool(raw.get("clickable", False)),
            text=str(raw.get("text", "")),
            node_html=str(raw.get("html", "")),
        )


def _cycle_suffix(visited: list[str]) -> list[str] | None:
    """Return the repeating tail cycle of `visited`, or None.

    A focus trap shows up as the active element cycling through a strict
    subset of the focusable elements. We look for the shortest repeated
    block at the end of the walk.
    """
    n = len(visited)
    for length in range(1, n // 2 + 1):
        if n < 2 * length:
            continue
        tail = visited[n - 2 * length : n]
        if tail[:length] == tail[length:]:
            return tail[:length]
    return None


def _trap_findings(cycle: list[str], interactive: list[Interactive]) -> list[Finding]:
    by_key = {item.element_key: item for item in interactive}
    results: list[Finding] = []
    for key in cycle:
        item = by_key.get(key)
        if item is None:
            continue
        results.append(
            Finding(
                source=Source.CUSTOM,
                rule_id=FOCUS_TRAP_RULE,
                wcag=["2.1.2"],
                severity=Severity.CRITICAL,
                title="Focus is trapped and cannot escape by Tab",
                selector=item.selector,
                element_key=item.element_key,
                node_html=item.node_html,
                dom_snippet=f"Focus cycles: {item.text or item.tag}",
                raw={"tag": item.tag, "text": item.text},
            )
        )
    results.sort(key=lambda finding: finding.selector)
    return results


def _unreachable_findings(interactive: list[Interactive]) -> list[Finding]:
    results: list[Finding] = []
    for item in interactive:
        # Clickable but not reachable by Tab: a keyboard user can never get there.
        if item.clickable and not item.focusable:
            results.append(
                Finding(
                    source=Source.CUSTOM,
                    rule_id=UNREACHABLE_RULE,
                    wcag=["2.1.1"],
                    severity=Severity.SERIOUS,
                    title="Interactive element cannot be reached by keyboard",
                    selector=item.selector,
                    element_key=item.element_key,
                    node_html=item.node_html,
                    dom_snippet=(f"{item.tag}: {item.text or item.role or 'unlabeled'}"),
                    raw={"tag": item.tag, "role": item.role, "text": item.text},
                )
            )
    results.sort(key=lambda finding: finding.selector)
    return results


def _focus_invisible_findings(raw_items: list[dict[str, Any]]) -> list[Finding]:
    results: list[Finding] = []
    for raw in raw_items:
        results.append(
            Finding(
                source=Source.CUSTOM,
                rule_id=FOCUS_INVISIBLE_RULE,
                wcag=["2.4.7"],
                severity=Severity.SERIOUS,
                title="Focus indicator is removed by CSS",
                selector=str(raw.get("selector", "")),
                element_key=str(raw.get("key", "")),
                node_html=str(raw.get("html", "")),
                dom_snippet="Focus outline removed",
                raw={"tag": str(raw.get("tag", ""))},
            )
        )
    results.sort(key=lambda finding: finding.selector)
    return results


async def run(page: Page) -> list[Finding]:
    interactive: list[Interactive] = [
        Interactive.from_raw(item) for item in await page.evaluate(_COLLECT_JS)
    ]
    all_keys = {item.element_key for item in interactive if item.focusable}

    # Scripted Tab walk through the real browser focus order.
    visited: list[str] = []
    await page.evaluate("() => document.body.focus()")
    max_steps = max(10, _TAB_MAX_STEPS_PER_ELEMENT * len(all_keys) + _TAB_EXTRA_STEPS)
    for _ in range(max_steps):
        await page.keyboard.press("Tab")
        key = await page.evaluate(
            "() => { const e = document.activeElement; return e ? window.__av.key(e) : null; }"
        )
        if not key:
            break
        visited.append(key)

    results: list[Finding] = []
    cycle = _cycle_suffix(visited)
    if cycle is not None and len(set(cycle)) < len(all_keys):
        results.extend(_trap_findings(cycle, interactive))

    results.extend(_unreachable_findings(interactive))

    focus_invisible_raw = await page.evaluate(_FOCUS_STYLE_JS)
    results.extend(_focus_invisible_findings(focus_invisible_raw))

    return results
