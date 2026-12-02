"""Gating logic for AI judgment.

Deterministic rules should handle what they can. The model is only consulted
for genuinely ambiguous cases. This module implements the "on-ambiguous"
gating that keeps AI spend for genuine judgement.

For example, /alt/filename has alt text that is literally the file name
("IMG_2043.svg"). A regex can detect this, so it must never reach the model.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from accessvision.core.schema import AltContext

# Alt text that is just a file name (with or without extension) is regex-
# detectable and must never reach the model. This is the /alt/filename case.
_FILENAME_RE = re.compile(r"^[\w\-]+\.(svg|png|jpg|jpeg|gif|webp)$", re.IGNORECASE)


def is_filename_alt(alt: str) -> bool:
    """Return True if the alt text is just a file name."""
    if not alt:
        return False
    stem = PurePosixPath(alt).stem
    return bool(_FILENAME_RE.match(alt)) or bool(_FILENAME_RE.match(stem))


def is_generic_alt(alt: str) -> bool:
    """Return True if the alt text is a generic filler phrase."""
    generic = {
        "image",
        "picture",
        "photo",
        "graphic",
        "placeholder",
        "image1",
        "image2",
        "img",
        "photo1",
        "photo2",
    }
    return alt.strip().lower() in generic


def should_gate(context: AltContext) -> str | None:
    """Return a reason string if the candidate should be gated (not sent to the model), or None.

    Gated candidates are handled by deterministic rules instead. The model is
    reserved for cases where genuine contextual judgement is required.
    """
    alt = context.alt or ""

    # No alt at all on an image is axe's job.
    if alt == "" and context.role == "img":
        return "missing_alt_axe"

    # Empty alt on a purely decorative image is correctly handled by
    # deterministic rules.
    if alt == "" and context.role == "presentation":
        return "empty_alt_decorative"

    # Alt text that is just a file name is regex-detectable (e.g. /alt/filename).
    if is_filename_alt(alt):
        return "filename_alt"

    # Generic alt text is regex-detectable.
    if is_generic_alt(alt):
        return "generic_alt"

    return None
