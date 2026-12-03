"""Web adapter: FastAPI routes over the four pipeline functions.

Routes parse the request, call one function from core.pipeline, and format the result.
They hold no pipeline logic.

Packs: only the names in the allowlist (env ENABLED_PACKS, default "receipt_checker") are
ever imported, once, at startup. A pack name in a URL is looked up in that allowlist and
never reaches importlib. A pack may ship apps/<name>/hints.py with build_hint(fields),
which turns the fixed request fields into the one-line model hint. The adapter never writes
hint text and never passes raw user text as a hint.

The page (GET /, /static/app.js, /static/style.css, /static/ledger.js, /static/ledger.css, /static/mascot/<state>.svg) is part of eleven fixed files served with a
strict content security policy. See pages.py.

The ERP dashboard (GET /erp, its two static files, and /api/erp/...) is a read-only view of
approved receipts, installed from erp.py only when receipt_checker is enabled. Every error
answer on an /api/erp path carries Cache-Control: no-store.

Live extraction needs a model client. With ctx=None, POST /{pack}/start answers 503.

Samples (GET /{pack}/samples, POST /{pack}/sample/{name}) need no model. They run through
their own PipelineContext: the same store, sessions and clock as the live one, but a no-op
limiter, so a sample click never uses a rate-limit slot. The review a sample creates is a
normal pending review owned by the visitor, and it expires after the normal TTL. With
ctx=None the samples use a private SQLite file in a temporary folder that is removed when
the app is discarded.

Visitor id: the anonymous id in the browser's "visitor" cookie (set when a page loads),
else the client IP. Rate limits always count the client IP. A forwarding header is used
only when trusted_proxy_header names it, and then its rightmost entry is used.

Errors are JSON, {"stage": ..., "message": ...}. A traceback or the text of an internal
exception is never returned. Unexpected errors answer 500 with a generic message and are
written to the server log.
"""

from __future__ import annotations

import importlib
import logging
import os
import re
import shutil
import tempfile
import weakref
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from http import HTTPStatus
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from adapters.web.erp import PRIVATE_HEADERS, install_erp
from adapters.web.pages import load_assets, page_response
from adapters.web.inputs import MAX_TEXT_CHARS, WebError, decode_image, ensure_visitor_cookie, owner_id, visitor_id_from
from adapters.web.replay import NoLimiter, ReplayClient, SampleData, load_samples, replay_sample
from core.clock import Clock, utc_now
from core.errors import StageError
from core.limits import Limits
from core.models import Record, Review
from core.pack import DomainPack, register
from core.pipeline import NOT_FOUND, PipelineContext, approve, edit, reject, start
from core.storage.sqlalchemy_store import SqlAlchemyStore

logger = logging.getLogger("adapters.web")

NOT_CONFIGURED = "Live extraction is not configured on this server."
SERVER_ERROR = "Something went wrong on the server."
CHECKS_FAILED = "The checks could not be completed."
DEFAULT_PACKS = "receipt_checker"
_PACK_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]{1,64}")

HintBuilder = Callable[[dict[str, Any]], "str | None"]


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS)
    image_base64: str | None = None
    currency: str | None = Field(default=None, max_length=16)


class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: dict[str, Any]


# ---- settings and pack loading -----------------------------------------------------


@dataclass(frozen=True)
class WebSettings:
    enabled_packs: tuple[str, ...]
    trusted_proxy_header: str | None


def parse_enabled_packs(raw: str | None) -> tuple[str, ...]:
    """The allowlist from ENABLED_PACKS (comma separated). Unset means the default."""
    names = [part.strip() for part in (DEFAULT_PACKS if raw is None else raw).split(",") if part.strip()]
    if not names:
        raise ValueError("ENABLED_PACKS must name at least one pack.")
    for name in names:
        if not _PACK_NAME.fullmatch(name):
            raise ValueError(f"ENABLED_PACKS has an invalid pack name: {name!r}.")
    return tuple(dict.fromkeys(names))


def _checked_names(names: Sequence[str]) -> tuple[str, ...]:
    """The allowlist without repeats. Every name is checked before any pack is imported."""
    if not names:
        raise ValueError("enabled_packs must name at least one pack.")
    for name in names:
        if not isinstance(name, str) or not _PACK_NAME.fullmatch(name):
            raise ValueError(f"Invalid pack name: {name!r}.")
    return tuple(dict.fromkeys(names))


def settings_from_env(environ: Mapping[str, str] | None = None) -> WebSettings:
    env = os.environ if environ is None else environ
    header = env.get("TRUSTED_PROXY_HEADER") or None
    if header is not None and not _HEADER_NAME.fullmatch(header):
        raise ValueError("TRUSTED_PROXY_HEADER must be a header name such as X-Forwarded-For.")
    return WebSettings(parse_enabled_packs(env.get("ENABLED_PACKS")), header)


