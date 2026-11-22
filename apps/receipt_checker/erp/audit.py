"""Audit view of one approved Record. Pure: no I/O, no clock."""

import json
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from apps.receipt_checker.schema import ReceiptClaims
from core.models import AuditEntry, Record

TRUNCATION_MARK = "…"
TEXT_LIMIT = 1000


class ReceiptSummary(BaseModel):
    store: str
    currency: str
    date: datetime | None
    total: str  # plain decimal string, no exponent
    item_count: int


class FindingView(BaseModel):
    rule_id: str
    severity: str
    message: str


class AuditLine(BaseModel):
    at: datetime
    kind: Literal["extraction", "edit"]
    field_path: str
    old_text: str | None
    new_text: str | None
    truncated: bool  # True when old_text or new_text was cut


class AuditView(BaseModel):
    record_id: str
    model: str
    prompt_version: str
    approved_at: datetime
    model_read: ReceiptSummary | None
    final: ReceiptSummary | None
    entries: list[AuditLine]
    findings: list[FindingView]


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def value_text(value: Any, limit: int = TEXT_LIMIT) -> str | None:
    """Compact JSON text of a value, cut at `limit` characters plus a mark."""
    if value is None:
        return None
    text = _compact(value)
    if len(text) <= limit:
        return text
    return text[:limit] + TRUNCATION_MARK


def _was_cut(value: Any, limit: int = TEXT_LIMIT) -> bool:
    return value is not None and len(_compact(value)) > limit


def _summary(claims: Any) -> ReceiptSummary | None:
    try:
        parsed = ReceiptClaims.model_validate(claims)
    except ValidationError:
        return None
    total: Decimal = parsed.total
    return ReceiptSummary(
        store=parsed.store,
        currency=parsed.currency,
        date=parsed.date,
        total=format(total, "f"),
        item_count=len(parsed.items),
    )


def _line(entry: AuditEntry) -> AuditLine:
    return AuditLine(
        at=entry.at,
        kind=entry.kind,
        field_path=entry.field_path,
        old_text=value_text(entry.old),
        new_text=value_text(entry.new),
        truncated=_was_cut(entry.old) or _was_cut(entry.new),
    )


def _model_read(record: Record) -> ReceiptSummary | None:
    for entry in record.audit:
        if entry.kind == "extraction":
            return _summary(entry.new)
    return None


def audit_view(record: Record) -> AuditView:
    return AuditView(
        record_id=record.id,
        model=record.model,
        prompt_version=record.prompt_version,
        approved_at=record.approved_at,
        model_read=_model_read(record),
        final=_summary(record.claims),
        entries=[_line(e) for e in record.audit],
        findings=[
            FindingView(rule_id=f.rule_id, severity=f.severity.value, message=f.message)
            for f in record.findings
        ],
    )
