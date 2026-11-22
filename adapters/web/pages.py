"""The web page: eleven fixed files (two pages, three scripts, three style sheets, three mascot images) and their headers.

The files are read once at startup. A URL is only ever looked up in the fixed table
below, so no request can turn into a file path. The page has no inline script, no inline
style, and no third-party address, so the content security policy can block everything
else. That is also what stops a script smuggled in through model output.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from starlette.responses import Response

STATIC_DIR = Path(__file__).parent / "static"

CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data: blob:",  # blob: shows the photo the visitor picked
    "connect-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
])

SECURITY_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cache-Control": "no-cache",
}

# URL path -> (file in STATIC_DIR, media type)
FILES = {
    "/": ("index.html", "text/html"),
    "/static/app.js": ("app.js", "text/javascript"),
    "/static/style.css": ("style.css", "text/css"),
    "/static/ledger.js": ("ledger.js", "text/javascript"),
    "/static/ledger.css": ("ledger.css", "text/css"),
    "/erp": ("erp.html", "text/html"),
    "/static/erp.js": ("erp.js", "text/javascript"),
    "/static/erp.css": ("erp.css", "text/css"),
    "/static/mascot/idle.svg": ("mascot/idle.svg", "image/svg+xml"),
    "/static/mascot/success.svg": ("mascot/success.svg", "image/svg+xml"),
    "/static/mascot/alert.svg": ("mascot/alert.svg", "image/svg+xml"),
}


@dataclass(frozen=True)
class Asset:
    body: bytes
    media_type: str


def load_assets(directory: Path = STATIC_DIR) -> dict[str, Asset]:
    """Read every page file. A missing file stops startup."""
    return {path: Asset((directory / name).read_bytes(), media_type) for path, (name, media_type) in FILES.items()}


def page_response(assets: dict[str, Asset], path: str) -> Response:
    asset = assets[path]
    return Response(content=asset.body, media_type=asset.media_type, headers=SECURITY_HEADERS)
