"""Tests for ERP exports (export.py)."""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.export import (
    FORMULA_TRIGGERS,
    PRODUCTS_COLUMNS,
    RECORDS_COLUMNS,
    csv_cell,
    products_csv,
    products_json,
    records_csv,
    records_json,
    unguard_cell,
)
from apps.receipt_checker.erp.products import product_rows
from apps.receipt_checker.erp.rows import ReceiptRow, parse_records
from apps.receipt_checker.tests.erp_strategies import records

UTC = timezone.utc
NOW = datetime(2026, 5, 1, tzinfo=UTC)
SETTINGS = settings(max_examples=100, deadline=None)
PLAIN = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
NO_EXPONENT = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")


def _read(text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline="")))


def _sample_row(store: str = "Shop", total: Decimal | None = None) -> ReceiptRow:
    """One real row from a generated-free, fixed Record."""
    from core.models import Record

    # Parse with a valid store: the schema caps names at MAX_TEXT (200) characters, and
    # parse_records skips longer ones. The generated store is applied below, so the
    # exporter is still exercised with arbitrary strings.
    claims = {
        "store": "Shop", "currency": "IDR", "date": None,
        "items": [{"name": "Tea", "quantity": "2", "unit_price": "5000", "line_total": "10000"}],
        "subtotal": "10000", "tax": None, "total": "10000",
    }
    rec = Record(
        id="r1", pack="receipt_checker", owner="alice", claims=claims, findings=[],
        model="m", prompt_version="v1", approved_at=NOW, audit=[],
    )
    rows, _ = parse_records([rec])
    row = rows[0]
    return row.model_copy(update={"store": store, "total": total or row.total})


def _text_rows(store: str) -> list[ReceiptRow]:
    return [_sample_row(store)]


# ---- example tests -------------------------------------------------------


@pytest.mark.parametrize("trigger", FORMULA_TRIGGERS)
def test_each_trigger_is_guarded(trigger: str) -> None:
    value = f"{trigger}cmd"
    assert csv_cell(value) == "'" + value


def test_leading_space_before_equals_is_guarded() -> None:
    assert csv_cell("  =1+1") == "'  =1+1"


def test_plain_negative_number_is_unchanged() -> None:
    assert csv_cell("-12500") == "-12500"
    assert csv_cell("12.50") == "12.50"


def test_negative_text_is_guarded() -> None:
    assert csv_cell("-abc") == "'-abc"


def test_ordinary_text_is_unchanged() -> None:
    assert csv_cell("Nasi goreng") == "Nasi goreng"
    assert csv_cell("") == ""


def test_store_with_comma_quote_and_newline_round_trips() -> None:
    store = 'Toko "A", Jl. Mawar\nNo. 1'
    parsed = _read(records_csv(_text_rows(store), "real"))
    assert parsed[1][RECORDS_COLUMNS.index("store")] == store


def test_formula_store_is_guarded_in_csv() -> None:
    parsed = _read(records_csv(_text_rows("=HYPERLINK(1)"), "real"))
    assert parsed[1][RECORDS_COLUMNS.index("store")] == "'=HYPERLINK(1)"


def test_header_rows_match_design_columns() -> None:
    row = _sample_row()
    products = product_rows([row])
    assert _read(records_csv([row], "real"))[0] == list(RECORDS_COLUMNS)
    assert _read(products_csv(products, "demo"))[0] == list(PRODUCTS_COLUMNS)
    assert RECORDS_COLUMNS == (
        "source", "record_id", "store", "date", "currency", "total",
        "item_count", "audit_entries", "edits", "approved_at",
    )
    assert PRODUCTS_COLUMNS == (
        "source", "name", "currency", "average_price", "last_price",
        "total_quantity", "purchases", "last_purchased",
    )


def test_every_csv_row_carries_source() -> None:
    row = _sample_row()
    for parsed, col in (
        (_read(records_csv([row, row], "demo")), 0),
        (_read(products_csv(product_rows([row]), "demo")), 0),
    ):
        assert all(line[col] == "demo" for line in parsed[1:])


def test_csv_uses_crlf_line_endings() -> None:
    assert records_csv([_sample_row()], "real").endswith("\r\n")


def test_json_exports_have_source_exported_at_and_string_money() -> None:
    row = _sample_row(total=Decimal("1E+3"))
    data = json.loads(records_json([row], "real", NOW))
    assert data["source"] == "real"
    assert data["exported_at"] == NOW.isoformat()
    assert data["records"][0]["total"] == "1000"
    products = json.loads(products_json(product_rows([row]), "demo", NOW))
    assert products["source"] == "demo"
    assert products["products"][0]["average_price"] == "5000"


# ---- property tests ------------------------------------------------------


@SETTINGS
@given(st.text())
def test_property_13_csv_guard_blocks_formulas_and_keeps_numbers(s: str) -> None:
    """Feature: erp-dashboard, Property 13: CSV guard blocks formulas and keeps numbers.

    **Validates: Requirements 6.6, 6.7**
    """
    out = csv_cell(s)
    if PLAIN.match(s):
        assert out == s
        return
    assert not out.lstrip(" ").startswith(FORMULA_TRIGGERS)
    if out != s:
        assert out.startswith("'")
        assert out[1:] == s
        assert unguard_cell(out) == s


@SETTINGS
@given(st.lists(st.text(), min_size=1, max_size=6))
def test_property_14_csv_round_trip(cells: list[str]) -> None:
    """Feature: erp-dashboard, Property 14: CSV round trip.

    **Validates: Requirements 6.8, 6.5**
    """
    rows = [_sample_row(store) for store in cells]
    parsed = _read(records_csv(rows, "real"))
    assert len(parsed) == len(cells) + 1
    col = RECORDS_COLUMNS.index("store")
    for original, line in zip(cells, parsed[1:]):
        assert len(line) == len(RECORDS_COLUMNS)
        got = line[col]
        if csv_cell(original) != original:
            got = unguard_cell(got)
        assert got == original


@SETTINGS
@given(st.lists(records(owner="alice"), max_size=5))
def test_property_15_json_export_keeps_money_exact(recs) -> None:
    """Feature: erp-dashboard, Property 15: JSON export keeps money exact.

    **Validates: Requirements 6.3, 6.4, 10.2**
    """
    rows, _ = parse_records(recs)
    products = product_rows(rows)
    rec_data = json.loads(records_json(rows, "demo", NOW))
    prod_data = json.loads(products_json(products, "demo", NOW))
    assert rec_data["source"] == "demo" and prod_data["source"] == "demo"
    assert [r["source"] for r in rec_data["records"]] == ["demo"] * len(rows)
    for row, out in zip(rows, rec_data["records"]):
        assert isinstance(out["total"], str) and NO_EXPONENT.match(out["total"])
        assert Decimal(out["total"]) == row.total
    for prod, out in zip(products, prod_data["products"]):
        for field in ("average_price", "last_price", "total_quantity"):
            assert isinstance(out[field], str) and NO_EXPONENT.match(out[field])
            assert Decimal(out[field]) == getattr(prod, field)
