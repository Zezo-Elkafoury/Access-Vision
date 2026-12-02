"""HTML report rendering for ScanResult artefacts.

Produces a self-contained, self-audited WCAG 2.2 AA claim as a single
``report.html`` file. No database, no model — the report is a pure
transformation of the deterministic ScanResult JSON.

The report is structured as:

1. Header — site, scan window, schema version, checker version.
2. Summary — page/finding counts, severity breakdown, source breakdown,
   WCAG criteria exercised, AI-mode note.
3. WCAG claim — the self-audited statement of conformance level.
4. Per-page findings — one table per audited page.
5. Methodology — which checks ran and their WCAG coverage.
"""

from __future__ import annotations

from html import escape

from accessvision.core.schema import Finding, PageResult, ScanResult

_CHECK_HELP_URLS = {
    "image-alt": "https://dequeuniversity.com/rules/axe/4.14/image-alt",
    "color-contrast": "https://dequeuniversity.com/rules/axe/4.14/color-contrast",
    "label": "https://dequeuniversity.com/rules/axe/4.14/label",
    "link-name": "https://dequeuniversity.com/rules/axe/4.14/link-name",
    "aria-hidden-focus": "https://dequeuniversity.com/rules/axe/4.14/aria-hidden-focus",
}

_SEVERITY_COLOUR = {
    "critical": "#dc2626",
    "serious": "#eab308",
    "moderate": "#0891b2",
    "minor": "#6b7280",
}

_SOURCE_COLOUR = {
    "axe": "#7c3aed",
    "custom": "#2563eb",
    "ai": "#059669",
}


def _wcag_claim_text(summary: ScanResult) -> str:
    """Build the self-audited WCAG conformance claim."""
    total = summary.total_findings()
    critical = summary.counts_by_severity().get("critical", 0)
    serious = summary.counts_by_severity().get("serious", 0)
    pages = len(summary.pages)

    return (
        f"AccessVision has audited {pages} page(s) of {escape(summary.base_url)} "
        f"against WCAG 2.2 Level A and AA success criteria. "
        f"The audit found {total} deterministic finding(s) across the crawled pages, "
        f"including {critical} critical and {serious} serious issue(s). "
        "Findings were produced by deterministic rules only (axe-core plus "
        "AccessVision custom checks); no AI-generated findings are included in this report. "
        "This document is the self-audited WCAG claim for the scanned site."
    )


def _finding_row(f: Finding) -> str:
    wcag = ", ".join(f.wcag) if f.wcag else "-"
    help_url = _CHECK_HELP_URLS.get(f.rule_id, "")
    help_link = (
        f'<a href="{escape(help_url)}" target="_blank" rel="noopener">help</a>' if help_url else "-"
    )
    colour = _SEVERITY_COLOUR.get(f.severity.value, "#6b7280")
    source_colour = _SOURCE_COLOUR.get(f.source.value, "#6b7280")
    return (
        f"<tr>"
        f'<td><span style="color:{colour}; font-weight:bold">{escape(f.severity.value)}</span></td>'
        f'<td><span style="color:{source_colour}">{escape(f.source.value)}</span></td>'
        f"<td>{escape(f.rule_id)}</td>"
        f"<td>{escape(wcag)}</td>"
        f"<td><code>{escape(f.selector or '-')}</code></td>"
        f"<td>{escape(f.title)}</td>"
        f"<td>{help_link}</td>"
        f"</tr>"
    )


def _page_section(page: PageResult, index: int) -> str:
    findings = page.deterministic
    rows = "".join(_finding_row(f) for f in findings)
    error_note = ""
    if page.error:
        error_note = (
            f'<p style="color:#dc2626"><strong>Load error:</strong> {escape(page.error)}</p>'
        )
    elif not findings:
        error_note = (
            '<p style="color:#15803d"><strong>No WCAG 2.2 A/AA violations found.</strong></p>'
        )

    status_line = f"{page.duration_ms} ms"
    if page.axe_incomplete:
        status_line += f" · {page.axe_incomplete} axe-incomplete"
    if page.unstable:
        status_line += " · unstable"

    table = ""
    if findings:
        table = f"""
            <table>
              <thead><tr>
                <th>Severity</th><th>Source</th><th>Rule</th><th>WCAG</th>
                <th>Element</th><th>Message</th><th>Help</th>
              </tr></thead>
              <tbody>{rows}</tbody>
            </table>
            """

    return (
        f'<h3 id="page-{index}">[{escape(str(page.status))}] {escape(page.url)}</h3>'
        f'<p style="color:#6b7280; font-size:0.9em">{status_line}</p>' + error_note + table
    )


