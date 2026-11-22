import string
from datetime import datetime, timezone
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.rows import normalize_name, parse_records
from apps.receipt_checker.tests.erp_strategies import broken_record, names, records
from core.models import AuditEntry, Record

APPROVED = datetime(2026, 3, 4, 12, 5, tzinfo=timezone.utc)
RECEIPT_DATE = "2026-03-04T12:00:00+00:00"
CLAIMS = {
    "store": "Warung Sari",
    "currency": "IDR",
    "date": RECEIPT_DATE,
    "items": [
        {"name": "Nasi  Goreng", "quantity": "2", "unit_price": "25000", "line_total": "50000"},
        {"name": "Teh", "quantity": "1", "unit_price": "5000", "line_total": "5000"},
    ],
    "subtotal": "55000",
    "tax": None,
    "total": "55000",
}
PROPS = settings(max_examples=100, deadline=None)


def make_record(claims: dict, *, with_edit: bool = False) -> Record:
    audit = [AuditEntry(at=APPROVED, kind="extraction", field_path="", old=None, new=claims)]
    if with_edit:
        audit.append(AuditEntry(at=APPROVED, kind="edit", field_path="total", old="1", new="2"))
    return Record(
        id="r1", pack="receipt_checker", owner="alice", claims=claims, findings=[],
        model="m", prompt_version="v1", approved_at=APPROVED, audit=audit,
    )


def test_valid_record_becomes_row() -> None:
    rows, skipped = parse_records([make_record(CLAIMS, with_edit=True)])
    assert skipped == 0
    row = rows[0]
    assert (row.record_id, row.store, row.currency, row.total) == ("r1", "Warung Sari", "IDR", Decimal("55000"))
    assert (row.item_count, row.audit_entries, row.edits) == (2, 2, 1)
    assert row.lines[0].key == "nasi goreng"
    assert row.lines[0].unit_price == Decimal("25000")
    assert not row.lines[0].estimated_when
    assert [(l.line_total, l.position) for l in row.lines] == [(Decimal("50000"), 0), (Decimal("5000"), 1)]


def test_missing_date_uses_approved_at() -> None:
    rows, _ = parse_records([make_record({**CLAIMS, "date": None})])
    assert rows[0].date is None
    assert all(line.when == APPROVED and line.estimated_when for line in rows[0].lines)


def test_broken_claims_are_skipped_and_counted() -> None:
    good, bad = make_record(CLAIMS), make_record({"store": 5})
    rows, skipped = parse_records([bad, good])
    assert len(rows) == 1 and skipped == 1


def test_fullwidth_and_mixed_case_names_share_a_key() -> None:
    assert normalize_name("ＮＡＳＩ　Goreng") == normalize_name(" nasi goreng ") == "nasi goreng"


def test_special_characters_are_kept_as_text() -> None:
    assert normalize_name("<B>x</B>") == "<b>x</b>"
    assert normalize_name(" =1+1 ") == "=1+1"


@PROPS
@given(
    st.lists(records(), max_size=6),
    st.lists(records(), max_size=3),
)
def test_property_rows_are_faithful_and_accounted_for(good: list[Record], bad: list[Record]) -> None:
    """Feature: erp-dashboard, Property 3: Receipt rows are faithful and accounted for.

    **Validates: Requirements 2.2, 2.3, 2.6**
    """
    broken = [broken_record(r) for r in bad]
    mixed = [*good, *broken]
    rows, skipped = parse_records(mixed)
    assert len(rows) + skipped == len(mixed)
    assert skipped == len(broken)
    for row, record in zip(rows, good):
        assert row.record_id == record.id
        assert row.audit_entries == len(record.audit)
        assert row.edits == sum(1 for e in record.audit if e.kind == "edit")
        assert row.item_count == len(record.claims["items"]) == len(row.lines)
        assert (row.date is None) == (record.claims["date"] is None)
        for line in row.lines:
            assert line.when == (row.date or record.approved_at)
            assert line.estimated_when == (row.date is None)


@PROPS
@given(
    st.one_of(names, st.text(max_size=30)),
    st.sampled_from([" ", "\t", "\u3000", "\n"]),
    st.sampled_from(["", " ", "  \t"]),
)
def test_property_normalize_idempotent_and_variant_insensitive(s: str, ws: str, outer: str) -> None:
    """Feature: erp-dashboard, Property 5: Name normalization is idempotent and variant-insensitive.

    **Validates: Requirements 3.2**
    """
    key = normalize_name(s)
    assert normalize_name(key) == key
    assert normalize_name(f"{outer}{s}{outer}") == key
    assert normalize_name(ws.join(s.split())) == key


@PROPS
@given(st.text(string.ascii_letters + " ", max_size=30))
def test_property_normalize_ignores_ascii_case(s: str) -> None:
    """Feature: erp-dashboard, Property 5: Name normalization is idempotent and variant-insensitive.

    **Validates: Requirements 3.2**
    """
    assert normalize_name(s.upper()) == normalize_name(s.lower()) == normalize_name(s)
