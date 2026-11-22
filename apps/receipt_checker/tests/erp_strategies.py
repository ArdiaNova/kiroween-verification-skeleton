"""Shared Hypothesis strategies for the ERP dashboard tests."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hypothesis import strategies as st
from apps.receipt_checker.schema import ReceiptClaims, ReceiptItem
from core.models import AuditEntry, Record

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)
SPECIAL = ["=1+1", "+cmd", "-x", "@sum", "<b>x</b>", "<script>alert(1)</script>", "a,b", 'q"q', "Ａｂｃ"]
_NAME_ALPHABET = st.characters(whitelist_categories=("Lu", "Ll", "Nd"), max_codepoint=0x24F)
_WORDS = st.text(_NAME_ALPHABET, min_size=1, max_size=8)
_SPACES = st.sampled_from([" ", "  ", "\t", "\u3000", "\u00a0"])

names = st.one_of(
    st.sampled_from(SPECIAL),
    st.builds(lambda a, s, b: f"{a}{s}{b}", _WORDS, _SPACES, _WORDS),
    _WORDS,
    _WORDS.map(str.upper),
    _WORDS.map(str.title),
    st.builds(lambda w, s: f"{s}{w}{s}", _WORDS, _SPACES),
)
currencies = st.sampled_from(["IDR", "USD"])
aware_datetimes = st.datetimes(
    min_value=datetime(2024, 1, 1), max_value=datetime(2027, 12, 31), timezones=st.just(timezone.utc)
)


def money(currency: str, high: int = 10_000_000) -> st.SearchStrategy[Decimal]:
    """Decimal amount with the currency's minor unit (IDR 0, USD 2 decimals)."""
    places = 0 if currency == "IDR" else 2
    return st.integers(1, high).map(lambda n: Decimal(n).scaleb(-places))


@st.composite
def items(draw: st.DrawFn, currency: str) -> ReceiptItem:
    qty = Decimal(draw(st.integers(1, 9)))
    price = draw(money(currency, 1_000_000))
    return ReceiptItem(name=draw(names), quantity=qty, unit_price=price, line_total=qty * price)


@st.composite
def claims(draw: st.DrawFn, currency: str | None = None) -> ReceiptClaims:
    cur = currency or draw(currencies)
    lines = draw(st.lists(items(cur), min_size=1, max_size=5))
    subtotal = sum((i.line_total for i in lines), Decimal(0))
    return ReceiptClaims(
        store=draw(names),
        currency=cur,
        date=draw(st.none() | aware_datetimes),
        items=lines,
        subtotal=subtotal,
        tax=None,
        total=subtotal,
    )


@st.composite
def audit_entries(draw: st.DrawFn, claim_dict: dict) -> list[AuditEntry]:
    start = draw(aware_datetimes)
    first = AuditEntry(at=start, kind="extraction", field_path="", old=None, new=claim_dict)
    edit_count = draw(st.integers(0, 3))
    edits = [
        AuditEntry(
            at=start + timedelta(minutes=i + 1),
            kind="edit",
            field_path=draw(st.sampled_from(["store", "total", "items.0.name"])),
            old=draw(names),
            new=draw(names),
        )
        for i in range(edit_count)
    ]
    return [first, *edits]


@st.composite
def records(draw: st.DrawFn, owner: str | None = None, pack: str = "receipt_checker") -> Record:
    parsed = draw(claims())
    data = parsed.model_dump(mode="json")
    return Record(
        id=draw(st.uuids().map(str)),
        pack=pack,
        owner=owner or draw(st.sampled_from(["alice", "bob", "carol"])),
        claims=data,
        findings=[],
        model="test-model",
        prompt_version="v1",
        approved_at=draw(aware_datetimes),
        audit=draw(audit_entries(data)),
    )


def broken_record(record: Record) -> Record:
    """Copy of `record` whose claims no longer validate against ReceiptClaims."""
    return record.model_copy(update={"claims": {"store": 1}})
