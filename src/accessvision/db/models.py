"""ORM models.

Empty at C00. Filled in at C06 (sites, scans, pages, scan_pages, issues,
issue_occurrences) and extended at C09/C10 (ai_findings, vision_cache,
ai_usage, review threads).
"""

from __future__ import annotations

from accessvision.db.base import Base

__all__ = ["Base"]
