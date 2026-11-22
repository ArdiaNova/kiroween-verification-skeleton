"""Tests for the ledger export (export.py: ledger_csv, ledger_json)."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.export import (
    FORMULA_TRIGGERS,
    LEDGER_COLUMNS,
    ledger_csv,
    ledger_json,
    unguard_cell,
)
from apps.receipt_checker.erp.ledger import LedgerLine, ledger_lines
from apps.receipt_checker.erp.rows import parse_records
from apps.receipt_checker.tests.erp_strategies import records

NOW = datetime(2026, 5, 1, tzinfo=timezone.utc)
WHEN = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)
SETTINGS = settings(max_examples=100, deadline=None)


def _read(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


def _line(row: int = 1, store: str = "Shop", name: str = "Latte", **over: object) -> LedgerLine:
    data: dict[str, object] = dict(
        row=row, record_id="rec-1", first_of_receipt=True, when=WHEN, estimated_when=False,
        store=store, name=name, quantity=Decimal("2"), unit_price=Decimal("3.50"),
        line_total=Decimal("7.00"), currency="USD",
    )
    data.update(over)
    return LedgerLine(**data)  # type: ignore[arg-type]


def test_header_equals_ledger_columns() -> None:
    assert _read(ledger_csv([_line()], "real"))[0] == list(LEDGER_COLUMNS)


def test_empty_ledger_has_header_only() -> None:
    assert _read(ledger_csv([], "real")) == [list(LEDGER_COLUMNS)]


def test_formula_store_is_guarded() -> None:
    parsed = _read(ledger_csv([_line(store="=1+1")], "real"))
    assert parsed[1][LEDGER_COLUMNS.index("store")] == "'=1+1"


def test_formula_item_is_guarded() -> None:
    parsed = _read(ledger_csv([_line(name="@sum(A1)")], "real"))
    assert parsed[1][LEDGER_COLUMNS.index("item")] == "'@sum(A1)"


def test_comma_and_quote_are_quoted_and_round_trip() -> None:
    name = 'Kopi "Special", large'
    text = ledger_csv([_line(name=name)], "real")
    assert '"Kopi ""Special"", large"' in text
    assert _read(text)[1][LEDGER_COLUMNS.index("item")] == name


def test_money_cells_are_plain_decimals() -> None:
    line = _line(quantity=Decimal("1E+3"), unit_price=Decimal("0.00000001"), line_total=Decimal("1E+3"))
    cells = _read(ledger_csv([line], "real"))[1]
    assert cells[LEDGER_COLUMNS.index("quantity")] == "1000"
    assert cells[LEDGER_COLUMNS.index("unit_price")] == "0.00000001"
    assert cells[LEDGER_COLUMNS.index("line_total")] == "1000"


def test_date_estimated_is_true_or_false_text() -> None:
    parsed = _read(ledger_csv([_line(1), _line(2, estimated_when=True)], "real"))
    col = LEDGER_COLUMNS.index("date_estimated")
    assert [parsed[1][col], parsed[2][col]] == ["false", "true"]


def test_every_row_carries_the_source() -> None:
    lines = [_line(1), _line(2)]
    for row in _read(ledger_csv(lines, "demo"))[1:]:
        assert row[0] == "demo"
    data = json.loads(ledger_json(lines, "demo", NOW))
    assert data["source"] == "demo"
    assert {entry["source"] for entry in data["lines"]} == {"demo"}


def test_json_money_values_are_strings() -> None:
    line = _line(quantity=Decimal("1E+3"))
    entry = json.loads(ledger_json([line], "real", NOW))["lines"][0]
    for key in ("quantity", "unit_price", "line_total"):
        assert isinstance(entry[key], str)
    assert entry["quantity"] == "1000"
    assert entry["date_estimated"] == "false"
    assert list(entry) == list(LEDGER_COLUMNS)


def _same_text(cell: str, original: str) -> bool:
    if cell == original:
        return True
    guarded = original.lstrip(" ")[:1] in FORMULA_TRIGGERS and cell == "'" + original
    return guarded and unguard_cell(cell) == original


@SETTINGS
@given(st.lists(records(owner="alice"), max_size=5))
def test_property_6_ledger_csv_round_trips_and_guards_formulas(recs) -> None:
    """Feature: ledger-sheet, Property 6: The ledger CSV round-trips and guards formulas.

    **Validates: Requirements 7.5, 7.6**
    """
    rows, _ = parse_records(recs)
    lines = ledger_lines(rows)
    parsed = _read(ledger_csv(lines, "real"))
    assert parsed[0] == list(LEDGER_COLUMNS)
    assert len(parsed) == len(lines) + 1
    index = {name: i for i, name in enumerate(LEDGER_COLUMNS)}
    for line, cells in zip(lines, parsed[1:]):
        assert len(cells) == len(LEDGER_COLUMNS)
        assert cells[index["source"]] == "real"
        assert int(cells[index["row"]]) == line.row
        assert Decimal(cells[index["quantity"]]) == line.quantity
        assert Decimal(cells[index["unit_price"]]) == line.unit_price
        assert Decimal(cells[index["line_total"]]) == line.line_total
        assert cells[index["currency"]] == line.currency
        assert cells[index["date_estimated"]] == ("true" if line.estimated_when else "false")
        assert _same_text(cells[index["record_id"]], line.record_id)
        assert _same_text(cells[index["store"]], line.store)
        assert _same_text(cells[index["item"]], line.name)
        for name in ("store", "item"):
            first = cells[index[name]].lstrip(" ")[:1]
            if first in FORMULA_TRIGGERS:
                raise AssertionError(f"unguarded formula cell: {cells[index[name]]!r}")
