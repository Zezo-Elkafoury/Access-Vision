"""ORM models for persisted scan data.

Tables:

- ``sites`` - one per base_url that has been crawled.
- ``scans`` - one crawl run, references a site.
- ``scan_pages`` - one audited page within a scan.
- ``issues`` - canonical issue definition (rule_id + wcag + severity + source).
- ``issue_occurrences`` - one finding instance on one page, links to an issue.

Everything is JSON-tolerant so a scan can be round-tripped losslessly.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now().astimezone(tz=None)  # naive UTC for DB storage


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    base_url: Mapped[str] = mapped_column(Text, nullable=False, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )

    scans: Mapped[list[Scan]] = relationship(back_populates="site", cascade="all, delete-orphan")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Site(id={self.id}, base_url={self.base_url!r})>"


class Scan(Base):
    __tablename__ = "scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"), nullable=False, index=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    total_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errored_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ai_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="on")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )

    site: Mapped[Site] = relationship(back_populates="scans")
    pages: Mapped[list[ScanPage]] = relationship(
        back_populates="scan", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Scan(id={self.id}, site_id={self.site_id})>"


class ScanPage(Base):
    __tablename__ = "scan_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[int] = mapped_column(
        ForeignKey("scans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    url_key: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    status: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deterministic: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    ai_candidates: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    axe_incomplete: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tool_versions: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    unstable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    scan: Mapped[Scan] = relationship(back_populates="pages")
    occurrences: Mapped[list[IssueOccurrence]] = relationship(
        back_populates="page", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ScanPage(id={self.id}, url_key={self.url_key!r})>"


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    wcag: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    severity: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    source: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    dom_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)

    occurrences: Mapped[list[IssueOccurrence]] = relationship(
        back_populates="issue", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Issue(id={self.id}, rule_id={self.rule_id!r})>"


class IssueOccurrence(Base):
    __tablename__ = "issue_occurrences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(
        ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scan_page_id: Mapped[int] = mapped_column(
        ForeignKey("scan_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    selector: Mapped[str] = mapped_column(Text, nullable=False)
    element_key: Mapped[str] = mapped_column(Text, nullable=False)
    node_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)

    issue: Mapped[Issue] = relationship(back_populates="occurrences")
    page: Mapped[ScanPage] = relationship(back_populates="occurrences")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<IssueOccurrence(id={self.id}, issue_id={self.issue_id})>"
