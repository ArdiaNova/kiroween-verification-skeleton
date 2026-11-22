"""Tests for ERP product aggregation (products.py)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.products import (
    movement,
    product_rows,
    totals_by_currency,
)
from apps.receipt_checker.erp.rows import normalize_name, parse_records
from apps.receipt_checker.tests.erp_strategies import records
from core.models import Record

UTC = timezone.utc
SETTINGS = settings(max_examples=100, deadline=None)


def _record(
    rid: str,
    currency: str,
    prices: list[tuple[str, str]],
    date: datetime | None,
    approved: datetime = datetime(2026, 3, 1, tzinfo=UTC),
    total: str | None = None,
) -> Record:
    items = [
        {"name": n, "quantity": "1", "unit_price": p, "line_total": p} for n, p in prices
    ]
    subtotal = sum((Decimal(p) for _, p in prices), Decimal(0))
    claims = {
        "store": "Shop",
        "currency": currency,
        "date": date.isoformat() if date else None,
        "items": items,
        "subtotal": str(subtotal),
        "tax": None,
        "total": total or str(subtotal),
    }
    return Record(
        id=rid, pack="receipt_checker", owner="alice", claims=claims, findings=[],
        model="m", prompt_version="v1", approved_at=approved, audit=[],
    )


def _rows(*recs: Record):
    rows, skipped = parse_records(list(recs))
    assert skipped == 0
    return rows


# ---- example tests -------------------------------------------------------


def test_same_name_in_two_currencies_gives_two_rows() -> None:
    rows = _rows(
        _record("a", "IDR", [("Tea", "15000")], datetime(2026, 1, 1, tzinfo=UTC)),
        _record("b", "USD", [("tea", "2.50")], datetime(2026, 1, 2, tzinfo=UTC)),
    )
    products = product_rows(rows)
    assert [(p.key, p.currency) for p in products] == [("tea", "IDR"), ("tea", "USD")]


def test_average_rounds_to_minor_unit_per_currency() -> None:
    d1, d2 = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
    rows = _rows(
        _record("a", "IDR", [("Tea", "10000")], d1),
        _record("b", "IDR", [("Tea", "10001")], d2),
        _record("c", "USD", [("Tea", "1.00")], d1),
        _record("d", "USD", [("Tea", "1.01")], d2),
    )
    idr, usd = product_rows(rows)
    assert idr.average_price == Decimal("10001")  # 10000.5 rounds half up
    assert usd.average_price == Decimal("1.01")  # 1.005 rounds half up
    assert usd.average_price.as_tuple().exponent == -2
    assert idr.average_price.as_tuple().exponent == 0


def test_last_price_follows_latest_date_not_input_order() -> None:
    rows = _rows(
        _record("new", "IDR", [("Tea", "12000")], datetime(2026, 2, 1, tzinfo=UTC)),
        _record("old", "IDR", [("Tea", "9000")], datetime(2026, 1, 1, tzinfo=UTC)),
    )
    (product,) = product_rows(rows)
    assert product.last_price == Decimal("12000")
    assert product.last_purchased == datetime(2026, 2, 1, tzinfo=UTC)
    assert product.purchases == 2


def test_line_without_date_uses_approved_at_and_is_estimated() -> None:
    approved = datetime(2026, 3, 5, tzinfo=UTC)
    rows = _rows(_record("a", "IDR", [("Tea", "9000")], None, approved=approved))
    (product,) = product_rows(rows)
    assert product.last_purchased == approved
    (point,) = movement(rows, "tea", "IDR")
    assert point.when == approved and point.estimated_when is True


def test_movement_of_unknown_key_is_empty() -> None:
    rows = _rows(_record("a", "IDR", [("Tea", "9000")], datetime(2026, 1, 1, tzinfo=UTC)))
    assert movement(rows, "coffee", "IDR") == []
    assert movement(rows, "tea", "USD") == []


def test_totals_are_per_currency() -> None:
    d = datetime(2026, 1, 1, tzinfo=UTC)
    rows = _rows(
        _record("a", "IDR", [("Tea", "9000")], d),
        _record("b", "IDR", [("Tea", "1000")], d),
        _record("c", "USD", [("Tea", "2.50")], d),
    )
    assert totals_by_currency(rows) == {"IDR": Decimal("10000"), "USD": Decimal("2.50")}


# ---- property tests ------------------------------------------------------

record_lists = st.lists(records(), max_size=6)


def _rows_from(recs: list[Record]):
    rows, _ = parse_records(recs)
    return rows


@SETTINGS
@given(record_lists)
def test_property_totals_are_per_currency_only(recs: list[Record]) -> None:
    """Feature: erp-dashboard, Property 4: Totals are per currency only.

    **Validates: Requirements 2.4, 2.5, 10.3**
    """
    rows = _rows_from(recs)
    totals = totals_by_currency(rows)
    assert set(totals) == {r.currency for r in rows}
    assert list(totals) == sorted(totals)
    for currency, total in totals.items():
        expected = sum((r.total for r in rows if r.currency == currency), Decimal(0))
        assert total == expected
        assert isinstance(total, Decimal)


@SETTINGS
@given(record_lists)
def test_property_product_aggregation_is_exact_and_per_currency(recs: list[Record]) -> None:
    """Feature: erp-dashboard, Property 6: Product aggregation is exact and per currency.

    **Validates: Requirements 3.1, 3.3, 3.4, 3.5, 3.8, 3.9, 10.1**
    """
    rows = _rows_from(recs)
    lines = [line for row in rows for line in row.lines]
    products = product_rows(rows)
    assert sum(p.purchases for p in products) == len(lines)
    assert len({(p.key, p.currency) for p in products}) == len(products)
    for p in products:
        group = [x for x in lines if x.key == p.key and x.currency == p.currency]
        assert p.purchases == len(group)
        assert p.total_quantity == sum((x.quantity for x in group), Decimal(0))
        latest = max(x.when for x in group)
        assert p.last_purchased == latest
        assert p.last_price in {x.unit_price for x in group if x.when == latest}
        digits = 0 if p.currency == "IDR" else 2
        exp = Decimal(1).scaleb(-digits)
        mean = sum((x.unit_price for x in group), Decimal(0)) / len(group)
        assert abs(p.average_price - mean) <= exp / 2
        assert p.average_price == p.average_price.quantize(exp)
        prices = [x.unit_price for x in group]
        assert min(prices) <= p.average_price <= max(prices)
        for value in (p.average_price, p.last_price, p.total_quantity):
            assert isinstance(value, Decimal)


@SETTINGS
@given(record_lists, st.randoms(use_true_random=False))
def test_property_aggregation_independent_of_input_order(recs: list[Record], rnd) -> None:
    """Feature: erp-dashboard, Property 7: Aggregation is independent of input order.

    **Validates: Requirements 3.7**
    """
    rows = _rows_from(recs)
    shuffled = list(rows)
    rnd.shuffle(shuffled)
    assert product_rows(shuffled) == product_rows(rows)
    assert totals_by_currency(shuffled) == totals_by_currency(rows)
    for line in [x for row in rows for x in row.lines][:3]:
        assert movement(shuffled, line.key, line.currency) == movement(
            rows, line.key, line.currency
        )


@SETTINGS
@given(record_lists, st.sampled_from(["IDR", "USD"]))
def test_property_movement_is_complete_and_ordered(recs: list[Record], currency: str) -> None:
    """Feature: erp-dashboard, Property 8: Movement is complete and ordered.

    **Validates: Requirements 4.1, 3.6**
    """
    rows = _rows_from(recs)
    keys = {line.key for row in rows for line in row.lines} | {normalize_name("zzz-none")}
    for key in keys:
        expected = [
            line for row in rows for line in row.lines
            if line.key == key and line.currency == currency
        ]
        points = movement(rows, key, currency)
        assert len(points) == len(expected)
        assert [p.when for p in points] == sorted(p.when for p in points)
        assert sorted(p.record_id for p in points) == sorted(x.record_id for x in expected)
        by_record = {row.record_id: row for row in rows}
        for p in points:
            row = by_record[p.record_id]
            if row.date is None:
                assert p.estimated_when is True and p.when == row.approved_at
            else:
                assert p.estimated_when is False and p.when == row.date
