"""Tests for the ERP view models (views.py)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.products import movement
from apps.receipt_checker.erp.rows import ReceiptRow, normalize_name, parse_records
from apps.receipt_checker.erp.views import (
    CurrencyTotal,
    decimal_text,
    movement_view,
    products_view,
    records_view,
)
from apps.receipt_checker.tests.erp_strategies import records

UTC = timezone.utc
SETTINGS = settings(max_examples=100, deadline=None)
PLAIN = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


def _row(rid: str, approved: datetime, total: str = "1000", currency: str = "IDR") -> ReceiptRow:
    return ReceiptRow(
        record_id=rid, store="S", currency=currency, date=None, total=Decimal(total),
        approved_at=approved, item_count=0, audit_entries=1, edits=0, lines=[],
    )


def test_empty_input_gives_empty_lists() -> None:
    assert records_view("real", []).model_dump(mode="json") == {
        "source": "real", "records": [], "totals": [], "skipped": 0, "truncated": False,
    }
    assert products_view("demo", []).products == []
    view = movement_view("real", [], "Tea", "IDR")
    assert view.points == [] and view.chart is None


def test_skipped_and_truncated_pass_through() -> None:
    assert records_view("real", [], skipped=3, truncated=True).skipped == 3
    assert records_view("real", [], skipped=3, truncated=True).truncated is True
    view = products_view("real", [], skipped=2, truncated=True)
    assert (view.skipped, view.truncated) == (2, True)


def test_exponent_decimals_serialize_plainly() -> None:
    row = _row("a", datetime(2026, 1, 1, tzinfo=UTC), total="1E+3")
    tiny = _row("b", datetime(2026, 1, 2, tzinfo=UTC), total="0.00000001")
    dumped = records_view("real", [row, tiny]).model_dump(mode="json")
    texts = [r["total"] for r in dumped["records"]] + [t["total"] for t in dumped["totals"]]
    assert sorted(set(texts)) == ["0.00000001", "1000", "1000.00000001"]
    assert not any(c in t for t in texts for c in "eE")


def test_records_sorted_newest_first_with_id_tiebreak() -> None:
    t = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [_row("a", t), _row("c", t), _row("b", datetime(2026, 2, 1, tzinfo=UTC))]
    assert [r.record_id for r in records_view("real", rows).records] == ["b", "c", "a"]


def test_totals_split_by_currency() -> None:
    t = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [_row("a", t, "10", "IDR"), _row("b", t, "5.50", "USD"), _row("c", t, "2", "IDR")]
    assert records_view("real", rows).totals == [
        CurrencyTotal(currency="IDR", total=Decimal("12"), records=2),
        CurrencyTotal(currency="USD", total=Decimal("5.50"), records=1),
    ]


@given(st.lists(records(), max_size=8))
@SETTINGS
def test_property_records_newest_approval_first(recs: list) -> None:
    """Feature: erp-dashboard, Property 3: Receipt rows are faithful and accounted for.

    **Validates: Requirements 2.1**
    """
    rows, skipped = parse_records(recs)
    view = records_view("real", rows, skipped=skipped)
    keys = [(r.approved_at, r.record_id) for r in view.records]
    assert keys == sorted(keys, reverse=True)
    assert len(view.records) + view.skipped == len(recs)
    assert sorted(r.record_id for r in view.records) == sorted(r.record_id for r in rows)


def _assert_plain_money(items: list[tuple[str, Decimal]]) -> None:
    for text, original in items:
        assert isinstance(text, str) and PLAIN.match(text), text
        assert Decimal(text) == original


@given(st.lists(records(), max_size=6))
@SETTINGS
def test_property_money_is_plain_decimal_string(recs: list) -> None:
    """Feature: erp-dashboard, Property 15 support: money serializes as plain strings.

    **Validates: Requirements 2.8, 10.2**
    """
    rows, skipped = parse_records(recs)
    rv = records_view("real", rows, skipped=skipped)
    dumped = rv.model_dump(mode="json")
    pairs = [(d["total"], v.total) for d, v in zip(dumped["records"], rv.records)]
    pairs += [(d["total"], v.total) for d, v in zip(dumped["totals"], rv.totals)]

    pv = products_view("real", rows)
    for d, p in zip(pv.model_dump(mode="json")["products"], pv.products):
        for field in ("average_price", "last_price", "total_quantity"):
            pairs.append((d[field], getattr(p, field)))

    for row in rows:
        for line in row.lines:
            mv = movement_view("real", rows, line.name, line.currency)
            md = mv.model_dump(mode="json")
            for d, p in zip(md["points"], mv.points):
                pairs += [(d["quantity"], p.quantity), (d["unit_price"], p.unit_price)]
            if mv.chart is not None:
                for field in ("price_min", "price_max"):
                    pairs.append((md["chart"][field], getattr(mv.chart, field)))
                for d, p in zip(md["chart"]["points"], mv.chart.points):
                    pairs.append((d["price"], p.price))
    _assert_plain_money(pairs)


@given(st.decimals(allow_nan=False, allow_infinity=False, min_value=-10**12, max_value=10**12, places=None))
@SETTINGS
def test_property_decimal_text_round_trips(value: Decimal) -> None:
    """Feature: erp-dashboard, Property 15 support: decimal_text never uses exponents.

    **Validates: Requirements 10.2**
    """
    text = decimal_text(value)
    assert PLAIN.match(text)
    assert Decimal(text) == value


@given(st.lists(records(), min_size=1, max_size=4))
@SETTINGS
def test_movement_view_matches_movement(recs: list) -> None:
    rows, _ = parse_records(recs)
    line = rows[0].lines[0]
    view = movement_view("demo", rows, line.name, line.currency)
    expected = movement(rows, normalize_name(line.name), line.currency)
    assert [p.record_id for p in view.points] == [p.record_id for p in expected]
    assert view.chart is not None and len(view.chart.points) == len(expected)
