"""AccessVision Streamlit dashboard.

Local-only Streamlit dashboard for browsing scan results and adjudicating
AI findings. No hosted demo runs entirely on the user's machine.

Run with:

    uv run accessvision web --port 8501
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from accessvision.cli.review import _thread_id_from_finding
from accessvision.core.schema import ScanResult
from accessvision.review.store import ReviewStore
from accessvision.review.threads import ReviewThread, ThreadStatus
from accessvision.web.app_core import (
    counts_by_severity,
    counts_by_source,
    crop_map,
    findings_rows,
    load_scan,
    severity_badge,
    source_badge,
    wcag_criteria,
)


def _render_severity_badge(severity: str) -> str:
    return severity_badge(severity)


def _render_source_badge(source: str) -> str:
    return source_badge(source)


def main() -> None:
    """Main dashboard entry point. Called by Streamlit."""
    st.set_page_config(
        page_title="AccessVision Accessibility Dashboard",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    st.title("AccessVision Accessibility Dashboard")

    # ------------------------------------------------------------------
    # Sidebar: file selection
    # ------------------------------------------------------------------

    st.sidebar.title("AccessVision")
    st.sidebar.caption("Deterministic-first accessibility auditor")

    st.sidebar.header("Scan artefact")
    scan_path_str = st.sidebar.text_input(
        "Scan JSON path",
        value="out/scan.json",
        help="Path to scan.json produced by `accessvision crawl`",
    )

    if st.sidebar.button("Load scan", type="primary", width="stretch"):
        st.session_state["scan_path"] = scan_path_str
        st.session_state["scan"] = None
        st.session_state["store"] = ReviewStore()

    scan_path = Path(st.session_state.get("scan_path", scan_path_str))
    if "scan" not in st.session_state:
        st.session_state["scan"] = None
    if "store" not in st.session_state:
        st.session_state["store"] = ReviewStore()

    store: ReviewStore = st.session_state["store"]

    # ------------------------------------------------------------------
    # Load scan
    # ------------------------------------------------------------------

    scan: ScanResult | None = st.session_state["scan"]

    if scan is None:
        scan = load_scan(scan_path)
        if scan is not None:
            st.session_state["scan"] = scan
            # Import / refresh AI findings from the scan as review threads.
            # Works with both scan.json (crawl) and scan.graph.json (graph alt).
            # Pending threads are refreshed with the latest finding data so a
            # re-run with real results overwrites stale 429 errors. Accepted /
            # rejected threads keep your decision.
            imported = 0
            refreshed = 0
            for page in scan.pages:
                for finding in page.ai_findings:
                    thread_id = _thread_id_from_finding(
                        page_url=page.url,
                        finding=finding.model_dump(mode="json"),
                    )
                    thread = ReviewThread.from_ai_finding(
                        thread_id=thread_id,
                        page_url=page.url,
                        finding=finding.model_dump(mode="json"),
                    )
                    existing = store.get(thread_id)
                    if existing is None:
                        store.add(thread)
                        imported += 1
                    elif existing.status == ThreadStatus.PENDING:
                        store.update(thread)
                        refreshed += 1
            if imported:
                st.sidebar.success(f"Imported {imported} new AI finding(s) for review")
            if refreshed:
                st.sidebar.info(f"Refreshed {refreshed} pending AI finding(s)")

    if scan is None:
        st.info("Load a scan.json artefact to get started.")
        st.sidebar.info(
            "Example: `uv run accessvision crawl http://localhost:4321/ --out out/scan.json` "
            "or `uv run accessvision graph alt ... --out out/scan.graph.json`"
        )
        st.stop()

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    total_pages = len(scan.pages)
    total_findings = scan.total_findings()
    errored_pages = scan.errored_pages
    deferred = scan.deferred_candidates

    sev_counts = counts_by_severity(scan)
    src_counts = counts_by_source(scan)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Pages audited", total_pages)
    c2.metric("Total findings", total_findings)
    c3.metric("Errored pages", errored_pages)
    c4.metric("AI deferred", deferred)

    st.divider()

    # Severity breakdown
    st.subheader("Findings by severity")
    if sev_counts:
        sev_cols = st.columns(len(sev_counts))
        for i, (sev, count) in enumerate(sorted(sev_counts.items())):
            sev_cols[i].metric(
                sev.capitalize(),
                count,
                help=f"{count} finding(s) at {sev} severity",
            )
    else:
        st.caption("No findings by severity.")

    if sev_counts:
        st.bar_chart(
            pd.DataFrame(
                {"Severity": list(sev_counts), "Findings": list(sev_counts.values())}
            ).set_index("Severity")
        )

    st.subheader("Findings by source")
    if src_counts:
        src_cols = st.columns(len(src_counts))
        for i, (src, count) in enumerate(sorted(src_counts.items())):
            src_cols[i].metric(
                src.capitalize(),
                count,
                help=f"{count} finding(s) from {src}",
            )
    else:
        st.caption("No findings by source.")

    st.divider()

    # ------------------------------------------------------------------
    # All findings table (filterable)
    # ------------------------------------------------------------------

    st.subheader("All findings")
    rows = findings_rows(scan)
    if rows:
        fcol1, fcol2, fcol3 = st.columns([2, 2, 4])
        sev_options = sorted({row["Severity"] for row in rows})
        src_options = sorted({row["Source"] for row in rows})
        sev_filter = fcol1.multiselect("Severity", sev_options, default=sev_options)
        src_filter = fcol2.multiselect("Source", src_options, default=src_options)
        query = fcol3.text_input("Search page, rule, selector, or title")

        needle = query.strip().lower()
        visible = [
            row
            for row in rows
            if row["Severity"] in sev_filter
            and row["Source"] in src_filter
            and (not needle or needle in " ".join(row.values()).lower())
        ]
        st.caption(f"{len(visible)} of {len(rows)} finding(s)")
        st.dataframe(visible, width="stretch", hide_index=True)
    else:
        st.success("No findings in this scan.")

    st.divider()

    # ------------------------------------------------------------------
    # WCAG criteria exercised
    # ------------------------------------------------------------------

    criteria = wcag_criteria(scan)
    if criteria:
        st.subheader("WCAG criteria exercised")
        wcag_cols = st.columns(min(len(criteria), 6))
        for i, crit in enumerate(sorted(criteria)):
            wcag_cols[i % len(wcag_cols)].metric(crit, "1")

    st.divider()

    # --------------------------------------------------------------------------
    # Per-page findings
    # --------------------------------------------------------------------------

    st.subheader("Findings by page")

    crops = crop_map(scan)
    for page in scan.pages:
        page_findings = list(page.deterministic) + list(page.ai_findings)
        if not page_findings and not page.error:
            continue

        with st.expander(
            f"{page.url} {len(page_findings)} finding(s)"
            + (f" آ· {page.status}" if page.status else "")
            + (f" آ· {page.duration_ms} ms" if page.duration_ms else ""),
            expanded=False,
        ):
            if page.error:
                st.error(f"Load error: {page.error}")

            if not page_findings:
                st.caption("No WCAG 2.2 A/AA violations found.")
                continue

            for f in page_findings:
                col1, col2, col3, col4 = st.columns([2, 2, 3, 5])
                col1.markdown(severity_badge(f.severity.value), unsafe_allow_html=True)
                col2.markdown(source_badge(f.source.value), unsafe_allow_html=True)
                rule = getattr(f, "rule_id", "") or getattr(f, "check", "")
                col3.markdown(f"**{rule}** - {', '.join(f.wcag) if f.wcag else '-'}")
                col4.markdown(f"{f.selector or '-'} . {f.title}")

                crop = crops.get((page.url, f.element_key))
                if crop and Path(crop).is_file():
                    st.image(crop, caption=f.selector or "element crop", width=320)

                dom_snippet = getattr(f, "dom_snippet", None)
                if dom_snippet:
                    st.caption(dom_snippet)
                if f.raw:
                    with st.popover("Details", width="stretch"):
                        st.json(f.raw)

    st.divider()

    # --------------------------------------------------------------------------
    # AI findings pending review
    # --------------------------------------------------------------------------

    st.subheader("AI findings human review")

    pending = store.list_pending()
    if not pending:
        st.success("No AI findings pending review. All clear!")
    else:
        st.write(f"{len(pending)} AI finding(s) awaiting your adjudication.")

        for thread in pending:
            with st.container(border=True):
                col1, col2 = st.columns([4, 1])
                col1.markdown(f"**{thread.check}** `{thread.selector}`")
                col1.caption(
                    f"{thread.page_url} آ· {thread.severity.value} آ· "
                    f"confidence {thread.confidence:.2f}"
                )
                col1.markdown(thread.reasoning)

                crop = crops.get((thread.page_url, thread.element_key))
                if crop and Path(crop).is_file():
                    col1.image(crop, caption=thread.selector, width=280)

                col2.markdown(source_badge("ai"), unsafe_allow_html=True)

                btn_col1, btn_col2 = st.columns(2)
                if btn_col1.button(
                    "Accept",
                    key=f"accept-{thread.thread_id}",
                    type="primary",
                    width="stretch",
                ):
                    thread.accept()
                    store.update(thread)
                    st.rerun()
                if btn_col2.button(
                    "Reject",
                    key=f"reject-{thread.thread_id}",
                    width="stretch",
                ):
                    thread.reject(reason="Rejected via dashboard")
                    store.update(thread)
                    st.rerun()

    st.divider()

    # --------------------------------------------------------------------------
    # Review history
    # --------------------------------------------------------------------------

    all_threads = store.list_all()
    resolved = [t for t in all_threads if t.status != ThreadStatus.PENDING]
    if resolved:
        st.subheader("Review history")
        for t in resolved:
            st.write(
                f"**{t.thread_id}** {t.check} آ· {t.selector} آ· "
                f"{t.status.value}"
                + (f" آ· reason: {t.rejection_reason}" if t.rejection_reason else "")
            )


if __name__ == "__main__":
    main()
