"""Tests for the pure ledger layer (apps/receipt_checker/erp/ledger.py)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.ledger import ledger_lines, ledger_totals
from apps.receipt_checker.erp.rows import ReceiptRow, parse_records
from apps.receipt_checker.schema import ReceiptClaims, ReceiptItem
from apps.receipt_checker.tests.erp_strategies import records
from core.models import AuditEntry, Record

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 3, 2, 10, 0, tzinfo=timezone.utc)


def _item(name: str, qty: str, price: str) -> ReceiptItem:
    q, p = Decimal(qty), Decimal(price)
    return ReceiptItem(name=name, quantity=q, unit_price=p, line_total=q * p)


def _rows_from(*specs: tuple[str, datetime, str, str, list[ReceiptItem], datetime | None]) -> list[ReceiptRow]:
    """Each spec: (record_id, approved_at, store, currency, items, receipt date)."""
    recs: list[Record] = []
    for rid, approved, store, cur, items, date in specs:
        total = sum((i.line_total for i in items), Decimal(0))
        claims = ReceiptClaims(
            store=store, currency=cur, date=date, items=items, subtotal=total, tax=None, total=total
        )
        data = claims.model_dump(mode="json")
        recs.append(
            Record(
                id=rid, pack="receipt_checker", owner="alice", claims=data, findings=[],
                model="m", prompt_version="v1", approved_at=approved,
                audit=[AuditEntry(at=approved, kind="extraction", field_path="", old=None, new=data)],
            )
        )
    rows, skipped = parse_records(recs)
    assert skipped == 0
    return rows


THREE = [_item("Latte", "2", "3.50"), _item("Muffin", "1", "2.25"), _item("Tea", "1", "1.80")]


def test_empty_input() -> None:
    assert ledger_lines([]) == []
    assert ledger_totals([]) == []


def test_one_receipt_three_items() -> None:
    lines = ledger_lines(_rows_from(("a", T0, "Velmora", "USD", THREE, T0)))
    assert [ln.row for ln in lines] == [1, 2, 3]
    assert [ln.first_of_receipt for ln in lines] == [True, False, False]
    assert [ln.name for ln in lines] == ["Latte", "Muffin", "Tea"]
    assert lines[0].line_total == Decimal("7.00")
    assert {ln.record_id for ln in lines} == {"a"}


def test_older_receipt_first_even_when_input_lists_newer_first() -> None:
    rows = _rows_from(
        ("new", T1, "B", "USD", [_item("X", "1", "1.00")], T1),
        ("old", T0, "A", "USD", [_item("Y", "1", "2.00")], T0),
    )
    lines = ledger_lines(rows)
    assert [ln.record_id for ln in lines] == ["old", "new"]
    assert [ln.row for ln in lines] == [1, 2]


def test_same_approval_time_orders_by_record_id() -> None:
    rows = _rows_from(
        ("b", T0, "S", "USD", [_item("X", "1", "1.00")], T0),
        ("a", T0, "S", "USD", [_item("Y", "1", "2.00")], T0),
    )
    assert [ln.record_id for ln in ledger_lines(rows)] == ["a", "b"]


def test_receipt_without_date_uses_approval_time_and_is_estimated() -> None:
    lines = ledger_lines(_rows_from(("a", T1, "S", "USD", THREE[:1], None)))
    assert lines[0].estimated_when is True
    assert lines[0].when == T1


def test_dated_receipt_is_not_estimated() -> None:
    lines = ledger_lines(_rows_from(("a", T1, "S", "USD", THREE[:1], T0)))
    assert lines[0].estimated_when is False
    assert lines[0].when == T0


def test_totals_keep_currencies_apart() -> None:
    rows = _rows_from(
        ("a", T0, "S", "USD", THREE, T0),
        ("b", T1, "S", "IDR", [_item("Kopi", "2", "25000"), _item("Roti", "1", "15000")], T1),
        ("c", T1, "S", "USD", [_item("Pie", "1", "4.00")], T1),
    )
    totals = ledger_totals(ledger_lines(rows))
    assert [t.currency for t in totals] == ["IDR", "USD"]
    idr, usd = totals
    assert (idr.line_total, idr.receipts, idr.items) == (Decimal("65000"), 1, 2)
    assert (usd.line_total, usd.receipts, usd.items) == (Decimal("15.05"), 2, 4)


def test_html_and_formula_text_pass_through_unchanged() -> None:
    items = [_item("<script>alert(1)</script>", "1", "1.00"), _item("=1+1", "1", "1.00")]
    lines = ledger_lines(_rows_from(("a", T0, "<b>x</b>", "USD", items, T0)))
    assert [ln.name for ln in lines] == ["<script>alert(1)</script>", "=1+1"]
    assert lines[0].store == "<b>x</b>"


_row_lists = st.lists(records(), max_size=6, unique_by=lambda r: r.id).map(lambda recs: parse_records(recs)[0])


@settings(max_examples=100, deadline=None)
@given(rows=_row_lists)
def test_property_lines_complete_numbered_ordered(rows: list[ReceiptRow]) -> None:
    """Feature: ledger-sheet, Property 1: Ledger lines are complete, numbered and ordered.

    **Validates: Requirements 2.2, 2.3, 2.5**
    """
    lines = ledger_lines(rows)
    assert len(lines) == sum(len(r.lines) for r in rows)
    assert [ln.row for ln in lines] == list(range(1, len(lines) + 1))
    by_id = {r.record_id: r for r in rows}
    order: list[str] = []
    for ln in lines:
        if ln.first_of_receipt:
            assert ln.record_id not in order  # block is contiguous, starts once
            order.append(ln.record_id)
        else:
            assert order and order[-1] == ln.record_id
    assert len(order) == len(rows)
    keys = [(by_id[i].approved_at, i) for i in order]
    assert keys == sorted(keys)
    for rid, row in by_id.items():
        mine = [ln for ln in lines if ln.record_id == rid]
        assert [ln.name for ln in mine] == [x.name for x in sorted(row.lines, key=lambda x: x.position)]
        assert all(ln.estimated_when == (row.date is None) for ln in mine)


@settings(max_examples=100, deadline=None)
@given(rows=_row_lists)
def test_property_totals_exact_and_never_mix_currencies(rows: list[ReceiptRow]) -> None:
    """Feature: ledger-sheet, Property 2: Ledger totals are exact and never mix currencies.

    **Validates: Requirements 3.1, 3.2, 3.3, 3.4**
    """
    lines = ledger_lines(rows)
    totals = ledger_totals(lines)
    currencies = sorted({ln.currency for ln in lines})
    assert [t.currency for t in totals] == currencies
    for total in totals:
        mine = [ln for ln in lines if ln.currency == total.currency]
        expected = sum((ln.line_total for ln in mine), Decimal(0))
        assert total.line_total == expected
        assert total.items == len(mine)
        assert total.receipts == len({ln.record_id for ln in mine})


@settings(max_examples=100, deadline=None)
@given(rows=_row_lists, data=st.data())
def test_property_output_independent_of_input_order(rows: list[ReceiptRow], data: st.DataObject) -> None:
    """Feature: ledger-sheet, Property 3: Ledger output is independent of input order.

    **Validates: Requirements 2.3, 3.5**
    """
    shuffled = data.draw(st.permutations(rows))
    assert ledger_lines(shuffled) == ledger_lines(rows)
    assert ledger_totals(ledger_lines(shuffled)) == ledger_totals(ledger_lines(rows))
