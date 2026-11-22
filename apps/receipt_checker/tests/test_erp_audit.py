"""Tests for the ERP audit view."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.audit import TEXT_LIMIT, TRUNCATION_MARK, audit_view, value_text
from apps.receipt_checker.schema import ReceiptClaims, ReceiptItem
from apps.receipt_checker.tests.erp_strategies import records
from core.models import AuditEntry, Finding, Record, Severity

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=timezone.utc)


def _claims(total: str = "20000") -> dict:
    item = ReceiptItem(
        name="Nasi goreng", quantity=Decimal(2), unit_price=Decimal("10000"), line_total=Decimal("20000")
    )
    parsed = ReceiptClaims(
        store="Warung", currency="IDR", date=T0, items=[item],
        subtotal=Decimal("20000"), tax=None, total=Decimal(total),
    )
    return parsed.model_dump(mode="json")


def _record(audit: list[AuditEntry], claims: dict | None = None) -> Record:
    return Record(
        id="r1", pack="receipt_checker", owner="alice", claims=claims or _claims(),
        findings=[Finding(rule_id="total", severity=Severity.warning, message="m", evidence={})],
        model="test-model", prompt_version="v1", approved_at=T0, audit=audit,
    )


def test_one_extraction_and_two_edits() -> None:
    misread = _claims("200000")
    audit = [
        AuditEntry(at=T0, kind="extraction", field_path="", old=None, new=misread),
        AuditEntry(at=T0.replace(minute=1), kind="edit", field_path="total", old="200000", new="20000"),
        AuditEntry(at=T0.replace(minute=2), kind="edit", field_path="store", old="Warung", new="Warung B"),
    ]
    view = audit_view(_record(audit))
    assert [e.kind for e in view.entries] == ["extraction", "edit", "edit"]
    assert view.entries[1].old_text == '"200000"'
    assert view.entries[1].new_text == '"20000"'
    assert view.model_read is not None and view.model_read.total == "200000"
    assert view.final is not None and view.final.total == "20000"
    assert view.model == "test-model" and view.prompt_version == "v1"
    assert [f.rule_id for f in view.findings] == ["total"]


def test_unparseable_extraction_gives_no_model_read() -> None:
    audit = [AuditEntry(at=T0, kind="extraction", field_path="", old=None, new={"store": 1})]
    view = audit_view(_record(audit))
    assert view.model_read is None
    assert view.final is not None
    assert len(view.entries) == 1


def test_long_value_is_truncated_and_marked() -> None:
    audit = [AuditEntry(at=T0, kind="edit", field_path="store", old="x" * 5000, new="ok")]
    line = audit_view(_record(audit)).entries[0]
    assert line.old_text is not None and line.old_text.endswith(TRUNCATION_MARK)
    assert len(line.old_text) == TEXT_LIMIT + len(TRUNCATION_MARK)
    assert line.truncated is True
    assert line.new_text == '"ok"'


def test_short_value_is_not_marked() -> None:
    audit = [AuditEntry(at=T0, kind="edit", field_path="store", old=None, new="ok")]
    line = audit_view(_record(audit)).entries[0]
    assert line.old_text is None and line.truncated is False


@settings(max_examples=100, deadline=None)
@given(records())
def test_audit_view_mirrors_record(record: Record) -> None:
    """Feature: erp-dashboard, Property 10: Audit view mirrors the Record.

    **Validates: Requirements 5.1, 5.2, 5.3, 5.4**
    """
    view = audit_view(record)
    assert len(view.entries) == len(record.audit)
    for line, entry in zip(view.entries, record.audit):
        assert (line.at, line.kind, line.field_path) == (entry.at, entry.kind, entry.field_path)
    expected_read = ReceiptClaims.model_validate(record.audit[0].new)
    assert view.model_read is not None
    assert view.model_read.store == expected_read.store
    assert view.model_read.total == format(expected_read.total, "f")
    final = ReceiptClaims.model_validate(record.claims)
    assert view.final is not None
    assert view.final.store == final.store
    assert view.final.item_count == len(final.items)
    assert view.record_id == record.id
    assert view.approved_at == record.approved_at
    assert (view.model, view.prompt_version) == (record.model, record.prompt_version)


_json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=3000),
    lambda children: st.lists(children, max_size=5) | st.dictionaries(st.text(max_size=10), children, max_size=5),
    max_leaves=10,
)


@settings(max_examples=100, deadline=None)
@given(_json_values, st.integers(1, 2000))
def test_value_text_is_bounded(value: object, limit: int) -> None:
    """Feature: erp-dashboard, Property 12: Value text is bounded.

    **Validates: Requirements 5.5**
    """
    text = value_text(value, limit)
    if value is None:
        assert text is None
        return
    assert text is not None
    assert len(text) <= limit + len(TRUNCATION_MARK)
    full = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(full) <= limit:
        assert text == full
    else:
        assert text == full[:limit] + TRUNCATION_MARK
