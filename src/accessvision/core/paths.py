"""Path helpers that work from a checkout and from an installed package."""

from __future__ import annotations

import os
from pathlib import Path


def project_root(start: Path | None = None) -> Path:
    """Locate the checkout root (the directory holding pyproject.toml)."""
    env = os.environ.get("ACCESSVISION_ROOT")
    if env:
        return Path(env).resolve()

    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "pyproject.toml").is_file() and (candidate / "src").is_dir():
            return candidate

    # Fallback for an editable install: src/accessvision/core/paths.py -> root
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "pyproject.toml").is_file() and (candidate / "src").is_dir():
            return candidate

    return here
