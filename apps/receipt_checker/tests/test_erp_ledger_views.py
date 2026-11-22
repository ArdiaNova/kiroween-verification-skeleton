"""Tests for the ledger view (ledger_view in apps/receipt_checker/erp/views.py)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.rows import ReceiptRow, parse_records
from apps.receipt_checker.erp.views import ledger_view, products_view
from apps.receipt_checker.schema import ReceiptClaims, ReceiptItem
from apps.receipt_checker.tests.erp_strategies import records
from core.models import AuditEntry, Record

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
PLAIN = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


def _row(rid: str, currency: str, qty: str, price: str, total: str | None = None) -> ReceiptRow:
    q, p = Decimal(qty), Decimal(price)
    item = ReceiptItem(name="Tea", quantity=q, unit_price=p, line_total=Decimal(total) if total else q * p)
    claims = ReceiptClaims(
        store="S", currency=currency, date=T0, items=[item],
        subtotal=item.line_total, tax=None, total=item.line_total,
    )
    data = claims.model_dump(mode="json")
    record = Record(
        id=rid, pack="receipt_checker", owner="alice", claims=data, findings=[],
        model="m", prompt_version="v1", approved_at=T0,
        audit=[AuditEntry(at=T0, kind="extraction", field_path="", old=None, new=data)],
    )
    rows, skipped = parse_records([record])
    assert skipped == 0
    return rows[0]


def _money_strings(value: object) -> list[tuple[str, str]]:
    """(field, text) for every money field of a dumped ledger view."""
    names = {"quantity", "unit_price", "line_total", "average_price", "last_price", "total_quantity"}
    found: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in names:
                found.append((key, item))
            else:
                found.extend(_money_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_money_strings(item))
    return found


def test_empty_rows_give_empty_lists() -> None:
    view = ledger_view("real", [])
    assert (view.lines, view.totals, view.products) == ([], [], [])
    assert (view.skipped, view.truncated) == (0, False)


def test_skipped_and_truncated_pass_through() -> None:
    view = ledger_view("demo", [], skipped=3, truncated=True)
    assert view.source == "demo"
    assert (view.skipped, view.truncated) == (3, True)


def test_money_has_no_exponent_notation() -> None:
    rows = [_row("a", "USD", "1E+3", "0.00000001", total="0.00001")]
    data = ledger_view("real", rows).model_dump(mode="json")
    line = data["lines"][0]
    assert line["quantity"] == "1000"
    assert line["unit_price"] == "0.00000001"
    for _field, text in _money_strings(data):
        assert "e" not in text.lower()


def test_totals_list_currencies_in_code_order() -> None:
    rows = [_row("a", "USD", "1", "2.00"), _row("b", "IDR", "2", "5000")]
    view = ledger_view("real", rows)
    assert [t.currency for t in view.totals] == ["IDR", "USD"]
    assert view.totals[0].line_total == Decimal("10000")
    assert view.totals[1].line_total == Decimal("2.00")


def test_lines_map_date_fields() -> None:
    line = ledger_view("real", [_row("a", "USD", "1", "2.00")]).lines[0]
    assert line.date == T0
    assert line.date_estimated is False
    assert line.row == 1


_rows = st.lists(records(), max_size=6, unique_by=lambda r: r.id).map(lambda rs: parse_records(rs)[0])


@settings(max_examples=100, deadline=None)
@given(rows=_rows, data=st.data())
def test_property_view_independent_of_input_order(rows: list[ReceiptRow], data: st.DataObject) -> None:
    """Feature: ledger-sheet, Property 3: Ledger output is independent of input order.

    **Validates: Requirements 2.3, 3.5**
    """
    shuffled = data.draw(st.permutations(rows))
    assert ledger_view("real", shuffled) == ledger_view("real", rows)


@settings(max_examples=100, deadline=None)
@given(rows=_rows)
def test_property_products_equal_product_aggregation(rows: list[ReceiptRow]) -> None:
    """Feature: ledger-sheet, Property 4: The product summary equals the product aggregation.

    **Validates: Requirements 4.1, 4.2, 4.3**
    """
    assert ledger_view("real", rows).products == products_view("real", rows).products


@settings(max_examples=100, deadline=None)
@given(rows=_rows)
def test_property_money_strings_plain_and_round_trip(rows: list[ReceiptRow]) -> None:
    """Feature: ledger-sheet, Property 5: Ledger money strings are plain decimals that round-trip.

    **Validates: Requirements 2.9**
    """
    view = ledger_view("real", rows)
    dumped = view.model_dump(mode="json")
    for line, original in zip(dumped["lines"], view.lines):
        for field in ("quantity", "unit_price", "line_total"):
            assert PLAIN.match(line[field])
            assert Decimal(line[field]) == getattr(original, field)
    for total, original_total in zip(dumped["totals"], view.totals):
        assert PLAIN.match(total["line_total"])
        assert Decimal(total["line_total"]) == original_total.line_total
    for _field, text in _money_strings(dumped):
        assert PLAIN.match(text)
