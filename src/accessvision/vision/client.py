"""Vision model client for AI-powered alt-text judgment.

Supports two providers:

- ``gemini`` - calls the Gemini API via urllib (no extra dependencies).
- ``fake`` - deterministic mock for testing and CI (no API key required).

All AI output is typed as ``JudgeResult`` and kept structurally separate from
deterministic findings. The model never writes directly to the scan artefact;
the caller decides where to store the result.
"""

from __future__ import annotations

import base64
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Literal

from accessvision.core.schema import AltContext

Provider = Literal["gemini", "fake"]

# Gemini accepts raster images inline. Element crops are always PNG, but the
# CLI's judge-alt command can be pointed at any of these.
_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".heic": "image/heic",
    ".heif": "image/heif",
}

# Inline data is base64-inflated; keep well under Gemini's request limit.
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def load_image_part(image_path: str | Path | None) -> dict | None:
    """Return a Gemini ``inline_data`` part for an image, or None.

    Missing files, unsupported suffixes, and oversized images all yield None
    so the caller can fall back to text-only judgement instead of failing.
    """
    if not image_path:
        return None
    path = Path(image_path)
    try:
        if not path.is_file():
            return None
        mime = _MIME_BY_SUFFIX.get(path.suffix.lower())
        if mime is None:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    return {
        "inline_data": {
            "mime_type": mime,
            "data": base64.b64encode(data).decode("ascii"),
        }
    }


class JudgeResult:
    """Result of a single alt-text judgment."""

    def __init__(
        self,
        *,
        verdict: str,
        confidence: float,
        reasoning: str,
        model: str,
        attempts: int = 1,
        cost_usd: float = 0.0,
    ) -> None:
        self.verdict = verdict  # "pass" | "fail" | "uncertain"
        self.confidence = confidence
        self.reasoning = reasoning
        self.model = model
        self.attempts = attempts
        self.cost_usd = cost_usd

    def to_finding(
        self,
        *,
        check: str,
        selector: str,
        element_key: str,
        wcag: list[str],
        severity,
    ) -> dict:
        """Convert to a plain finding dict for AiFinding construction."""
        return {
            "source": "ai",
            "check": check,
            "selector": selector,
            "element_key": element_key,
            "wcag": wcag,
            "severity": severity.value,
            "title": f"AI judgement: {self.reasoning[:80]}",
            "confidence": self.confidence,
            "reasoning": self.reasoning,
            "model": self.model,
            "attempts": self.attempts,
            "raw": {"verdict": self.verdict},
        }


