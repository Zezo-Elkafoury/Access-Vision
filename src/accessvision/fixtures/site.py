"""Static server for the fixture site.

Extensionless routes are supported so the fixture URLs stay readable:
``/alt/missing`` serves ``fixtures/site/alt/missing.html``.
"""

from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from accessvision.fixtures.ground_truth import resolve_route, site_dir

__all__ = ["make_server", "serve_blocking", "site_dir"]


class _FixtureHandler(SimpleHTTPRequestHandler):
    """Serves the fixture tree; nothing else on disk is reachable."""

    # Explicit types: Windows reads the registry for some extensions and can
    # report text/plain for css, which would break the browser tests at C02.
    _EXPLICIT_TYPES: ClassVar[dict[str, str]] = {
        ".html": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".json": "application/json",
        ".svg": "image/svg+xml",
    }

    def guess_type(self, path: str) -> str:
        suffix = Path(path).suffix.lower()
        explicit = self._EXPLICIT_TYPES.get(suffix)
        return explicit if explicit is not None else super().guess_type(path)

    def translate_path(self, path: str) -> str:
        root = Path(self.directory or ".")
        target = resolve_route(root, path)
        # A missing path is mapped to a file that cannot exist, so the base
        # class produces its normal 404 rather than serving something else.
        return str(target) if target is not None else str(root / "__missing__")

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


def make_server(
    root: Path | None = None, host: str = "127.0.0.1", port: int = 4321
) -> ThreadingHTTPServer:
    site_root = (root or site_dir()).resolve()
    if not site_root.is_dir():
        raise FileNotFoundError(f"fixture site not found: {site_root}")
    handler = partial(_FixtureHandler, directory=str(site_root))
    return ThreadingHTTPServer((host, port), handler)


def serve_blocking(host: str = "127.0.0.1", port: int = 4321, root: Path | None = None) -> None:
    server = make_server(root, host, port)
    try:
        server.serve_forever()
    finally:
        server.shutdown()
        server.server_close()
