"""CI gate: compare a scan against a baseline and fail on new regressions.

The CI gate only fails on *new* serious/critical deterministic findings
(axe + custom checks). AI findings never gate CI by default. A finding
matches a baseline finding when rule_id, selector, and wcag all agree.

Usage:

    accessvision ci --url http://staging.example.com/ \
        --baseline accessvision.baseline.json --ai-mode degraded
"""

from __future__ import annotations

from dataclasses import dataclass

from accessvision.core.schema import Finding, ScanResult, Severity

# Severities that gate CI. Moderate/minor findings are reported but don't fail.
GATE_SEVERITIES = {Severity.CRITICAL, Severity.SERIOUS}


def _finding_key(finding: Finding) -> tuple[str, str, tuple[str, ...]]:
    """Stable identity for a finding: rule_id + selector + wcag."""
    return (finding.rule_id, finding.selector, tuple(sorted(finding.wcag)))


def _new_regressions(
    baseline_findings: list[Finding], current_findings: list[Finding]
) -> list[Finding]:
    """Findings in `current` that have no match in `baseline`."""
    baseline_keys = {_finding_key(f) for f in baseline_findings}
    return [f for f in current_findings if _finding_key(f) not in baseline_keys]


@dataclass(frozen=True)
class GateResult:
    """Outcome of a CI gate comparison."""

    passed: bool
    new_critical: list[Finding]
    new_serious: list[Finding]
    new_moderate: list[Finding]
    new_minor: list[Finding]
    total_current: int
    total_baseline: int

    @property
    def blocking_findings(self) -> list[Finding]:
        """Findings that cause CI to fail (new serious/critical)."""
        return [*self.new_critical, *self.new_serious]


def gate_scan(baseline: ScanResult | None, current: ScanResult) -> GateResult:
    """Compare `current` against `baseline` and return a GateResult.

    If `baseline` is None (first run), all current serious/critical
    findings are treated as new regressions.
    """
    if baseline is None:
        baseline_deterministic: list[Finding] = []
    else:
        baseline_deterministic = [f for page in baseline.pages for f in page.deterministic]

    current_deterministic = [f for page in current.pages for f in page.deterministic]

    regressions = _new_regressions(baseline_deterministic, current_deterministic)

    new_critical = [f for f in regressions if f.severity == Severity.CRITICAL]
    new_serious = [f for f in regressions if f.severity == Severity.SERIOUS]
    new_moderate = [f for f in regressions if f.severity == Severity.MODERATE]
    new_minor = [f for f in regressions if f.severity == Severity.MINOR]

    passed = not (new_critical or new_serious)

    return GateResult(
        passed=passed,
        new_critical=new_critical,
        new_serious=new_serious,
        new_moderate=new_moderate,
        new_minor=new_minor,
        total_current=len(current_deterministic),
        total_baseline=len(baseline_deterministic),
    )