class VisionClient:
    def __init__(
        self,
        provider: Provider = "gemini",
        api_key: str = "",
        model: str = "gemini-2.5-flash",
    ) -> None:
        self.provider = provider
        self.api_key = api_key
        self.model = model

    async def judge_alt(
        self,
        image_path: str | Path,
        alt: str,
        context: AltContext,
    ) -> JudgeResult:
        """Judge whether `alt` is appropriate for the image at `image_path`.

        Returns a ``JudgeResult``. Never raises on provider errors — returns
        an ``uncertain`` result instead so the caller can decide what to do.
        """
        if self.provider == "fake":
            return self._judge_fake(image_path, alt, context)
        return await self._judge_gemini(image_path, alt, context)

    # ------------------------------------------------------------------
    # Fake provider (deterministic, no API key)
    # ------------------------------------------------------------------

    def _judge_fake(
        self,
        image_path: str | Path,
        alt: str,
        context: AltContext,
    ) -> JudgeResult:
        # Empty alt on a decorative image is correctly handled by rules.
        if not alt and context.role in ("presentation", ""):
            return JudgeResult(
                verdict="pass",
                confidence=0.95,
                reasoning="Empty alt on decorative image is correct.",
                model="fake",
                attempts=1,
                cost_usd=0.0,
            )

        # Empty alt on a non-decorative image is a clear fail.
        if not alt:
            return JudgeResult(
                verdict="fail",
                confidence=0.95,
                reasoning="Image has no alt text and is not marked decorative.",
                model="fake",
                attempts=1,
                cost_usd=0.0,
            )

        # Alt text that matches the file name is a clear fail.
        from accessvision.vision.gate import is_filename_alt

        if is_filename_alt(alt):
            return JudgeResult(
                verdict="fail",
                confidence=0.95,
                reasoning=f"Alt text '{alt}' is just the file name.",
                model="fake",
                attempts=1,
                cost_usd=0.0,
            )

        # Generic alt text is a clear fail.
        from accessvision.vision.gate import is_generic_alt

        if is_generic_alt(alt):
            return JudgeResult(
                verdict="fail",
                confidence=0.9,
                reasoning=f"Alt text '{alt}' is a generic filler phrase.",
                model="fake",
                attempts=1,
                cost_usd=0.0,
            )

        # Descriptive alt text (more than one word, not generic) is a pass.
        words = alt.split()
        if len(words) >= 2 and not is_generic_alt(alt):
            return JudgeResult(
                verdict="pass",
                confidence=0.85,
                reasoning=f"Alt text '{alt}' describes image content.",
                model="fake",
                attempts=1,
                cost_usd=0.0,
            )

        # Short or ambiguous alt → uncertain.
        return JudgeResult(
            verdict="uncertain",
            confidence=0.5,
            reasoning=f"Alt text '{alt}' is ambiguous; needs human review.",
            model="fake",
            attempts=1,
            cost_usd=0.0,
        )

    # ------------------------------------------------------------------
    # Gemini provider
    # ------------------------------------------------------------------

    async def _judge_gemini(
        self,
        image_path: str | Path,
        alt: str,
        context: AltContext,
    ) -> JudgeResult:
        """Call the Gemini API to judge alt text."""
        if not self.api_key:
            return JudgeResult(
                verdict="uncertain",
                confidence=0.0,
                reasoning="GEMINI_API_KEY not set; cannot call model.",
                model=self.model,
                attempts=0,
                cost_usd=0.0,
            )

        image_part = load_image_part(image_path)
        prompt = self._build_prompt(
            image_path,
            alt,
            context,
            has_image=image_part is not None,
        )

        try:
            response = await self._call_gemini_api(prompt, image_part=image_part)
            return self._parse_gemini_response(response)
        except Exception as exc:
            return JudgeResult(
                verdict="uncertain",
                confidence=0.0,
                reasoning=f"Gemini API error: {type(exc).__name__}: {exc}",
                model=self.model,
                attempts=0,
                cost_usd=0.0,
            )

    def _build_prompt(
        self,
        image_path: str | Path,
        alt: str,
        context: AltContext,
        *,
        has_image: bool = False,
    ) -> str:
        """Build the judgment prompt for the Gemini API."""
        lines = [
            "You are an accessibility auditor judging image alt text for WCAG 2.2 compliance.",
            "",
            "Task: Decide whether the existing alt text is appropriate for the image.",
            "",
            f"Image path: {image_path}",
            f"Existing alt text: {alt!r}",
            "",
        ]
        if has_image:
            lines.extend(
                [
                    "An image crop of the element is attached. Base your judgement on",
                    "what you can actually see in it, not just on the filename.",
                    "",
                ]
            )
        lines.extend(
            [
                "Context (assembled from the DOM):",
                f"  - in_link: {context.in_link}",
                f"  - link_text: {context.link_text!r}",
                f"  - caption: {context.caption!r}",
                f"  - surrounding_text: {context.surrounding_text!r}",
                f"  - filename: {context.filename!r}",
                f"  - role: {context.role!r}",
                f"  - dimensions: {context.width}x{context.height}",
                "",
                "Rules:",
                "  1. Alt text must convey the image's purpose and content.",
                "  2. Alt text must not be just a file name (e.g. 'IMG_2043.svg').",
                "  3. Alt text must not be generic filler (e.g. 'image', 'photo').",
                "  4. Decorative images may have empty alt (alt='').",
                "  5. If the image is a link, the alt should describe the link destination.",
                "",
                "Respond with JSON only:",
                '  {"verdict": "pass" | "fail" | "uncertain",',
                '   "confidence": 0.0-1.0, "reasoning": "string"}',
                "",
                "Keep reasoning to one or two sentences (under 40 words).",
            ]
        )
        return "\n".join(lines)

    def _build_request_body(self, prompt: str, image_part: dict | None = None) -> bytes:
        """Build the JSON request body sent to ``generateContent``."""
        parts: list[dict] = [{"text": prompt}]
        if image_part is not None:
            parts.append(image_part)
        return json.dumps(
            {
                "contents": [{"parts": parts}],
                "generationConfig": {
                    "temperature": 0.1,
                    "maxOutputTokens": 1024,
                    "responseMimeType": "application/json",
                },
            }
        ).encode("utf-8")

    # Free-tier Gemini is bursty: 429/503 are routine, not fatal. Bound the
    # total wait so a quota-exhausted run fails honestly instead of hanging.
    RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})
    MAX_HTTP_ATTEMPTS = 4
    MAX_RETRY_WAIT_SECONDS = 20.0
    MAX_TOTAL_RETRY_WAIT_SECONDS = 45.0

    @staticmethod
    def _retry_after_seconds(exc: urllib.error.HTTPError) -> float | None:
        """Read the server's suggested delay, if it gave one."""
        headers = getattr(exc, "headers", None)
        if headers is not None:
            header = headers.get("Retry-After")
            if header:
                try:
                    return max(0.0, float(header))
                except ValueError:
                    pass
        try:
            body = exc.read().decode("utf-8", "replace")
            data = json.loads(body)
            for detail in data.get("error", {}).get("details", []):
                delay = detail.get("retryDelay")
                if isinstance(delay, str) and delay.endswith("s"):
                    return max(0.0, float(delay[:-1]))
        except Exception:
            return None
        return None

    async def _call_gemini_api(self, prompt: str, image_part: dict | None = None) -> str:
        """Make an HTTP request to the Gemini API and return the raw text."""
        import asyncio

        loop = asyncio.get_event_loop()

        def _sync_call() -> str:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.model}:generateContent?key={self.api_key}"
            )
            body = self._build_request_body(prompt, image_part)
            last_exc: Exception | None = None
            waited = 0.0
            for attempt in range(1, self.MAX_HTTP_ATTEMPTS + 1):
                suggested: float | None = None
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=300_000) as resp:
                        return resp.read().decode("utf-8")
                except urllib.error.HTTPError as exc:
                    if exc.code not in self.RETRYABLE_STATUS or attempt == self.MAX_HTTP_ATTEMPTS:
                        raise
                    last_exc = exc
                    suggested = self._retry_after_seconds(exc)
                except (urllib.error.URLError, TimeoutError) as exc:
                    if attempt == self.MAX_HTTP_ATTEMPTS:
                        raise
                    last_exc = exc
                    suggested = None
                # Prefer the server's Retry-After/retryDelay, else exponential
                # backoff. Both are capped, and the whole call has a wait
                # budget so a quota-exhausted run does not hang. Runs in the
                # executor thread, so blocking here is harmless.
                delay = suggested if suggested is not None else min(2**attempt, 20)
                delay = min(delay, self.MAX_RETRY_WAIT_SECONDS)
                remaining = self.MAX_TOTAL_RETRY_WAIT_SECONDS - waited
                if remaining <= 0:
                    assert last_exc is not None
                    raise last_exc
                delay = min(delay, remaining)
                time.sleep(delay)
                waited += delay
            assert last_exc is not None
            raise last_exc

        return await loop.run_in_executor(None, _sync_call)

    @staticmethod
    def _loads_lenient(text: str) -> dict:
        """Parse model JSON, tolerating code fences and truncated output.

        Gemini occasionally hits the token cap mid-string, leaving invalid
        JSON. In that case we salvage whatever fields are intact rather than
        throwing away an otherwise usable verdict.
        """
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        start = cleaned.find("{")
        if start == -1:
            raise ValueError("no JSON object in response")
        fragment = cleaned[start:]

        try:
            parsed = json.loads(fragment)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

        salvaged: dict[str, object] = {}
        verdict = re.search(r'"verdict"\s*:\s*"([^"]+)"', fragment)
        if verdict:
            salvaged["verdict"] = verdict.group(1)
        confidence = re.search(r'"confidence"\s*:\s*([0-9]*\.?[0-9]+)', fragment)
        if confidence:
            salvaged["confidence"] = float(confidence.group(1))
        reasoning = re.search(r'"reasoning"\s*:\s*"(.*)', fragment, re.DOTALL)
        if reasoning:
            value = reasoning.group(1).rstrip("\\").rstrip('"').rstrip()
            salvaged["reasoning"] = value
        if not salvaged:
            raise ValueError("no recoverable fields in truncated response")
        return salvaged

    def _parse_gemini_response(self, raw: str) -> JudgeResult:
        """Parse the Gemini API response into a JudgeResult."""
        try:
            data = json.loads(raw)
            # Gemini wraps the result in candidates[0].content.parts[0].text
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
            return JudgeResult(
                verdict="uncertain",
                confidence=0.0,
                reasoning=f"Unexpected Gemini response envelope: {exc}",
                model=self.model,
                attempts=1,
                cost_usd=0.0,
            )

        try:
            result = self._loads_lenient(text)
        except Exception as exc:
            return JudgeResult(
                verdict="uncertain",
                confidence=0.0,
                reasoning=f"Failed to parse Gemini response: {exc}",
                model=self.model,
                attempts=1,
                cost_usd=0.0,
            )

        verdict = str(result.get("verdict", "uncertain")).strip().lower()
        if verdict not in {"pass", "fail", "uncertain"}:
            verdict = "uncertain"
        try:
            confidence = float(result.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = min(max(confidence, 0.0), 1.0)

        return JudgeResult(
            verdict=verdict,
            confidence=confidence,
            reasoning=str(result.get("reasoning", "")),
            model=self.model,
            attempts=1,
            cost_usd=0.00125,  # flash-tier estimate per request
        )
