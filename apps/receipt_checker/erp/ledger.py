"""Flatten receipts into spreadsheet rows and per-currency totals. Pure: no I/O, no clock."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from apps.receipt_checker.erp.products import exact_sum
from apps.receipt_checker.erp.rows import ReceiptRow


class LedgerLine(BaseModel):
    row: int  # 1-based sheet row number
    record_id: str
    first_of_receipt: bool  # True on the first item row of each receipt
    when: datetime
    estimated_when: bool  # True when `when` is the approval time
    store: str
    name: str  # item name as printed
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    currency: str


class LedgerTotal(BaseModel):
    currency: str
    line_total: Decimal  # exact sum of line totals in this currency only
    receipts: int  # distinct Records in this currency
    items: int  # number of ledger lines in this currency


def _sheet_order(row: ReceiptRow) -> tuple[datetime, str]:
    """Total order on receipts, so input order never matters."""
    return (row.approved_at, row.record_id)


def ledger_lines(rows: Sequence[ReceiptRow]) -> list[LedgerLine]:
    """One line per item, receipts oldest first, items in printed order."""
    out: list[LedgerLine] = []
    for row in sorted(rows, key=_sheet_order):
        for index, line in enumerate(sorted(row.lines, key=lambda item: item.position)):
            out.append(
                LedgerLine(
                    row=len(out) + 1,
                    record_id=row.record_id,
                    first_of_receipt=index == 0,
                    when=line.when,
                    estimated_when=line.estimated_when,
                    store=line.store,
                    name=line.name,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    line_total=line.line_total,
                    currency=line.currency,
                )
            )
    return out


def ledger_totals(lines: Sequence[LedgerLine]) -> list[LedgerTotal]:
    """One total per currency, sorted by code. Currencies are never mixed."""
    groups: dict[str, list[LedgerLine]] = defaultdict(list)
    for line in lines:
        groups[line.currency].append(line)
    return [
        LedgerTotal(
            currency=currency,
            line_total=exact_sum([line.line_total for line in groups[currency]]),
            receipts=len({line.record_id for line in groups[currency]}),
            items=len(groups[currency]),
        )
        for currency in sorted(groups)
    ]