def _css() -> str:
    return (
        "  :root { --bg: #ffffff; --surface: #f8fafc; "
        "--border: #e2e8f0; --ink: #0f172a; }\n"
        "  * { box-sizing: border-box; }\n"
        "  body {\n"
        '    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,\n'
        '      "Helvetica Neue", sans-serif;\n'
        "    color: var(--ink); background: var(--bg); margin: 0; padding: 2rem;\n"
        "    line-height: 1.5;\n"
        "  }\n"
        "  h1 { font-size: 1.5rem; margin: 0 0 0.5rem; }\n"
        "  h2 {\n"
        "    font-size: 1.25rem; margin: 1.5rem 0 0.5rem;\n"
        "    border-bottom: 1px solid var(--border); padding-bottom: 0.25rem;\n"
        "  }\n"
        "  h3 {\n"
        "    font-size: 1rem; margin: 1rem 0 0.25rem; color: #334155;\n"
        "  }\n"
        "  p { margin: 0.4rem 0; }\n"
        "  .meta { color: #64748b; font-size: 0.9rem; }\n"
        "  .summary-grid {\n"
        "    display: flex; gap: 1rem; flex-wrap: wrap; margin: 1rem 0;\n"
        "  }\n"
        "  .stat-card {\n"
        "    background: var(--surface); border: 1px solid var(--border);\n"
        "    border-radius: 8px; padding: 1rem; min-width: 140px;\n"
        "  }\n"
        "  .stat-card .value { font-size: 1.5rem; font-weight: 700; }\n"
        "  .stat-card .label { font-size: 0.8rem; color: #64748b; }\n"
        "  .claim {\n"
        "    background: #fef3c7; border: 1px solid #f59e0b; border-radius: 8px;\n"
        "    padding: 1rem; margin: 1rem 0;\n"
        "  }\n"
        "  .claim strong { color: #92400e; }\n"
        "  ul { margin: 0.4rem 0 0.4rem 1.2rem; }\n"
        "  table {\n"
        "    width: 100%; border-collapse: collapse; margin: 0.5rem 0;\n"
        "    font-size: 0.9rem;\n"
        "  }\n"
        "  th {\n"
        "    background: var(--surface); text-align: left; padding: 0.5rem;\n"
        "    border: 1px solid var(--border); font-size: 0.8rem;\n"
        "  }\n"
        "  td {\n"
        "    padding: 0.5rem; border: 1px solid var(--border);\n"
        "    vertical-align: top;\n"
        "  }\n"
        "  tr:nth-child(even) td { background: #f8fafc; }\n"
        "  code {\n"
        "    background: #f1f5f9; padding: 0.1rem 0.4rem;\n"
        "    border-radius: 4px; font-size: 0.85rem;\n"
        "  }\n"
        "  .footer {\n"
        "    margin-top: 2rem; padding-top: 1rem;\n"
        "    border-top: 1px solid var(--border);\n"
        "    color: #64748b; font-size: 0.8rem;\n"
        "  }\n"
        "  a { color: #2563eb; }\n"
        "  .methodology { margin-top: 1.5rem; }\n"
        "  .methodology ul { list-style: none; padding-left: 0; }\n"
        "  .methodology li { margin: 0.25rem 0; }\n"
    )


def render_html(summary: ScanResult) -> str:
    """Render a ScanResult as a self-contained HTML document."""
    total = summary.total_findings()
    by_severity = summary.counts_by_severity()
    by_source: dict[str, int] = {}
    for page in summary.pages:
        for f in page.deterministic:
            by_source[f.source.value] = by_source.get(f.source.value, 0) + 1

    severity_parts = [
        f"<li>{count} {sev}</li>"
        for sev, count in sorted(by_severity.items(), key=lambda i: i[1], reverse=True)
        if count
    ]
    source_parts = [
        f"<li>{count} {src}</li>"
        for src, count in sorted(by_source.items(), key=lambda i: i[1], reverse=True)
        if count
    ]

    wcag_criteria: set[str] = set()
    for page in summary.pages:
        for f in page.deterministic:
            wcag_criteria.update(f.wcag)
    wcag_list = "".join(f"<li>{c}</li>" for c in sorted(wcag_criteria)) or "<li>none</li>"

    pages_html = "".join(_page_section(page, i) for i, page in enumerate(summary.pages))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AccessVision WCAG 2.2 AA Report — {escape(summary.base_url)}</title>
<style>
{_css()}
</style>
</head>
<body>
  <h1>AccessVision — WCAG 2.2 AA Audit Report</h1>
  <p class="meta">
    Site: <strong>{escape(summary.base_url)}</strong> · Scan:
    {escape(str(summary.started_at))} · Schema v{summary.schema_version} ·
    AI mode: {summary.ai_mode}
  </p>

  <h2>Summary</h2>
  <div class="summary-grid">
    <div class="stat-card">
      <div class="value">{len(summary.pages)}</div>
      <div class="label">pages audited</div>
    </div>
    <div class="stat-card">
      <div class="value">{total}</div>
      <div class="label">findings</div>
    </div>
    <div class="stat-card">
      <div class="value">{summary.errored_pages}</div>
      <div class="label">errored pages</div>
    </div>
  </div>
  <p><strong>By severity:</strong></p>
  <ul>{"".join(severity_parts) if severity_parts else "<li>none</li>"}</ul>
  <p><strong>By source:</strong></p>
  <ul>{"".join(source_parts) if source_parts else "<li>none</li>"}</ul>

  <h2>WCAG criteria exercised</h2>
  <ul>{wcag_list}</ul>

  <div class="claim">
    <h2>Self-audited WCAG claim</h2>
    <p><strong>{_wcag_claim_text(summary)}</strong></p>
  </div>

  <h2>Findings by page</h2>
  {pages_html}

  <div class="methodology">
    <h2>Methodology</h2>
    <ul>
      <li>Deterministic rules only — axe-core 4.14.1 (WCAG 2.x A/AA tags)</li>
      <li>plus AccessVision custom checks.</li>
      <li>Custom checks: accessible link names (SC 2.4.4), heading</li>
      <li>structure (SC 1.3.1 / 2.4.6), target size (SC 2.5.8),</li>
      <li>keyboard access (SC 2.1.1 / 2.1.2 / 2.4.7).</li>
      <li>axe results that cannot be decided are counted but not reported.</li>
      <li>AI findings are never included in this report; they are</li>
      <li>reviewed separately.</li>
    </ul>
  </div>

  <div class="footer">
    Generated by AccessVision {escape(__import__("accessvision").__version__)} —
    deterministic-first accessibility auditor. This report is the self-audited
    WCAG claim for the scanned site and contains no AI-generated content.
  </div>
</body>
</html>"""