@dataclass(frozen=True)
class LoadedPack:
    pack: DomainPack
    samples: dict[str, SampleData]
    build_hint: HintBuilder | None


def _load_hint_builder(name: str) -> HintBuilder | None:
    module_name = f"apps.{name}.hints"
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:  # the pack has no hints module, which is allowed
            return None
        raise
    return module.build_hint


def load_pack(name: str) -> LoadedPack:
    """Import and register one allowlisted pack. Called at startup only."""
    if not _PACK_NAME.fullmatch(name):
        raise ValueError(f"Invalid pack name: {name!r}.")
    try:
        module = importlib.import_module(f"apps.{name}.pack")
    except ImportError as exc:
        raise ValueError(f"Cannot load the pack {name!r} ({type(exc).__name__}).") from exc
    pack = getattr(module, "PACK", None)
    if not isinstance(pack, DomainPack) or pack.name != name:
        raise ValueError(f"The module for {name!r} must expose PACK with the same name.")
    register(pack)
    samples = load_samples(Path(module.__file__).parent / "samples", pack.schema)
    return LoadedPack(pack, samples, _load_hint_builder(name))


def _standalone_context(app: FastAPI, now: Clock) -> PipelineContext:
    """A context with its own SQLite file, for samples when there is no live context."""
    folder = tempfile.mkdtemp(prefix="web-samples-")
    weakref.finalize(app, shutil.rmtree, folder, True)
    store = SqlAlchemyStore(f"sqlite:///{Path(folder) / 'samples.db'}")
    return PipelineContext.build(store, ReplayClient(""), limits=Limits(), clock=now)


# ---- formatting and errors -----------------------------------------------------------


def review_view(review: Review) -> dict[str, Any]:
    return {
        "review_id": review.id,
        "pack": review.pack,
        "status": review.status.value,
        "model": review.extraction.model,
        "claims": review.claims,
        "findings": [finding.model_dump(mode="json") for finding in review.findings],
        "edits": [entry.model_dump(mode="json") for entry in review.edits],
    }


def record_view(record: Record) -> dict[str, Any]:
    return {
        "record_id": record.id,
        "pack": record.pack,
        "status": "approved",
        "approved_at": record.approved_at.isoformat(),
        "claims": record.claims,
        "findings": [finding.model_dump(mode="json") for finding in record.findings],
        "audit": [entry.model_dump(mode="json") for entry in record.audit],
    }


def _error(status: int, stage: str, message: str, request: Request | None = None) -> JSONResponse:
    """A JSON error. Answers on /api/erp paths are private, so they get the no-store headers."""
    private = request is not None and request.url.path.startswith("/api/erp")
    return JSONResponse(
        status_code=status,
        content={"stage": stage, "message": message},
        headers=PRIVATE_HEADERS if private else None,
    )


def _stage_error_response(error: StageError, request: Request | None = None) -> JSONResponse:
    if error.message == NOT_FOUND:
        return _error(404, error.stage, error.message, request)
    if error.stage == "limit":
        return _error(429, error.stage, error.message, request)
    if error.stage == "verify":  # a rule failed: the detail is internal, so keep it in the log
        logger.warning("A rule failed: %s", error.message)
        return _error(422, error.stage, CHECKS_FAILED, request)
    return _error(422, error.stage, error.message, request)


def _validation_message(error: RequestValidationError) -> str:
    parts = [f"{'.'.join(str(p) for p in e['loc'][1:]) or 'body'}: {e['msg']}" for e in error.errors()]
    return "The request is not valid. " + "; ".join(parts)[:500]


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(WebError)
    async def web_error(request: Request, exc: WebError) -> JSONResponse:
        return _error(exc.status, exc.stage, exc.message, request)

    @app.exception_handler(StageError)
    async def stage_error(request: Request, exc: StageError) -> JSONResponse:
        return _stage_error_response(exc, request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(422, "start", _validation_message(exc), request)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, "http", HTTPStatus(exc.status_code).phrase, request)

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unexpected error in %s %s", request.method, request.url.path, exc_info=exc)
        return _error(500, "server", SERVER_ERROR, request)


def _expire_old_reviews(ctx: PipelineContext) -> None:
    """Housekeeping. A failure here never fails the request."""
    try:
        ctx.sessions.expire()
    except Exception as exc:
        logger.warning("Could not remove expired reviews (%s).", type(exc).__name__)


# ---- the app ---------------------------------------------------------------------------


