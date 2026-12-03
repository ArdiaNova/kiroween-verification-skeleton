"""The web page: twelve fixed files (two pages, three scripts, three style sheets, three mascot images, one preview image) and their headers.

The files are read once at startup. A URL is only ever looked up in the fixed table
below, so no request can turn into a file path. The page has no inline script, no inline
style, and no third-party address, so the content security policy can block everything
else. That is also what stops a script smuggled in through model output.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, Request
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

ERP_PATHS = frozenset({"/erp", "/static/erp.js", "/static/erp.css"})  # only with receipt_checker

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
    "/static/og.png": ("og.png", "image/png"),  # the link preview image (scripts/make_og_image.py)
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


PageHook = Callable[[Request, Response], Response]


def install_pages(app: FastAPI, assets: dict[str, Asset], paths: Iterable[str], on_html: PageHook) -> None:
    """One GET and HEAD route per fixed file. on_html runs for the HTML pages (it sets the cookie)."""
    for path in paths:
        app.add_api_route(path, _serve(assets, path, on_html), methods=["GET", "HEAD"], include_in_schema=False)


def _serve(assets: dict[str, Asset], path: str, on_html: PageHook) -> Callable[[Request], Response]:
    html = assets[path].media_type == "text/html"

    def serve(request: Request) -> Response:
        response = page_response(assets, path)
        return on_html(request, response) if html else response

    return serve
