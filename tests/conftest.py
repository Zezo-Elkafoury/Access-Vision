from __future__ import annotations

from collections.abc import Iterator

import pytest

from accessvision.config import reset_settings


@pytest.fixture(autouse=True)
def _isolate_settings() -> Iterator[None]:
    """Never let one test's cached settings leak into another."""
    reset_settings()
    yield
    reset_settings()
