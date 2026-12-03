"""Request input handling for the web adapter: images and the visitor id.

Everything here checks data that comes from the client. Nothing here knows about a
domain. A rejected input raises WebError, which the app turns into a JSON error.
"""

from __future__ import annotations

import base64
import binascii
import re
import secrets

from starlette.requests import Request
from starlette.responses import Response

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # decoded size
MAX_TEXT_CHARS = 20_000
MAX_VISITOR_ID_CHARS = 100
_MAX_BASE64_CHARS = 4 * ((MAX_IMAGE_BYTES + 2) // 3)  # the longest valid base64 text for the limit
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"


class WebError(Exception):
    """An error the adapter reports as JSON: {"stage": ..., "message": ...}."""

    def __init__(self, status: int, stage: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.stage = stage
        self.message = message


def looks_like_image(data: bytes) -> bool:
    """True for PNG, JPEG, and WebP, judged by the first bytes only."""
    return data.startswith((_PNG, _JPEG)) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")


def decode_image(value: str) -> bytes:
    """Strict base64 to bytes. At most 5 MB decoded, and it must be a PNG, JPEG, or WebP."""
    too_large = WebError(422, "start", "The image is too large. The limit is 5 MB.")
    if len(value) > _MAX_BASE64_CHARS:
        raise too_large
    try:
        # strict: no whitespace or other characters, correct padding, nothing after the padding
        data = binascii.a2b_base64(value.encode("ascii"), strict_mode=True)
    except (binascii.Error, ValueError) as exc:  # ValueError covers text that is not ASCII
        raise WebError(422, "start", "image_base64 is not valid base64.") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise too_large
    # Python accepts extra padding after a complete group ("YWJj=") and stray trailing bits.
    # Only the canonical text of the bytes is accepted.
    if base64.b64encode(data).decode("ascii") != value:
        raise WebError(422, "start", "image_base64 is not valid base64.")
    if not looks_like_image(data):
        raise WebError(422, "start", "The image must be a PNG, JPEG, or WebP file.")
    return data


def visitor_id_from(request: Request, trusted_header: str | None) -> str:
    """The client IP, used as the visitor id.

    Forwarding headers are ignored unless trusted_header names one. Then the RIGHTMOST
    entry is used, because a client can write the entries to its left. A missing or empty
    header falls back to the socket address.
    """
    if trusted_header:
        entries = [part.strip() for part in ",".join(request.headers.getlist(trusted_header)).split(",")]
        entries = [entry for entry in entries if entry]
        if entries and len(entries[-1]) <= MAX_VISITOR_ID_CHARS:
            return entries[-1]
    return request.client.host if request.client else "unknown"


VISITOR_COOKIE = "visitor"
VISITOR_COOKIE_DAYS = 365
_TOKEN = re.compile(r"[A-Za-z0-9_-]{22}")  # secrets.token_urlsafe(16)


def browser_token(request: Request) -> str | None:
    """The anonymous id in this browser's cookie, or None when it has none (or a bad one)."""
    token = request.cookies.get(VISITOR_COOKIE)
    return token if token is not None and _TOKEN.fullmatch(token) else None


def owner_id(request: Request, trusted_header: str | None) -> str:
    """Who owns reviews and records: the browser's cookie id, or the client IP without one.

    The cookie is set when a page loads, so a browser always has one for its API calls.
    A client without cookies (curl, a script) is told apart by its IP, as before.
    """
    token = browser_token(request)
    return f"browser:{token}" if token else visitor_id_from(request, trusted_header)


def ensure_visitor_cookie(request: Request, response: Response) -> Response:
    """Give a browser without an id a new random one. HttpOnly, SameSite=Lax, Secure on HTTPS."""
    if browser_token(request) is None:
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        response.set_cookie(
            VISITOR_COOKIE, secrets.token_urlsafe(16), max_age=VISITOR_COOKIE_DAYS * 86400,
            httponly=True, samesite="lax", secure=secure, path="/",
        )
    return response
