"""View models returned by the ERP dashboard API. Pure: no I/O, no clock.

Money and quantities are `Decimal` in Python and plain decimal strings in JSON
(never exponent notation). Field names match the CSV columns in `export.py`.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, PlainSerializer

from apps.receipt_checker.erp.ledger import LedgerLine, ledger_lines, ledger_totals
from apps.receipt_checker.erp.products import (
    Chart,
    ChartPoint,
    MovementPoint,
    ProductRow,
    chart_geometry,
    movement,
    product_rows,
    totals_by_currency,
)
from apps.receipt_checker.erp.rows import ReceiptRow, normalize_name

Source = Literal["real", "demo"]


def decimal_text(value: Decimal) -> str:
    """Plain decimal text, never exponent notation."""
    return format(value, "f")


Money = Annotated[
    Decimal, PlainSerializer(decimal_text, return_type=str, when_used="json")
]


class ReceiptRowView(BaseModel):
    record_id: str
    store: str
    date: datetime | None
    currency: str
    total: Money
    item_count: int
    audit_entries: int
    edits: int
    approved_at: datetime


class CurrencyTotal(BaseModel):
    currency: str
    total: Money  # sum of totals in this currency only
    records: int


class ProductRowView(BaseModel):
    key: str
    name: str
    currency: str
    average_price: Money
    last_price: Money
    total_quantity: Money
    purchases: int
    last_purchased: datetime


class MovementPointView(BaseModel):
    when: datetime
    estimated_when: bool
    quantity: Money
    unit_price: Money
    store: str
    record_id: str


class ChartPointView(BaseModel):
    x: int
    y: int
    when: datetime
    price: Money


class ChartView(BaseModel):
    width: int
    height: int
    points: list[ChartPointView]
    price_min: Money
    price_max: Money
    first_when: datetime
    last_when: datetime


class RecordsView(BaseModel):
    source: Source
    records: list[ReceiptRowView]  # newest approval first
    totals: list[CurrencyTotal]  # one entry per currency, sorted by code
    skipped: int  # Records whose claims could not be read
    truncated: bool  # more Records exist than the read limit


class ProductsView(BaseModel):
    source: Source
    products: list[ProductRowView]  # sorted by currency, then key
    skipped: int
    truncated: bool


class MovementView(BaseModel):
    source: Source
    name: str
    currency: str
    points: list[MovementPointView]  # oldest first
    chart: ChartView | None  # None when there are no points


class LedgerLineView(BaseModel):
    row: int
    record_id: str
    first_of_receipt: bool
    date: datetime
    date_estimated: bool
    store: str
    name: str
    quantity: Money
    unit_price: Money
    line_total: Money
    currency: str


class LedgerTotalView(BaseModel):
    currency: str
    line_total: Money
    receipts: int
    items: int


class LedgerView(BaseModel):
    source: Source
    lines: list[LedgerLineView]  # oldest receipt first
    totals: list[LedgerTotalView]  # one per currency, sorted by code
    products: list[ProductRowView]  # same rows as /api/erp/products
    skipped: int
    truncated: bool


def _row_view(row: ReceiptRow) -> ReceiptRowView:
    return ReceiptRowView(
        record_id=row.record_id,
        store=row.store,
        date=row.date,
        currency=row.currency,
        total=row.total,
        item_count=row.item_count,
        audit_entries=row.audit_entries,
        edits=row.edits,
        approved_at=row.approved_at,
    )


def _product_view(product: ProductRow) -> ProductRowView:
    return ProductRowView(**product.model_dump())


def _point_view(point: MovementPoint) -> MovementPointView:
    return MovementPointView(**point.model_dump())


def _chart_point_view(point: ChartPoint) -> ChartPointView:
    return ChartPointView(**point.model_dump())


def _chart_view(chart: Chart | None) -> ChartView | None:
    if chart is None:
        return None
    data = chart.model_dump(exclude={"points"})
    return ChartView(points=[_chart_point_view(p) for p in chart.points], **data)


def records_view(
    source: Source, rows: Sequence[ReceiptRow], skipped: int = 0, truncated: bool = False
) -> RecordsView:
    """Receipts newest approval first (record id breaks ties), with per-currency totals."""
    ordered = sorted(rows, key=lambda r: (r.approved_at, r.record_id), reverse=True)
    counts = Counter(row.currency for row in rows)
    totals = [
        CurrencyTotal(currency=currency, total=total, records=counts[currency])
        for currency, total in totals_by_currency(rows).items()
    ]
    return RecordsView(
        source=source,
        records=[_row_view(row) for row in ordered],
        totals=totals,
        skipped=skipped,
        truncated=truncated,
    )


def products_view(
    source: Source, rows: Sequence[ReceiptRow], skipped: int = 0, truncated: bool = False
) -> ProductsView:
    return ProductsView(
        source=source,
        products=[_product_view(p) for p in product_rows(rows)],
        skipped=skipped,
        truncated=truncated,
    )


def _ledger_line_view(line: LedgerLine) -> LedgerLineView:
    data = line.model_dump(exclude={"when", "estimated_when"})
    return LedgerLineView(date=line.when, date_estimated=line.estimated_when, **data)


def ledger_view(
    source: Source, rows: Sequence[ReceiptRow], skipped: int = 0, truncated: bool = False
) -> LedgerView:
    """Sheet rows, per-currency totals and the product summary for one source."""
    lines = ledger_lines(rows)
    return LedgerView(
        source=source,
        lines=[_ledger_line_view(line) for line in lines],
        totals=[LedgerTotalView(**t.model_dump()) for t in ledger_totals(lines)],
        products=products_view(source, rows).products,
        skipped=skipped,
        truncated=truncated,
    )


def movement_view(
    source: Source, rows: Sequence[ReceiptRow], name: str, currency: str
) -> MovementView:
    """Timeline and chart geometry for one product name in one currency."""
    points = movement(rows, normalize_name(name), currency)
    return MovementView(
        source=source,
        name=name,
        currency=currency,
        points=[_point_view(p) for p in points],
        chart=_chart_view(chart_geometry(points)),
    )
