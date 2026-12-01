"""C01: the fixture site is labelled, reachable, and internally consistent."""

from __future__ import annotations

import threading
import urllib.error
import urllib.request
from collections.abc import Iterator

import pytest

from accessvision.fixtures.ground_truth import (
    file_to_route,
    find,
    load_ground_truth,
    parse_html,
    resolve_route,
    site_dir,
    stats,
    verify,
)
from accessvision.fixtures.site import make_server

pytestmark = pytest.mark.c01


# --------------------------------------------------------------------------
# Ground truth
# --------------------------------------------------------------------------


def test_ground_truth_loads() -> None:
    gt = load_ground_truth()
    assert gt.version == 1
    assert gt.routes, "no routes declared"
    assert all(case.purpose for case in gt.routes), "every route should say what it tests"


def test_ground_truth_verifies_clean() -> None:
    problems = verify(load_ground_truth())
    assert problems == [], "\n".join(f"{p.route} {p.kind}: {p.detail}" for p in problems)


def test_every_page_is_labelled() -> None:
    gt = load_ground_truth()
    on_disk = {file_to_route(site_dir(), path) for path in site_dir().rglob("*.html")}
    declared = {case.route for case in gt.routes}
    assert on_disk == declared


def test_detector_and_severity_spread() -> None:
    st = stats(load_ground_truth())
    assert st.faults == sum(st.by_detector.values())
    assert st.faults == sum(st.by_severity.values())
    # The corpus must exercise every detection strategy, otherwise the eval
    # cannot say anything about any of them.
    for detector in ("axe", "custom", "ai", "manual"):
        assert st.by_detector[detector] > 0, f"no {detector} faults"
    assert st.by_severity["critical"] > 0
    assert st.by_severity["serious"] > 0


def test_index_links_to_every_route() -> None:
    """The crawler discovers pages by following links, so the index must link them all."""
    gt = load_ground_truth()
    index = site_dir() / "index.html"
    elements = parse_html(index.read_text(encoding="utf-8"))
    hrefs = {
        element.attrs["href"]
        for element in elements
        if element.tag == "a" and element.attrs.get("href", "").startswith("/")
    }
    declared = {case.route for case in gt.routes if case.route != "/"}
    assert declared <= hrefs, f"not linked from the index: {sorted(declared - hrefs)}"


def test_controls_exist_on_their_pages() -> None:
    """A control selector that matches nothing would silently weaken every precision number."""
    gt = load_ground_truth()
    for case in gt.routes:
        page = resolve_route(site_dir(), case.route)
        assert page is not None
        elements = parse_html(page.read_text(encoding="utf-8"))
        for control in case.controls:
            assert find(elements, control.selector), f"{case.route}: {control.selector}"


# --------------------------------------------------------------------------
# Route resolution
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("/", "index.html"),
        ("/alt/missing", "alt/missing.html"),
        ("/alt/missing.html", "alt/missing.html"),
        ("/assets/site.css", "assets/site.css"),
        ("/img/team-photo.svg", "img/team-photo.svg"),
    ],
)
def test_resolve_route(url: str, expected: str) -> None:
    target = resolve_route(site_dir(), url)
    assert target is not None
    assert target.relative_to(site_dir().resolve()).as_posix() == expected


@pytest.mark.parametrize(
    "url", ["/nope", "/alt", "/../pyproject.toml", "/%2e%2e/%2e%2e/pyproject.toml"]
)
def test_resolve_route_rejects_unknown_and_traversal(url: str) -> None:
    assert resolve_route(site_dir(), url) is None


# --------------------------------------------------------------------------
# The server
# --------------------------------------------------------------------------


@pytest.fixture()
def server_url() -> Iterator[str]:
    server = make_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _get(url: str) -> tuple[int, str, str]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.headers.get_content_type(), response.read().decode("utf-8")


def test_server_serves_index_and_extensionless_route(server_url: str) -> None:
    status, content_type, body = _get(server_url + "/")
    assert status == 200
    assert content_type == "text/html"
    assert "Accessibility fixture site" in body

    status, _, body = _get(server_url + "/alt/missing")
    assert status == 200
    assert "Image with no alt attribute" in body

    status, _, body = _get(server_url + "/alt/missing.html")
    assert status == 200
    assert "Image with no alt attribute" in body


def test_server_serves_assets_with_correct_types(server_url: str) -> None:
    status, content_type, _ = _get(server_url + "/assets/site.css")
    assert status == 200
    assert content_type == "text/css"

    status, content_type, _ = _get(server_url + "/img/team-photo.svg")
    assert status == 200
    assert content_type == "image/svg+xml"


def test_server_404s_unknown_routes_and_traversal(server_url: str) -> None:
    for path in ("/does-not-exist", "/../pyproject.toml", "/%2e%2e/pyproject.toml"):
        with pytest.raises(urllib.error.HTTPError) as error:
            _get(server_url + path)
        assert error.value.code == 404


def test_declared_base_url_matches_the_default_port() -> None:
    assert load_ground_truth().base_url == "http://localhost:4321"
