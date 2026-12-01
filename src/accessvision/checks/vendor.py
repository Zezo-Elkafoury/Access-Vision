"""Vendored third-party assets, pinned by SHA-256.

axe-core is the only JavaScript that ships with this project. There is no
Python port of it, and no Python library implements the accessible-name
algorithm correctly, so both are vendored deliberately, version-pinned, and
verified on load. Nothing here is fetched at runtime.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

VENDOR_DIR = Path(__file__).parent / "vendor"
CHECKSUMS_FILE = VENDOR_DIR / "CHECKSUMS.txt"


class VendorIntegrityError(RuntimeError):
    """A vendored asset does not match its recorded checksum."""


@dataclass(frozen=True)
class VendoredAsset:
    name: str
    sha256: str
    version: str
    source: str

    @property
    def path(self) -> Path:
        return VENDOR_DIR / self.name


def _parse_checksums() -> dict[str, VendoredAsset]:
    assets: dict[str, VendoredAsset] = {}
    for raw in CHECKSUMS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 4:
            raise ValueError(f"malformed checksum line: {raw!r}")
        name, sha, version, source = parts[0], parts[1], parts[2], parts[3]
        assets[name] = VendoredAsset(name=name, sha256=sha, version=version, source=source)
    return assets


def checksums() -> dict[str, VendoredAsset]:
    return _parse_checksums()


def asset(name: str) -> VendoredAsset:
    try:
        return _parse_checksums()[name]
    except KeyError as exc:
        raise KeyError(f"no vendored asset named {name!r}") from exc


def actual_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_all() -> list[str]:
    """Return a list of problems; empty means every asset matches its pin."""
    problems: list[str] = []
    for item in _parse_checksums().values():
        if not item.path.is_file():
            problems.append(f"{item.name}: missing")
            continue
        actual = actual_sha256(item.path)
        if actual != item.sha256:
            problems.append(
                f"{item.name}: checksum mismatch (expected {item.sha256[:12]}, got {actual[:12]})"
            )
    return problems


def load(name: str) -> str:
    """Read a vendored asset, verifying its checksum first."""
    item = asset(name)
    if not item.path.is_file():
        raise VendorIntegrityError(f"{item.name} is missing from {VENDOR_DIR}")
    actual = actual_sha256(item.path)
    if actual != item.sha256:
        raise VendorIntegrityError(
            f"{item.name} checksum mismatch: expected {item.sha256}, got {actual}. "
            "Do not continue with an unverified script."
        )
    return item.path.read_text(encoding="utf-8")
