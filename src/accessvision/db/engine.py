"""Engine factories.

Two drivers on purpose: the scanner is async (it sits beside Playwright's
async API), the web layer is sync (Streamlit's rerun model prefers it).
Both point at the same database and share SQL in `queries.py` once that lands.
"""

from __future__ import annotations

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from accessvision.config import Settings, get_settings


def sync_engine(settings: Settings | None = None) -> Engine:
    s = settings or get_settings()
    return create_engine(s.sync_database_url, pool_pre_ping=True, future=True)


def async_engine(settings: Settings | None = None) -> AsyncEngine:
    s = settings or get_settings()
    return create_async_engine(s.async_database_url, pool_pre_ping=True, future=True)


def ping(settings: Settings | None = None, timeout_s: int = 2) -> tuple[bool, str]:
    """Cheap reachability probe. Returns (ok, detail). Never raises."""
    s = settings or get_settings()
    engine: Engine | None = None
    try:
        engine = create_engine(
            s.sync_database_url,
            pool_pre_ping=True,
            connect_args={"connect_timeout": timeout_s},
        )
        with engine.connect() as conn:
            version = conn.execute(text("select version()")).scalar_one()
        # e.g. "PostgreSQL 16.4 (Debian ...)" -> "PostgreSQL 16.4"
        short = " ".join(str(version).split()[:2])
        return True, short
    except Exception as exc:
        first = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        return False, first[:120]
    finally:
        if engine is not None:
            engine.dispose()
