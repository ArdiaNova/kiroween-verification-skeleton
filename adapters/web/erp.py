"""ERP dashboard routes: a read-only view of approved receipts, plus the demo seed.

Every read takes its owner only from the visitor id of the request, never from the query
string or body, and reads through Storage.list, which filters by pack and owner in SQL.
`source=real` reads pack receipt_checker, `source=demo` reads receipt_checker_demo.
GET /api/erp/ledger returns the ledger sheet (one line per item, totals, products).
The only write is POST /api/erp/demo, which saves demo Records for the visitor.
Routes call erp package functions and the helpers below, and hold no logic of their own.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from adapters.web.inputs import WebError, ensure_visitor_cookie
from adapters.web.pages import SECURITY_HEADERS, Asset, page_response
from apps.receipt_checker.erp.audit import audit_view
from apps.receipt_checker.erp.demo import demo_records
from apps.receipt_checker.erp.export import (
    ledger_csv,
    ledger_json,
    products_csv,
    products_json,
    records_csv,
    records_json,
)
from apps.receipt_checker.erp.ledger import ledger_lines
from apps.receipt_checker.erp.products import product_rows
from apps.receipt_checker.erp.rows import DEMO_PACK, REAL_PACK, ReceiptRow, normalize_name, parse_records
from apps.receipt_checker.erp.views import ledger_view, movement_view, products_view, records_view
from core.clock import Clock
from core.models import Record
from core.storage.base import Storage

ERP_RECORD_LIMIT = 500
MAX_NAME_CHARS = 200
CURRENCIES = ("IDR", "USD")
PACKS = {"real": REAL_PACK, "demo": DEMO_PACK}
PRIVATE_HEADERS = {**SECURITY_HEADERS, "Cache-Control": "no-store"}
EXPORT_TYPES = {"json": "application/json", "csv": "text/csv; charset=utf-8"}
EXPORT_KINDS = ("records", "products", "ledger")


def pack_for(source: str) -> str:
    """The pack name for a source. Anything but real or demo is a 422."""
    pack = PACKS.get(source)
    if pack is None:
        raise WebError(422, "erp", "Unknown source.")
    return pack


def private_json(model: BaseModel, status: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status, content=model.model_dump(mode="json"), headers=PRIVATE_HEADERS)


def load_rows(store: Storage, source: str, owner: str) -> tuple[list[ReceiptRow], int, bool]:
    """Receipt rows of this owner and source: (rows, skipped, truncated)."""
    stored = store.list(pack_for(source), owner, ERP_RECORD_LIMIT + 1)
    rows, skipped = parse_records(stored[:ERP_RECORD_LIMIT])
    return rows, skipped, len(stored) > ERP_RECORD_LIMIT


def owned_record(store: Storage, record_id: str, source: str, owner: str) -> Record:
    """The Record, or the same 404 for a missing id, another owner or the other source."""
    not_found = WebError(404, "erp", "Record not found.")
    pack = pack_for(source)
    try:
        record = store.get(record_id)
    except KeyError:
        raise not_found from None
    if record.owner != owner or record.pack != pack:
        raise not_found
    return record


def seed_demo(store: Storage, owner: str, now: datetime) -> tuple[int, int]:
    """Save the demo Records this owner does not have yet. Returns (added, total)."""
    records = demo_records(owner, now)
    added = 0
    for record in records:
        try:
            store.get(record.id)
        except KeyError:
            store.save(record)
            added += 1
    return added, len(records)


def check_product(name: str, currency: str) -> str:
    """Validate the movement query and return the Product_Key."""
    if currency not in CURRENCIES:
        raise WebError(422, "erp", "Currency must be IDR or USD.")
    if not name.strip() or len(name) > MAX_NAME_CHARS:
        raise WebError(422, "erp", "Name must be 1 to 200 characters.")
    return normalize_name(name)


def export_body(
    kind: str, fmt: str, source: str, rows: Sequence[ReceiptRow], exported_at: datetime
) -> str:
    """The text of one export. Unknown kind or format is a 404."""
    if kind not in EXPORT_KINDS or fmt not in EXPORT_TYPES:
        raise WebError(404, "erp", "Not Found")
    if kind == "records":
        return records_csv(rows, source) if fmt == "csv" else records_json(rows, source, exported_at)
    if kind == "ledger":
        lines = ledger_lines(rows)
        return ledger_csv(lines, source) if fmt == "csv" else ledger_json(lines, source, exported_at)
    products = product_rows(rows)
    return products_csv(products, source) if fmt == "csv" else products_json(products, source, exported_at)


def install_erp(
    app: FastAPI,
    *,
    store: Storage,
    clock: Clock,
    visitor: Callable[[Request], str],
    assets: dict[str, Asset],
) -> None:
    """Add the dashboard page, its two static files and the /api/erp routes."""

    @app.api_route("/erp", methods=["GET", "HEAD"])
    def erp_page(request: Request) -> Response:
        return ensure_visitor_cookie(request, page_response(assets, "/erp"))

    @app.get("/static/erp.js")
    def erp_script() -> Response:
        return page_response(assets, "/static/erp.js")

    @app.get("/static/erp.css")
    def erp_style() -> Response:
        return page_response(assets, "/static/erp.css")

    @app.get("/api/erp/records")
    def records_route(request: Request, source: str = "real") -> Response:
        rows, skipped, truncated = load_rows(store, source, visitor(request))
        return private_json(records_view(source, rows, skipped, truncated))

    @app.get("/api/erp/products")
    def products_route(request: Request, source: str = "real") -> Response:
        rows, skipped, truncated = load_rows(store, source, visitor(request))
        return private_json(products_view(source, rows, skipped, truncated))

    @app.get("/api/erp/ledger")
    def ledger_route(request: Request, source: str = "real") -> Response:
        rows, skipped, truncated = load_rows(store, source, visitor(request))
        return private_json(ledger_view(source, rows, skipped, truncated))

    @app.get("/api/erp/movement")
    def movement_route(request: Request, name: str = "", currency: str = "", source: str = "real") -> Response:
        check_product(name, currency)
        rows, _, _ = load_rows(store, source, visitor(request))
        view = movement_view(source, rows, name, currency)
        if not view.points:
            raise WebError(404, "erp", "Product not found.")
        return private_json(view)

    @app.get("/api/erp/records/{record_id}/audit")
    def audit_route(record_id: str, request: Request, source: str = "real") -> Response:
        return private_json(audit_view(owned_record(store, record_id, source, visitor(request))))

    @app.get("/api/erp/export/{kind}.{fmt}")
    def export_route(kind: str, fmt: str, request: Request, source: str = "real") -> Response:
        rows, _, _ = load_rows(store, source, visitor(request))
        body = export_body(kind, fmt, source, rows, clock())
        headers = {**PRIVATE_HEADERS, "Content-Disposition": f'attachment; filename="erp-{kind}-{source}.{fmt}"'}
        return Response(content=body, media_type=EXPORT_TYPES[fmt], headers=headers)

    @app.post("/api/erp/demo")
    def demo_route(request: Request) -> Response:
        added, total = seed_demo(store, visitor(request), clock())
        content = {"source": "demo", "added": added, "total": total}
        return JSONResponse(content=content, headers=PRIVATE_HEADERS)

    @app.api_route("/api/erp/{rest:path}", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"])
    def fallback_route(rest: str, request: Request) -> Response:
        if request.method in ("GET", "HEAD"):  # an unknown path is a 404, a write attempt is a 405
            raise WebError(404, "erp", "Not Found")
        raise WebError(405, "erp", "Method Not Allowed")
