"""C14: element crops + inline image upload.

The judge used to be text-only: it saw the alt string, filename, and
dimensions, but never the image. These tests pin the two halves of the fix:

1. ``scan.page`` captures a PNG crop of every AI candidate element.
2. ``VisionClient`` attaches that crop to the Gemini request as ``inline_data``.
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from accessvision.core.schema import AltContext
from accessvision.scan.page import AuditOptions, audit_page
from accessvision.vision import client as client_mod
from accessvision.vision.client import VisionClient, load_image_part

pytestmark = pytest.mark.c14

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"not-a-real-image-but-nonempty"


def _ctx() -> AltContext:
    return AltContext(alt="A chart", filename="chart.svg", role="img", width=10, height=10)


# --------------------------------------------------------------------------
# load_image_part
# --------------------------------------------------------------------------


def test_load_image_part_encodes_png(tmp_path: Path) -> None:
    crop = tmp_path / "crop.png"
    crop.write_bytes(PNG_BYTES)

    part = load_image_part(crop)

    assert part is not None
    assert part["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(part["inline_data"]["data"]) == PNG_BYTES


@pytest.mark.parametrize("name", ["missing.png", "crop.svg", "crop.txt"])
def test_load_image_part_ignores_missing_or_unsupported(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    if name != "missing.png":
        path.write_bytes(PNG_BYTES)
    assert load_image_part(path) is None


def test_load_image_part_rejects_oversized(tmp_path: Path, monkeypatch) -> None:
    crop = tmp_path / "big.png"
    crop.write_bytes(PNG_BYTES)
    monkeypatch.setattr(client_mod, "MAX_IMAGE_BYTES", 4)
    assert load_image_part(crop) is None


def test_load_image_part_handles_none() -> None:
    assert load_image_part(None) is None


# --------------------------------------------------------------------------
# Request body
# --------------------------------------------------------------------------


def test_request_body_includes_inline_image(tmp_path: Path) -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    crop = tmp_path / "crop.png"
    crop.write_bytes(PNG_BYTES)

    body = json.loads(client._build_request_body("prompt", load_image_part(crop)))
    parts = body["contents"][0]["parts"]

    assert parts[0] == {"text": "prompt"}
    assert parts[1]["inline_data"]["mime_type"] == "image/png"
    assert base64.b64decode(parts[1]["inline_data"]["data"]) == PNG_BYTES


def test_request_body_without_image_is_text_only() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    body = json.loads(client._build_request_body("prompt"))
    assert body["contents"][0]["parts"] == [{"text": "prompt"}]


def test_prompt_tells_the_model_when_an_image_is_attached() -> None:
    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")

    with_image = client._build_prompt("crop.png", "alt", _ctx(), has_image=True)
    without_image = client._build_prompt("crop.png", "alt", _ctx(), has_image=False)

    assert "image crop" in with_image.lower()
    assert "image crop" not in without_image.lower()


# --------------------------------------------------------------------------
# Scan captures crops
# --------------------------------------------------------------------------


def test_scan_captures_crops_for_ai_candidates(server_url: str, tmp_path: Path) -> None:
    result = asyncio.run(
        audit_page(
            f"{server_url}/alt/adequate-control",
            AuditOptions(checks=("axe",), crop_dir=tmp_path),
        )
    )

    assert result.error is None
    assert result.ai_candidates, "expected at least one AI candidate"

    for candidate in result.ai_candidates:
        assert candidate.crop_path is not None
        crop = Path(candidate.crop_path)
        assert crop.is_file()
        assert crop.suffix == ".png"
        assert crop.stat().st_size > 0
        assert candidate.image_hash is not None
        assert len(candidate.image_hash) == 64


def test_scan_without_crop_dir_leaves_crop_path_empty(server_url: str) -> None:
    result = asyncio.run(
        audit_page(
            f"{server_url}/alt/adequate-control",
            AuditOptions(checks=("axe",)),
        )
    )

    assert result.error is None
    assert result.ai_candidates
    assert all(candidate.crop_path is None for candidate in result.ai_candidates)


# --------------------------------------------------------------------------
# Free-tier resilience
# --------------------------------------------------------------------------


def test_gemini_retries_on_429(monkeypatch) -> None:
    import urllib.error

    calls = {"n": 0}
    text = '{"verdict": "pass", "confidence": 0.9, "reasoning": "ok"}'
    payload = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode("utf-8")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return payload

    def fake_urlopen(request, timeout=0):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)
        return FakeResponse()

    monkeypatch.setattr(client_mod.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(client_mod.time, "sleep", lambda seconds: None)

    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    result = asyncio.run(client.judge_alt("", "alt", _ctx()))

    assert calls["n"] == 2
    assert result.verdict == "pass"
    assert result.confidence == pytest.approx(0.9)


def test_gemini_gives_up_after_repeated_429(monkeypatch) -> None:
    import urllib.error

    calls = {"n": 0}

    def always_429(request, timeout=0):
        calls["n"] += 1
        raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(client_mod.urllib.request, "urlopen", always_429)
    monkeypatch.setattr(client_mod.time, "sleep", lambda seconds: None)

    client = VisionClient(provider="gemini", api_key="k", model="gemini-3.5-flash")
    result = asyncio.run(client.judge_alt("", "alt", _ctx()))

    assert calls["n"] == client.MAX_HTTP_ATTEMPTS
    assert result.verdict == "uncertain"
    assert "429" in result.reasoning


def test_retry_after_seconds_reads_header() -> None:
    import urllib.error

    exc = urllib.error.HTTPError(
        "https://example.test", 429, "Too Many Requests", {"Retry-After": "7"}, None
    )
    assert VisionClient._retry_after_seconds(exc) == pytest.approx(7.0)


def test_retry_after_seconds_reads_gemini_body() -> None:
    import io
    import urllib.error

    body = io.BytesIO(json.dumps({"error": {"details": [{"retryDelay": "12s"}]}}).encode())
    exc = urllib.error.HTTPError("https://example.test", 429, "Too Many Requests", {}, body)
    assert VisionClient._retry_after_seconds(exc) == pytest.approx(12.0)


# --------------------------------------------------------------------------
# DOM context extraction
# --------------------------------------------------------------------------


def test_scan_captures_dom_context(tmp_path: Path) -> None:
    html = """<!doctype html>
    <html lang="en"><body>
      <figure>
        <img src="chart.png" alt="Sales by quarter">
        <figcaption>Quarterly sales, 2022</figcaption>
      </figure>
      <p>Open <a href="/search"><img src="search.png" alt="Search icon">the search page</a> now.</p>
    </body></html>"""
    page_file = tmp_path / "context.html"
    page_file.write_text(html, encoding="utf-8")

    result = asyncio.run(audit_page(page_file.as_uri(), AuditOptions(checks=())))

    assert result.error is None
    by_key = {candidate.element_key: candidate for candidate in result.ai_candidates}

    chart = by_key["img:chart.png"]
    assert chart.context["caption"] == "Quarterly sales, 2022"
    assert chart.context["in_link"] is False

    search = by_key["img:search.png"]
    assert search.context["in_link"] is True
    assert search.context["link_text"] == "the search page"
    assert "Open" in search.context["surrounding_text"]