def create_app(
    ctx: PipelineContext | None,
    *,
    enabled_packs: Sequence[str],
    trusted_proxy_header: str | None = None,
    now: Clock = utc_now,
) -> FastAPI:
    """Build the app. ctx is the live context, or None when no model is configured.

    now is the clock for the sample context when ctx is None. With a ctx, the samples
    share its clock.
    """
    app = FastAPI(title="Verification Skeleton", docs_url=None, redoc_url=None, openapi_url=None)
    packs = {name: load_pack(name) for name in _checked_names(enabled_packs)}  # every name is checked first
    work = ctx if ctx is not None else _standalone_context(app, now)  # holds the reviews
    samples_ctx = replace(work, limiter=NoLimiter())
    assets = load_assets()
    _install_error_handlers(app)

    def pack_named(name: str) -> LoadedPack:
        loaded = packs.get(name)
        if loaded is None:
            raise WebError(404, "start", "Unknown pack.")
        return loaded

    def visitor(request: Request) -> str:
        """The owner of reviews and records: the browser's cookie id, else the client IP."""
        return owner_id(request, trusted_proxy_header)

    def client_ip(request: Request) -> str:
        """The rate-limit key. Clearing cookies does not reset it."""
        return visitor_id_from(request, trusted_proxy_header)

    def hint_for(loaded: LoadedPack, body: StartBody) -> str | None:
        fields = body.model_dump(exclude={"text", "image_base64"})
        if loaded.build_hint is None:
            if body.currency is not None:
                raise WebError(422, "start", "This pack does not take a currency.")
            return None
        try:
            return loaded.build_hint(fields)
        except ValueError as exc:
            raise WebError(422, "start", str(exc)[:200]) from exc

    @app.api_route("/", methods=["GET", "HEAD"])  # HEAD: link previews and uptime monitors
    def page(request: Request) -> Response:
        return ensure_visitor_cookie(request, page_response(assets, "/"))

    @app.get("/static/app.js")
    def page_script() -> Response:
        return page_response(assets, "/static/app.js")

    @app.get("/static/style.css")
    def page_style() -> Response:
        return page_response(assets, "/static/style.css")

    @app.get("/static/ledger.js")
    def ledger_script() -> Response:
        return page_response(assets, "/static/ledger.js")

    @app.get("/static/ledger.css")
    def ledger_style() -> Response:
        return page_response(assets, "/static/ledger.css")

    @app.get("/static/mascot/{state}.svg")
    def page_mascot(state: str) -> Response:
        path = f"/static/mascot/{state}.svg"
        if path not in assets:  # only the three fixed files exist
            raise WebError(404, "http", "Not Found")
        return page_response(assets, path)

    if "receipt_checker" in packs:  # before the /{pack}/... routes, so nothing shadows /api/erp
        install_erp(app, store=work.store, clock=work.clock, visitor=visitor, assets=assets)

    @app.api_route("/health", methods=["GET", "HEAD"])
    def health() -> dict[str, Any]:
        return {"status": "ok", "live_extraction": ctx is not None, "packs": list(packs)}

    @app.post("/review/{review_id}/edit")
    def edit_route(review_id: str, body: EditBody, request: Request) -> dict[str, Any]:
        return review_view(edit(work, review_id, body.changes, visitor_id=visitor(request)))

    @app.post("/review/{review_id}/approve")
    def approve_route(review_id: str, request: Request) -> dict[str, Any]:
        return record_view(approve(work, review_id, visitor_id=visitor(request)))

    @app.post("/review/{review_id}/reject")
    def reject_route(review_id: str, request: Request) -> dict[str, Any]:
        reject(work, review_id, visitor_id=visitor(request))
        return {"review_id": review_id, "status": "rejected"}

    @app.get("/{pack}/samples")
    def samples_route(pack: str) -> dict[str, Any]:
        loaded = pack_named(pack)
        return {"samples": [
            {"name": s.name, "text": s.text, "expected_rejection": s.expected_rejection}
            for s in loaded.samples.values()
        ]}

    @app.post("/{pack}/sample/{name}")
    def sample_route(pack: str, name: str, request: Request) -> dict[str, Any]:
        loaded = pack_named(pack)
        sample = loaded.samples.get(name)  # the name must be one of the listed names
        if sample is None:
            raise WebError(404, "start", "Unknown sample.")
        _expire_old_reviews(samples_ctx)
        return review_view(replay_sample(samples_ctx, loaded.pack, sample, visitor(request)))

    @app.post("/{pack}/start")
    def start_route(pack: str, body: StartBody, request: Request) -> dict[str, Any]:
        loaded = pack_named(pack)
        if ctx is None:
            raise WebError(503, "start", NOT_CONFIGURED)
        _expire_old_reviews(ctx)
        hint = hint_for(loaded, body)
        image = decode_image(body.image_base64) if body.image_base64 is not None else None
        review = start(ctx, pack, text=body.text, image=image, hint=hint, visitor_id=visitor(request),
                       limit_key=client_ip(request))
        return review_view(review)

    return app
