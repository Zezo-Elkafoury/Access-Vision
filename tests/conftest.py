from __future__ import annotations

import os
import threading
from collections.abc import Iterator

import pytest

from accessvision.config import reset_settings
from accessvision.fixtures.site import make_server


def pytest_configure(config: pytest.Config) -> None:
    """Make CLI help output plain and predictable.

    Typer's ``rich_utils`` forces terminal styling whenever ``GITHUB_ACTIONS``,
    ``FORCE_COLOR`` or ``PY_COLORS`` is set. In CI that injects ANSI escape
    sequences between ``--`` and the option name, so ``"--url" in output``
    fails even though the help text is correct. ``_TYPER_FORCE_DISABLE_TERMINAL``
    is Typer's documented escape hatch, and a wide ``TERMINAL_WIDTH`` stops
    Rich wrapping long option columns into ellipses. Both are read at import
    time, hence this hook (which runs before test modules are collected).
    """
    os.environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"
    os.environ["TERMINAL_WIDTH"] = "200"
    os.environ["NO_COLOR"] = "1"


@pytest.fixture(autouse=True)
def _plain_cli_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Belt and braces: pin Typer's console globals even if Typer was imported
    before ``pytest_configure`` ran (for example by a plugin)."""
    typer_rich = pytest.importorskip("typer.rich_utils")
    monkeypatch.setattr(typer_rich, "FORCE_TERMINAL", False, raising=False)
    monkeypatch.setattr(typer_rich, "MAX_WIDTH", 200, raising=False)


@pytest.fixture(autouse=True)
def _isolate_settings() -> Iterator[None]:
    """Never let one test's cached settings leak into another."""
    reset_settings()
    yield
    reset_settings()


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
