"""JSON and CSV exports for the ERP dashboard. Pure: no I/O, no clock."""
from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from apps.receipt_checker.erp.ledger import LedgerLine
from apps.receipt_checker.erp.products import ProductRow
from apps.receipt_checker.erp.rows import ReceiptRow

FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")
_PLAIN_NUMBER = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")

RECORDS_COLUMNS = (
    "source", "record_id", "store", "date", "currency", "total",
    "item_count", "audit_entries", "edits", "approved_at",
)
PRODUCTS_COLUMNS = (
    "source", "name", "currency", "average_price", "last_price",
    "total_quantity", "purchases", "last_purchased",
)
LEDGER_COLUMNS = (
    "source", "row", "record_id", "date", "date_estimated", "store",
    "item", "quantity", "unit_price", "line_total", "currency",
)


def _money(value: Decimal) -> str:
    """Plain decimal text, never exponent notation."""
    return format(value, "f")


def _when(value: datetime | None) -> str:
    return "" if value is None else value.isoformat()


def csv_cell(value: str) -> str:
    """Neutralize a spreadsheet formula. Plain numbers pass unchanged."""
    if _PLAIN_NUMBER.match(value):
        return value
    stripped = value.lstrip(" ")
    if stripped and stripped[0] in FORMULA_TRIGGERS:
        return "'" + value
    return value


def unguard_cell(cell: str) -> str:
    """Inverse of `csv_cell` for a cell that `csv_cell` changed: drop one leading quote."""
    return cell[1:] if cell.startswith("'") else cell


def _record_fields(row: ReceiptRow, source: str) -> dict[str, str | int]:
    return {
        "source": source,
        "record_id": row.record_id,
        "store": row.store,
        "date": _when(row.date),
        "currency": row.currency,
        "total": _money(row.total),
        "item_count": row.item_count,
        "audit_entries": row.audit_entries,
        "edits": row.edits,
        "approved_at": _when(row.approved_at),
    }


def _product_fields(product: ProductRow, source: str) -> dict[str, str | int]:
    return {
        "source": source,
        "name": product.name,
        "currency": product.currency,
        "average_price": _money(product.average_price),
        "last_price": _money(product.last_price),
        "total_quantity": _money(product.total_quantity),
        "purchases": product.purchases,
        "last_purchased": _when(product.last_purchased),
    }


def _ledger_fields(line: LedgerLine, source: str) -> dict[str, str | int]:
    return {
        "source": source,
        "row": line.row,
        "record_id": line.record_id,
        "date": _when(line.when),
        "date_estimated": "true" if line.estimated_when else "false",
        "store": line.store,
        "item": line.name,
        "quantity": _money(line.quantity),
        "unit_price": _money(line.unit_price),
        "line_total": _money(line.line_total),
        "currency": line.currency,
    }


def _csv(columns: Sequence[str], rows: Sequence[dict[str, str | int]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_cell(str(row[name])) for name in columns])
    return out.getvalue()


def _json(source: str, exported_at: datetime, key: str, rows: list[dict[str, str | int]]) -> str:
    body = {"source": source, "exported_at": exported_at.isoformat(), key: rows}
    return json.dumps(body, ensure_ascii=False, indent=2)


def records_csv(rows: Sequence[ReceiptRow], source: str) -> str:
    return _csv(RECORDS_COLUMNS, [_record_fields(r, source) for r in rows])


def products_csv(products: Sequence[ProductRow], source: str) -> str:
    return _csv(PRODUCTS_COLUMNS, [_product_fields(p, source) for p in products])


def records_json(rows: Sequence[ReceiptRow], source: str, exported_at: datetime) -> str:
    return _json(source, exported_at, "records", [_record_fields(r, source) for r in rows])


def products_json(products: Sequence[ProductRow], source: str, exported_at: datetime) -> str:
    return _json(source, exported_at, "products", [_product_fields(p, source) for p in products])


def ledger_csv(lines: Sequence[LedgerLine], source: str) -> str:
    return _csv(LEDGER_COLUMNS, [_ledger_fields(line, source) for line in lines])


def ledger_json(lines: Sequence[LedgerLine], source: str, exported_at: datetime) -> str:
    return _json(source, exported_at, "lines", [_ledger_fields(line, source) for line in lines])
