"""Turn stored Records into typed rows. Pure: no I/O, no clock."""
from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ValidationError

from apps.receipt_checker.schema import ReceiptClaims
from core.models import Record

REAL_PACK = "receipt_checker"
DEMO_PACK = "receipt_checker_demo"


class LineRow(BaseModel):
    record_id: str
    name: str  # as printed
    key: str  # normalized name
    currency: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal  # as printed on the receipt
    position: int  # 0-based index of the item inside its receipt
    when: datetime  # receipt date, or approved_at if the receipt has none
    estimated_when: bool  # True when `when` is approved_at
    store: str


class ReceiptRow(BaseModel):
    record_id: str
    store: str
    currency: str
    date: datetime | None
    total: Decimal
    approved_at: datetime
    item_count: int
    audit_entries: int  # every audit entry, including the extraction entry
    edits: int  # audit entries of kind "edit"
    lines: list[LineRow]


def normalize_name(name: str) -> str:
    """NFKC, collapse whitespace to single spaces, casefold."""
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def _lines(record: Record, claims: ReceiptClaims) -> list[LineRow]:
    when = claims.date or record.approved_at
    return [
        LineRow(
            record_id=record.id,
            name=item.name,
            key=normalize_name(item.name),
            currency=claims.currency,
            quantity=item.quantity,
            unit_price=item.unit_price,
            line_total=item.line_total,
            position=index,
            when=when,
            estimated_when=claims.date is None,
            store=claims.store,
        )
        for index, item in enumerate(claims.items)
    ]


def _row(record: Record, claims: ReceiptClaims) -> ReceiptRow:
    return ReceiptRow(
        record_id=record.id,
        store=claims.store,
        currency=claims.currency,
        date=claims.date,
        total=claims.total,
        approved_at=record.approved_at,
        item_count=len(claims.items),
        audit_entries=len(record.audit),
        edits=sum(1 for entry in record.audit if entry.kind == "edit"),
        lines=_lines(record, claims),
    )


def parse_records(records: Sequence[Record]) -> tuple[list[ReceiptRow], int]:
    """Rows and the number of Records skipped because their claims do not parse."""
    rows: list[ReceiptRow] = []
    skipped = 0
    for record in records:
        try:
            claims = ReceiptClaims.model_validate(record.claims)
        except ValidationError:
            skipped += 1
            continue
        rows.append(_row(record, claims))
    return rows, skipped
