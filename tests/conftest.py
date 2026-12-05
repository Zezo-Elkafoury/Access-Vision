from __future__ import annotations

import os
import threading
from collections.abc import Iterator

import pytest

from accessvision.config import reset_settings
from accessvision.fixtures.site import make_server


@pytest.fixture(autouse=True)
def _isolate_settings() -> Iterator[None]:
    """Never let one test's cached settings leak into another."""
    reset_settings()
    yield
    reset_settings()


@pytest.fixture(autouse=True)
def _no_rich_color() -> Iterator[None]:
    """Force Rich to emit plain text (no ANSI codes) so CLI help tests
    pass in CI where stdout is not a TTY."""
    old = os.environ.get("NO_COLOR")
    os.environ["NO_COLOR"] = "1"
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("NO_COLOR", None)
        else:
            os.environ["NO_COLOR"] = old


@pytest.fixture(scope="session")
def server_url() -> Iterator[str]:
    """The fixture site on a random port, shared by every test that needs a URL.

    Session-scoped because starting a server is cheap but doing it per test is
    not, and nothing in the suite mutates the fixture files.
    """
    server = make_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
