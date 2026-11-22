"""Tests for ERP demo data (demo.py)."""
from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.receipt_checker.erp.demo import demo_records
from apps.receipt_checker.erp.products import movement
from apps.receipt_checker.erp.rows import DEMO_PACK, normalize_name, parse_records
from apps.receipt_checker.rules import RULES
from apps.receipt_checker.schema import ReceiptClaims
from core.models import RuleContext

UTC = timezone.utc
NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
SETTINGS = settings(max_examples=100, deadline=None)


def test_demo_has_ten_records_in_both_currencies() -> None:
    records = demo_records("alice", NOW)
    assert len(records) == 10
    rows, skipped = parse_records(records)
    assert skipped == 0
    assert {row.currency for row in rows} == {"IDR", "USD"}


def test_demo_has_a_correcting_edit() -> None:
    edits = [e for r in demo_records("alice", NOW) for e in r.audit if e.kind == "edit"]
    assert edits
    assert all(e.old != e.new for e in edits)


def test_nasi_goreng_movement_shows_a_trend() -> None:
    rows, _ = parse_records(demo_records("alice", NOW))
    points = movement(rows, normalize_name("Nasi goreng"), "IDR")
    assert len(points) == 6
    assert len({p.unit_price for p in points}) >= 2


# Feature: erp-dashboard, Property 16: Demo records are deterministic and valid
# **Validates: Requirements 7.2, 7.3, 7.5, 7.6, 7.10**
@SETTINGS
@given(
    owner=st.text(min_size=1, max_size=30),
    other=st.text(min_size=1, max_size=30),
    now=st.datetimes(
        min_value=datetime(2021, 1, 1), max_value=datetime(2090, 1, 1), timezones=st.just(UTC)
    ),
)
def test_demo_records_are_deterministic_and_valid(owner: str, other: str, now: datetime) -> None:
    first = demo_records(owner, now)
    assert first == demo_records(owner, now)
    assert all(r.pack == DEMO_PACK and r.owner == owner for r in first)
    assert len({r.id for r in first}) == len(first)
    if other != owner:
        assert not {r.id for r in first} & {r.id for r in demo_records(other, now)}
    ctx = RuleContext(now=now, history=())
    for record in first:
        claims = ReceiptClaims.model_validate(record.claims)
        assert [f for rule in RULES for f in rule(claims, ctx)] == []
