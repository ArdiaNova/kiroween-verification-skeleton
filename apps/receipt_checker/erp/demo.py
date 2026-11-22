"""Demo Records for the ERP dashboard, built from the bundled clean samples.

The sample JSON files are read once at import. `demo_records` does no I/O and
never reads the clock: the caller passes `now`.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, NamedTuple

from apps.receipt_checker.erp.rows import DEMO_PACK
from apps.receipt_checker.rules import MINOR_UNIT_DIGITS
from apps.receipt_checker.schema import ReceiptClaims
from core.models import AuditEntry, Record

_SAMPLES = Path(__file__).resolve().parent.parent / "samples"
_BASE: dict[str, dict[str, Any]] = {
    "idr": json.loads((_SAMPLES / "clean_idr.json").read_text(encoding="utf-8")),
    "usd": json.loads((_SAMPLES / "clean_usd.json").read_text(encoding="utf-8")),
}

TAX_RATE = Decimal("0.10")
APPROVAL_DELAY = timedelta(minutes=5)
LAST_RECEIPT_AGE = timedelta(hours=1)  # the newest receipt is this old at `now`
MODEL_NAME = "demo-data"
STORES = {"idr": ("Warung Kelindra", "Warung Sari Rasa"), "usd": ("Velmora Cafe", "Corner Bean")}


class DemoEntry(NamedTuple):
    series: str  # key of the base sample
    index: int  # position inside the series
    weeks_ago: int  # age of the receipt, in weeks before the newest one
    factor: Decimal  # unit price factor against the base sample
    store: str
    corrected: bool = False  # extraction misread the total and a human fixed it


DEMO_SCHEDULE: tuple[DemoEntry, ...] = (
    *(
        DemoEntry("idr", i, 5 - i, Decimal(f), STORES["idr"][i % 2], corrected=(i == 2))
        for i, f in enumerate(("0.92", "0.96", "1.00", "1.04", "1.12", "1.20"))
    ),
    *(
        DemoEntry("usd", i, 3 - i, Decimal(f), STORES["usd"][i % 2])
        for i, f in enumerate(("0.95", "1.00", "1.06", "1.10"))
    ),
)


def _round(value: Decimal, currency: str) -> Decimal:
    exp = Decimal(1).scaleb(-MINOR_UNIT_DIGITS[currency])
    return value.quantize(exp, rounding=ROUND_HALF_UP)


def _text(value: Decimal) -> str:
    return format(value, "f")


def scale_receipt(base: dict[str, Any], factor: Decimal, store: str, date: datetime) -> ReceiptClaims:
    """Scale unit prices and recompute every total so the receipt rules find no mismatch."""
    currency = base["currency"]
    items: list[dict[str, str]] = []
    subtotal = Decimal(0)
    for item in base["items"]:
        qty = Decimal(item["quantity"])
        price = _round(Decimal(item["unit_price"]) * factor, currency)
        line = _round(qty * price, currency)
        subtotal += line
        items.append(
            {"name": item["name"], "quantity": item["quantity"], "unit_price": _text(price), "line_total": _text(line)}
        )
    tax = _round(subtotal * TAX_RATE, currency)
    return ReceiptClaims.model_validate(
        {
            "store": store,
            "currency": currency,
            "date": date.isoformat(),
            "items": items,
            "subtotal": _text(subtotal),
            "tax": _text(tax),
            "total": _text(subtotal + tax),
        }
    )


def _misread(claims: ReceiptClaims) -> ReceiptClaims:
    """The same receipt with a plausible misread total (a stray extra digit)."""
    return claims.model_copy(update={"total": claims.total * 10})


def _record_id(owner: str, entry: DemoEntry) -> str:
    digest = hashlib.sha256(f"{owner}:{entry.series}:{entry.index}".encode()).hexdigest()
    return "demo-" + digest[:16]


def _audit(entry: DemoEntry, claims: ReceiptClaims, approved_at: datetime) -> list[AuditEntry]:
    read_at = approved_at - APPROVAL_DELAY
    if not entry.corrected:
        return [AuditEntry(at=read_at, kind="extraction", field_path="", old=None, new=claims.model_dump(mode="json"))]
    wrong = _misread(claims)
    return [
        AuditEntry(at=read_at, kind="extraction", field_path="", old=None, new=wrong.model_dump(mode="json")),
        AuditEntry(
            at=approved_at - APPROVAL_DELAY / 2,
            kind="edit",
            field_path="total",
            old=_text(wrong.total),
            new=_text(claims.total),
        ),
    ]


def _build(owner: str, entry: DemoEntry, now: datetime) -> Record:
    date = now - LAST_RECEIPT_AGE - timedelta(weeks=entry.weeks_ago)
    claims = scale_receipt(_BASE[entry.series], entry.factor, entry.store, date)
    approved_at = date + APPROVAL_DELAY
    return Record(
        id=_record_id(owner, entry),
        pack=DEMO_PACK,
        owner=owner,
        claims=claims.model_dump(mode="json"),
        findings=[],
        model=MODEL_NAME,
        prompt_version=MODEL_NAME,
        approved_at=approved_at,
        audit=_audit(entry, claims, approved_at),
    )


def demo_records(owner: str, now: datetime) -> list[Record]:
    """Deterministic. The same owner and `now` give the same ids and claims. Pack is DEMO_PACK."""
    return [_build(owner, entry, now) for entry in DEMO_SCHEDULE]
