"""axe-core runner.

axe is vendored, pinned and checksum-verified. This module only injects it,
runs it with a WCAG 2.2 AA tag set, and maps its output onto our Finding
contract, one finding per affected element rather than one per rule.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any

from playwright.async_api import Page

from accessvision.checks import vendor
from accessvision.core.schema import Finding, Severity, Source
from accessvision.crawler.inpage import RESOLVE_TARGETS_JS

# WCAG 2.2 level A and AA. Best-practice rules are deliberately excluded:
# they are real advice, but they are not success criteria and would pollute
# the precision numbers.
AXE_TAGS: tuple[str, ...] = (
    "wcag2a",
    "wcag2aa",
    "wcag21a",
    "wcag21aa",
    "wcag22a",
    "wcag22aa",
)

_WCAG_TAG = re.compile(r"^wcag(\d)(\d)(\d{1,2})$")

_MAX_HTML = 600
_MAX_SUMMARY = 400

_AXE_RUN_JS = """
async (options) => {
  const result = await axe.run(document, {
    runOnly: { type: "tag", values: options.tags },
    resultTypes: ["violations", "incomplete"],
  });
  return {
    version: axe.version,
    incompleteCount: result.incomplete.length,
    violations: result.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      tags: v.tags,
      help: v.help,
      helpUrl: v.helpUrl,
      nodes: v.nodes.map((n) => ({
        target: n.target,
        html: n.html,
        impact: n.impact,
        failureSummary: n.failureSummary,
      })),
    })),
  };
}
"""


@dataclass
class AxeResult:
    findings: list[Finding] = field(default_factory=list)
    incomplete: int = 0
    version: str = ""
    duration_ms: int = 0


def wcag_from_tags(tags: list[str]) -> list[str]:
    """Map axe tags such as ``wcag111`` to ``1.1.1``, sorted."""
    criteria: set[str] = set()
    for tag in tags:
        match = _WCAG_TAG.match(tag)
        if match is not None:
            criteria.add(f"{match.group(1)}.{match.group(2)}.{int(match.group(3))}")
    return sorted(criteria)


def _severity(impact: str | None) -> Severity:
    """axe impact values are a subset of ours; anything else is moderate."""
    return severity_from_impact(impact)


def severity_from_impact(impact: str | None) -> Severity:
    try:
        return Severity(impact) if impact else Severity.MODERATE
    except ValueError:
        return Severity.MODERATE


def _clip(text: str | None, limit: int) -> str | None:
    if not text:
        return None
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "\u2026"


async def run(
    page: Page,
    *,
    tags: tuple[str, ...] = AXE_TAGS,
) -> AxeResult:
    """Inject axe, run it, and return findings mapped to our contract."""
    started = time.perf_counter()
    await page.add_script_tag(content=vendor.load("axe.min.js"))
    raw: dict[str, Any] = await page.evaluate(_AXE_RUN_JS, {"tags": list(tags)})

    violations: list[dict[str, Any]] = raw.get("violations", [])

    targets: list[Any] = []
    for violation in violations:
        for node in violation.get("nodes", []):
            targets.append(node.get("target"))

    resolved: list[dict[str, str] | None] = (
        await page.evaluate(RESOLVE_TARGETS_JS, targets) if targets else []
    )

    findings: list[Finding] = []
    index = 0
    for violation in violations:
        for node in violation.get("nodes", []):
            identity = resolved[index] if index < len(resolved) else None
            index += 1

            axe_target = node.get("target") or []
            fallback_selector = " ".join(axe_target) if axe_target else ""
            selector = (identity or {}).get("selector") or fallback_selector
            element_key = (identity or {}).get("key") or f"axe:{fallback_selector}"

            findings.append(
                Finding(
                    source=Source.AXE,
                    rule_id=str(violation.get("id", "")),
                    wcag=wcag_from_tags(list(violation.get("tags", []))),
                    severity=severity_from_impact(node.get("impact") or violation.get("impact")),
                    title=str(violation.get("help", violation.get("id", ""))),
                    selector=selector,
                    element_key=element_key,
                    node_html=_clip(node.get("html"), _MAX_HTML),
                    dom_snippet=_clip(node.get("failureSummary"), _MAX_SUMMARY),
                    help_url=violation.get("helpUrl"),
                    raw={
                        "impact": node.get("impact") or violation.get("impact"),
                        "tags": violation.get("tags", []),
                    },
                )
            )

    findings.sort(key=lambda f: (f.severity.rank, f.rule_id, f.selector))

    return AxeResult(
        findings=findings,
        incomplete=int(raw.get("incompleteCount", 0)),
        version=str(raw.get("version", "")),
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
