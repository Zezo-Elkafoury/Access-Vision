"""AccessVision Streamlit dashboard helpers.

Pure functions for rendering findings, badges, and loading scan data.
No Streamlit imports here, so this module is safe to import in tests.
"""

from __future__ import annotations

import json
from pathlib import Path

from accessvision.core.schema import ScanResult, Severity

SEVERITY_COLOUR: dict[str, str] = {
    "critical": "#dc2626",
    "serious": "#eab308",
    "moderate": "#0891b2",
    "minor": "#6b7280",
}

SOURCE_COLOUR: dict[str, str] = {
    "axe": "#7c3aed",
    "custom": "#2563eb",
    "ai": "#059669",
}


def severity_badge(severity: str) -> str:
    """Return an HTML badge span for a severity value."""
    colour = SEVERITY_COLOUR.get(severity, "#6b7280")
    return f'<span style="color:{colour}; font-weight:bold">{severity}</span>'


def source_badge(source: str) -> str:
    """Return an HTML badge span for a source value."""
    colour = SOURCE_COLOUR.get(source, "#6b7280")
    return f'<span style="color:{colour}; font-weight:bold">{source}</span>'


def load_scan(scan_path: Path) -> ScanResult | None:
    """Load and validate a scan.json file. Returns None on any error."""
    if not scan_path.is_file():
        return None
    try:
        data = json.loads(scan_path.read_text(encoding="utf-8"))
        return ScanResult.model_validate(data)
    except Exception:
        return None


def counts_by_severity(scan: ScanResult) -> dict[str, int]:
    """Return finding counts grouped by severity (deterministic + AI)."""
    counts: dict[str, int] = {s.value: 0 for s in Severity}
    for page in scan.pages:
        for f in page.deterministic:
            counts[f.severity.value] += 1
        for f in page.ai_findings:
            counts[f.severity.value] += 1
    return {k: v for k, v in counts.items() if v}


def counts_by_source(scan: ScanResult) -> dict[str, int]:
    """Return finding counts grouped by source (deterministic + AI)."""
    counts: dict[str, int] = {}
    for page in scan.pages:
        for f in page.deterministic:
            counts[f.source.value] = counts.get(f.source.value, 0) + 1
        for f in page.ai_findings:
            counts[f.source.value] = counts.get(f.source.value, 0) + 1
    return counts


def wcag_criteria(scan: ScanResult) -> set[str]:
    """Return the set of WCAG criteria exercised across all pages."""
    criteria: set[str] = set()
    for page in scan.pages:
        for f in page.deterministic:
            criteria.update(f.wcag)
        for f in page.ai_findings:
            criteria.update(f.wcag)
    return criteria


def findings_rows(scan: ScanResult) -> list[dict[str, str]]:
    """Flatten every finding (deterministic + AI) into table rows."""
    rows: list[dict[str, str]] = []
    for page in scan.pages:
        for finding in [*page.deterministic, *page.ai_findings]:
            rule = getattr(finding, "rule_id", "") or getattr(finding, "check", "")
            rows.append(
                {
                    "Page": page.url,
                    "Severity": finding.severity.value,
                    "Source": finding.source.value,
                    "Rule": rule,
                    "WCAG": ", ".join(finding.wcag),
                    "Selector": finding.selector or "",
                    "Title": finding.title,
                }
            )
    return rows


def crop_map(scan: ScanResult) -> dict[tuple[str, str], str]:
    """Map (page_url, element_key) to the crop path captured for that element."""
    crops: dict[tuple[str, str], str] = {}
    for page in scan.pages:
        for candidate in page.ai_candidates:
            if candidate.crop_path:
                crops[(page.url, candidate.element_key)] = candidate.crop_path
    return crops
