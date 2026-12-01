"""URL identity.

Two scans of the same page must produce the same ``url_key`` or diffing is
meaningless. Everything that does not change what is rendered is dropped:
fragments, tracking parameters, parameter order, a trailing slash, and the
default port.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "fbclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "ref",
        "ref_src",
        "ref_url",
        "source",
        "_ga",
    }
)

_DEFAULT_PORTS = {"http": 80, "https": 443}


def normalize_url(url: str) -> str:
    """Return the stable identity of a URL."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if host and port is not None and port != _DEFAULT_PORTS.get(scheme):
        netloc = f"{host}:{port}"
    elif host:
        netloc = host
    else:
        netloc = parts.netloc.lower()

    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"

    pairs = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in TRACKING_PARAMS and not key.lower().startswith("utm_")
    ]
    query = urlencode(sorted(pairs), doseq=True)

    return urlunsplit((scheme, netloc, path, query, ""))
