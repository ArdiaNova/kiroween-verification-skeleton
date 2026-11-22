"""Aggregate receipt lines into products and price movement. Pure: no I/O, no clock."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import ROUND_HALF_UP, Context, Decimal

from pydantic import BaseModel

from apps.receipt_checker.erp.rows import LineRow, ReceiptRow
from apps.receipt_checker.rules import MINOR_UNIT_DIGITS

# Wide enough that sums of Decimal prices and quantities are exact.
_CTX = Context(prec=60, rounding=ROUND_HALF_UP)


class ProductRow(BaseModel):
    key: str
    name: str  # name as printed on the latest purchase
    currency: str
    average_price: Decimal  # mean of unit prices, rounded to the currency minor unit
    last_price: Decimal
    total_quantity: Decimal
    purchases: int
    last_purchased: datetime


class MovementPoint(BaseModel):
    when: datetime
    estimated_when: bool
    quantity: Decimal
    unit_price: Decimal
    store: str
    record_id: str


def _order(line: LineRow) -> tuple[datetime, str, Decimal, Decimal, str]:
    """Total order on lines, so results never depend on input order."""
    return (line.when, line.record_id, line.unit_price, line.quantity, line.name)


def exact_sum(values: Sequence[Decimal]) -> Decimal:
    total = Decimal(0)
    for value in values:
        total = _CTX.add(total, value)
    return total


def _average(prices: Sequence[Decimal], currency: str) -> Decimal:
    mean = _CTX.divide(exact_sum(prices), Decimal(len(prices)))
    exp = Decimal(1).scaleb(-MINOR_UNIT_DIGITS[currency])
    return mean.quantize(exp, rounding=ROUND_HALF_UP, context=_CTX)


def _product(key: str, currency: str, lines: Sequence[LineRow]) -> ProductRow:
    ordered = sorted(lines, key=_order)
    latest = ordered[-1]
    return ProductRow(
        key=key,
        name=latest.name,
        currency=currency,
        average_price=_average([line.unit_price for line in ordered], currency),
        last_price=latest.unit_price,
        total_quantity=exact_sum([line.quantity for line in ordered]),
        purchases=len(ordered),
        last_purchased=latest.when,
    )


def product_rows(rows: Sequence[ReceiptRow]) -> list[ProductRow]:
    """One row per (product key, currency), sorted by currency then key."""
    groups: dict[tuple[str, str], list[LineRow]] = defaultdict(list)
    for row in rows:
        for line in row.lines:
            groups[(line.key, line.currency)].append(line)
    products = [_product(key, currency, lines) for (key, currency), lines in groups.items()]
    return sorted(products, key=lambda p: (p.currency, p.key))


def movement(rows: Sequence[ReceiptRow], key: str, currency: str) -> list[MovementPoint]:
    """Every line of one product in one currency, oldest first."""
    lines = [
        line
        for row in rows
        for line in row.lines
        if line.key == key and line.currency == currency
    ]
    return [
        MovementPoint(
            when=line.when,
            estimated_when=line.estimated_when,
            quantity=line.quantity,
            unit_price=line.unit_price,
            store=line.store,
            record_id=line.record_id,
        )
        for line in sorted(lines, key=_order)
    ]


def totals_by_currency(rows: Sequence[ReceiptRow]) -> dict[str, Decimal]:
    """Sum of receipt totals per currency, keys sorted. Currencies are never mixed."""
    sums: dict[str, list[Decimal]] = defaultdict(list)
    for row in rows:
        sums[row.currency].append(row.total)
    return {currency: exact_sum(sums[currency]) for currency in sorted(sums)}


CHART_PADDING = 24  # room for the dots; the page draws the labels as text


class ChartPoint(BaseModel):
    x: int  # inside the viewBox
    y: int
    when: datetime
    price: Decimal


class Chart(BaseModel):
    width: int
    height: int
    points: list[ChartPoint]
    price_min: Decimal
    price_max: Decimal
    first_when: datetime
    last_when: datetime


def _micros(delta: object) -> int:
    """Exact integer microseconds of a timedelta, with no float."""
    return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds  # type: ignore[attr-defined]


def _scale(part: int | Decimal, whole: int | Decimal, span: int) -> int:
    """pad-free offset in [0, span] for part/whole, rounded half up. Centre when whole is 0."""
    if whole == 0:
        return int(_CTX.divide(Decimal(span), Decimal(2)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    ratio = _CTX.divide(Decimal(part) * Decimal(span), Decimal(whole))
    return int(ratio.quantize(Decimal(1), rounding=ROUND_HALF_UP, context=_CTX))


def chart_geometry(
    points: Sequence[MovementPoint], width: int = 320, height: int = 160
) -> Chart | None:
    """Integer SVG coordinates for a price timeline, or None when there are no points.

    x grows with time, y shrinks as price rises. Equal dates give the centre x,
    equal prices give the centre y.
    """
    if not points:
        return None
    pad = CHART_PADDING
    if width <= 2 * pad or height <= 2 * pad:
        raise ValueError("width and height must be larger than twice the padding")
    t0 = min(p.when for p in points)
    t1 = max(p.when for p in points)
    lo = min(p.unit_price for p in points)
    hi = max(p.unit_price for p in points)
    span_t = _micros(t1 - t0)
    span_p = hi - lo
    inner_w, inner_h = width - 2 * pad, height - 2 * pad
    chart_points = [
        ChartPoint(
            x=pad + _scale(_micros(p.when - t0), span_t, inner_w),
            y=height - pad - _scale(p.unit_price - lo, span_p, inner_h),
            when=p.when,
            price=p.unit_price,
        )
        for p in points
    ]
    return Chart(
        width=width,
        height=height,
        points=chart_points,
        price_min=lo,
        price_max=hi,
        first_when=t0,
        last_when=t1,
    )
