import json
import re
import string
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import apps.receipt_checker.rules as rules_module
import core.pack as pack_module
from apps.receipt_checker.pack import PACK
from apps.receipt_checker.rules import (
    MAX_AGE,
    MAX_FUTURE,
    MIN_PRICE_HISTORY,
    RULES,
    implausible_date,
    line_sum_matches_subtotal,
    possible_duplicate,
    qty_times_price_equals_line,
    subtotal_plus_tax_equals_total,
    unusual_price,
)
from apps.receipt_checker.schema import ReceiptClaims
from core.models import Finding, Record, RuleContext, Severity
from core.pack import register
from core.limits import Limits
from core.pipeline import PipelineContext, edit, start
from core.storage.sqlalchemy_store import SqlAlchemyStore
from tests.fakes import FakeClock, FakeLLMClient

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
CTX = RuleContext(now=NOW, history=[])
FAST = settings(max_examples=60, deadline=None)

BASE = {  # an IDR receipt: whole rupiah
    "store": "Warung Makan Sari",
    "currency": "IDR",
    "date": "2026-03-03T14:30:00+07:00",
    "items": [
        {"name": "Nasi goreng", "quantity": "2", "unit_price": "25000", "line_total": "50000"},
        {"name": "Es teh", "quantity": "1", "unit_price": "5000", "line_total": "5000"},
    ],
    "subtotal": "55000",
    "tax": "5500",
    "total": "60500",
}


def item(name="Nasi", quantity="1", unit_price="1000", line_total="1000") -> dict:
    return {"name": name, "quantity": quantity, "unit_price": unit_price, "line_total": line_total}


def make(**changes) -> ReceiptClaims:
    return ReceiptClaims.model_validate({**BASE, **changes})


def record(claims: ReceiptClaims, id: str = "h1", owner: str = "alice") -> Record:
    return Record(
        id=id, pack="receipt_checker", owner=owner, claims=claims.model_dump(mode="json"),
        findings=[], model="m", prompt_version="receipt-v1", approved_at=NOW,
    )


def junk_record(claims: dict, id: str = "bad") -> Record:
    return Record(id=id, pack="receipt_checker", owner="alice", claims=claims, findings=[],
                  model="m", prompt_version="receipt-v1", approved_at=NOW)


def history(*records: Record, now: datetime = NOW) -> RuleContext:
    return RuleContext(now=now, history=list(records))


def price_history(*prices: str, name: str = "Es teh", currency: str = "IDR", id_prefix: str = "p") -> list[Record]:
    """One earlier receipt per price, each on its own day so none is a duplicate."""
    return [
        record(make(currency=currency, items=[item(name, "1", p, p)], subtotal=p, tax=None, total=p,
                    date=f"2026-02-{10 + n:02d}T10:00:00+07:00"), id=f"{id_prefix}{n}")
        for n, p in enumerate(prices)
    ]


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


# ---- the rule list and general contract --------------------------------------------

NAMES = ["line_sum_matches_subtotal", "subtotal_plus_tax_equals_total", "qty_times_price_equals_line",
         "possible_duplicate", "unusual_price", "implausible_date"]


def test_the_six_rules_are_exported_in_the_design_order_and_set_on_the_pack() -> None:
    assert [rule.__name__ for rule in RULES] == NAMES
    assert PACK.rules == RULES


def test_a_clean_receipt_has_no_findings_from_any_rule() -> None:
    assert [f for rule in RULES for f in rule(make(), CTX)] == []


def test_every_finding_has_a_stable_rule_id_severity_message_and_string_evidence() -> None:
    claims = make(
        date="2020-01-01T10:00:00+07:00", subtotal="3", total="2",  # lines add up to 1, not 3
        items=[item("Es teh", "2", "5000", "1")],
    )
    ctx = history(record(claims, id="dup"), *price_history("100", "100", "100"), now=datetime(2026, 3, 4, tzinfo=timezone.utc))
    expected = {"line_sum_matches_subtotal": Severity.error, "subtotal_plus_tax_equals_total": Severity.error,
                "qty_times_price_equals_line": Severity.error, "possible_duplicate": Severity.warning,
                "unusual_price": Severity.warning, "implausible_date": Severity.warning}
    seen = {}
    for rule in RULES:
        for finding in rule(claims, ctx):
            assert finding.rule_id == rule.__name__
            assert finding.message.strip() and finding.evidence
            assert not any(isinstance(v, (float, Decimal)) for v in finding.evidence.values())
            seen[finding.rule_id] = finding.severity
    assert seen == expected


def test_rules_never_change_the_claims() -> None:
    claims = make(subtotal="1", total="2")
    before = claims.model_dump(mode="json")
    for rule in RULES:
        rule(claims, history(*price_history("5000", "5000", "5000")))
    assert claims.model_dump(mode="json") == before


def test_rule_source_is_pure() -> None:
    source = Path(rules_module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"datetime\.(now|utcnow)\(|time\.time\(|\bopen\(|print\(", source)
    assert not re.search(r"^\s*(import|from)\s+(os|sys|socket|requests|httpx|sqlalchemy|pathlib|random)\b",
                         source, re.M)
    assert not re.search(r"core\.(storage|session|llm|pipeline|limits)", source)
    assert "float(" not in source and "Decimal(0.1" not in source


# ---- line_sum_matches_subtotal --------------------------------------------------------


def test_line_sum_triggers_when_the_lines_do_not_add_up_to_the_subtotal() -> None:
    (finding,) = line_sum_matches_subtotal(make(subtotal="56000"), CTX)
    assert finding.rule_id == "line_sum_matches_subtotal" and finding.severity is Severity.error
    assert finding.evidence == {"currency": "IDR", "line_total_sum": "55000", "subtotal": "56000",
                                "difference": "1000", "item_count": 2, "tolerance": "0"}
    assert "55000" in finding.message and "56000" in finding.message


def test_line_sum_does_not_trigger_when_they_match() -> None:
    assert line_sum_matches_subtotal(make(), CTX) == []


def test_line_sum_is_skipped_when_the_subtotal_is_null_and_the_receipt_has_tax_or_other_charges() -> None:
    assert line_sum_matches_subtotal(make(subtotal=None), CTX) == []
    assert line_sum_matches_subtotal(make(subtotal=None, tax=None, other_charges="1000", items=[item(line_total="99")]), CTX) == []


def test_without_subtotal_tax_and_other_charges_the_lines_must_add_up_to_the_total() -> None:
    # a handwritten nota: 95000 + 48000 + 12000 = 155000, but the total says 130000
    nota = [item("daging ayam", "2.5", "38000", "95000"), item("bawang merah", "1.2", "40000", "48000"),
            item("cabe", "0.2", "60000", "12000")]
    (finding,) = line_sum_matches_subtotal(make(subtotal=None, tax=None, other_charges=None, items=nota, total="130000"), CTX)
    assert finding.message == "The line totals add up to 155000 IDR, but the total is 130000 IDR."
    assert finding.evidence == {"currency": "IDR", "line_total_sum": "155000", "total": "130000",
                                "difference": "-25000", "item_count": 3, "tolerance": "0"}
    assert line_sum_matches_subtotal(make(subtotal=None, tax=None, other_charges=None, items=nota, total="155000"), CTX) == []


def test_a_receipt_with_only_a_total_and_no_items_is_not_checked() -> None:
    assert line_sum_matches_subtotal(make(subtotal=None, tax=None, other_charges=None, items=[], total="5000"), CTX) == []


def test_a_null_subtotal_is_never_treated_as_zero() -> None:
    claims = make(subtotal=None, items=[item(line_total="55000")])
    assert line_sum_matches_subtotal(claims, CTX) == []  # 55000 vs "0" would have been flagged
    assert [f.rule_id for f in line_sum_matches_subtotal(make(subtotal="0"), CTX)] == ["line_sum_matches_subtotal"]


def test_a_subtotal_with_no_items_is_a_mismatch_because_nothing_adds_up_to_it() -> None:
    (finding,) = line_sum_matches_subtotal(make(items=[], subtotal="100"), CTX)
    assert finding.evidence["line_total_sum"] == "0" and finding.evidence["item_count"] == 0


@pytest.mark.parametrize(
    "lines,subtotal,mismatch",
    [
        (["50.5", "50"], "100.5", False),   # 51 + 50 = 101 and 100.5 -> 101
        (["50.5", "50"], "100.4", True),    # 100.4 -> 100, 101 != 100
        (["50.49", "50"], "100", False),    # 50.49 -> 50 (just below .5)
        (["50.5", "50.5"], "102", False),   # each line rounds up first: 51 + 51
        (["50.5", "50.5"], "101", True),    # the exact sum 101 is not used
        (["-2.5"], "-3", False),            # ties round away from zero for negatives too
        (["0.5"], "1", False),
        (["0.4"], "0", False),
    ],
)
def test_line_sum_rounds_half_up_to_whole_rupiah_before_comparing(lines, subtotal, mismatch) -> None:
    items = [item(f"i{n}", "1", v, v) for n, v in enumerate(lines)]
    found = line_sum_matches_subtotal(make(items=items, subtotal=subtotal), CTX)
    assert bool(found) == mismatch


def test_tolerance_is_an_explicit_constant_that_defaults_to_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    assert rules_module.TOLERANCE == Decimal("0")
    assert line_sum_matches_subtotal(make(subtotal="55001"), CTX) != []
    monkeypatch.setattr(rules_module, "TOLERANCE", Decimal("1"))
    assert line_sum_matches_subtotal(make(subtotal="55001"), CTX) == []
    assert line_sum_matches_subtotal(make(subtotal="55002"), CTX) != []


@FAST
@given(lines=st.lists(st.integers(-10**9, 10**9), min_size=1, max_size=8), delta=st.integers(-10**6, 10**6))
def test_line_sum_property_flags_exactly_the_non_zero_differences(lines: list[int], delta: int) -> None:
    items = [item(f"i{n}", "1", str(v), str(v)) for n, v in enumerate(lines)]
    assert line_sum_matches_subtotal(make(items=items, subtotal=str(sum(lines))), CTX) == []
    found = line_sum_matches_subtotal(make(items=items, subtotal=str(sum(lines) + delta)), CTX)
    assert len(found) == (delta != 0)
    if found:
        assert found[0].evidence["difference"] == str(delta) and found[0].severity is Severity.error


# ---- subtotal_plus_tax_equals_total ---------------------------------------------------


def test_subtotal_plus_tax_triggers_when_the_total_is_wrong() -> None:
    (finding,) = subtotal_plus_tax_equals_total(make(total="61000"), CTX)
    assert finding.rule_id == "subtotal_plus_tax_equals_total" and finding.severity is Severity.error
    assert finding.evidence == {"currency": "IDR", "subtotal": "55000", "tax": "5500", "other_charges": "0",
                                "expected_total": "60500", "total": "61000", "difference": "500",
                                "tolerance": "0"}
    assert "other charges" not in finding.message  # null other_charges is not mentioned


def test_subtotal_plus_tax_does_not_trigger_when_the_total_is_right() -> None:
    assert subtotal_plus_tax_equals_total(make(), CTX) == []


@pytest.mark.parametrize("changes", [{"subtotal": None}, {"tax": None}, {"subtotal": None, "tax": None}])
def test_subtotal_plus_tax_is_skipped_when_a_needed_value_is_null(changes) -> None:
    assert subtotal_plus_tax_equals_total(make(total="1", **changes), CTX) == []


def test_a_null_tax_with_a_subtotal_is_not_checked_against_the_total() -> None:
    # subtotal 55000 and total 99999 differ, but without a tax value nothing can be said
    assert subtotal_plus_tax_equals_total(make(tax=None, total="99999"), CTX) == []


def test_a_null_tax_is_never_treated_as_zero() -> None:
    assert subtotal_plus_tax_equals_total(make(tax=None, total="55000"), CTX) == []
    assert subtotal_plus_tax_equals_total(make(tax="0", total="60500"), CTX) != []


@pytest.mark.parametrize(
    "subtotal,tax,total,mismatch",
    [("100.5", "0.5", "102", False),   # 101 + 1
     ("100.4", "0.4", "100", False),   # 100 + 0
     ("100.4", "0.4", "101", True),    # each amount is rounded first: 100 + 0, not round(100.8)
     ("10.49", "0", "10", False), ("10.5", "0", "11", False), ("10.5", "0", "10", True)],
)
def test_subtotal_plus_tax_rounds_half_up_before_comparing(subtotal, tax, total, mismatch) -> None:
    claims = make(subtotal=subtotal, tax=tax, total=total)
    assert bool(subtotal_plus_tax_equals_total(claims, CTX)) == mismatch


@FAST
@given(subtotal=st.integers(0, 10**12), tax=st.integers(0, 10**12), delta=st.integers(-10**6, 10**6))
def test_subtotal_plus_tax_property(subtotal: int, tax: int, delta: int) -> None:
    ok = make(subtotal=str(subtotal), tax=str(tax), total=str(subtotal + tax))
    assert subtotal_plus_tax_equals_total(ok, CTX) == []
    found = subtotal_plus_tax_equals_total(make(subtotal=str(subtotal), tax=str(tax), total=str(subtotal + tax + delta)), CTX)
    assert len(found) == (delta != 0)
    if found:
        assert found[0].evidence["expected_total"] == str(subtotal + tax)
        assert found[0].evidence["difference"] == str(delta)


# ---- qty_times_price_equals_line ------------------------------------------------------


def test_qty_times_price_triggers_for_each_wrong_line() -> None:
    items = [item("A", "2", "25000", "50000"), item("B", "3", "1000", "3500"), item("C", "1", "10", "9")]
    findings = qty_times_price_equals_line(make(items=items), CTX)
    assert [f.evidence["item"] for f in findings] == ["B", "C"]
    assert findings[0].rule_id == "qty_times_price_equals_line" and findings[0].severity is Severity.error
    assert findings[0].evidence == {"currency": "IDR", "item_index": 1, "item": "B", "quantity": "3",
                                    "unit_price": "1000", "expected_line_total": "3000",
                                    "line_total": "3500", "tolerance": "0"}


def test_qty_times_price_does_not_trigger_when_every_line_is_right() -> None:
    assert qty_times_price_equals_line(make(), CTX) == []
    assert qty_times_price_equals_line(make(items=[]), CTX) == []


@pytest.mark.parametrize(
    "quantity,unit_price,line_total,mismatch",
    [
        ("0.5", "25001", "12501", False),   # 12500.5 rounds half up to 12501
        ("0.5", "25001", "12500", True),
        ("0.5", "25000", "12500", False),
        ("1.5", "3333", "5000", False),     # 4999.5 -> 5000
        ("1.5", "3333", "4999", True),
        ("1.5", "3332", "4998", False),     # exactly 4998
        ("0.333", "1000", "333", False),    # 333.0
        ("0.3334", "1000", "333", False),   # 333.4 -> 333
        ("0.3335", "1000", "334", False),   # 333.5 -> 334
        ("-2.5", "1", "-3", False),         # -2.5 rounds away from zero
    ],
)
def test_qty_times_price_rounds_half_up_at_the_boundary(quantity, unit_price, line_total, mismatch) -> None:
    claims = make(items=[item("x", quantity, unit_price, line_total)])
    assert bool(qty_times_price_equals_line(claims, CTX)) == mismatch


def test_qty_times_price_is_exact_for_large_amounts() -> None:
    big = "123456789012345678"
    claims = make(items=[item("x", "3", big, "370370367037037034")])
    assert qty_times_price_equals_line(claims, CTX) == []


@FAST
@given(milli=st.integers(1, 100_000), price=st.integers(1, 10**6), delta=st.integers(-1000, 1000))
def test_qty_times_price_property(milli: int, price: int, delta: int) -> None:
    quantity = str(Decimal(milli).scaleb(-3))
    expected = (Decimal(quantity) * price).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    ok = make(items=[item("x", quantity, str(price), str(expected))])
    assert qty_times_price_equals_line(ok, CTX) == []
    found = qty_times_price_equals_line(make(items=[item("x", quantity, str(price), str(expected + delta))]), CTX)
    assert len(found) == (delta != 0)
    if found:
        assert found[0].evidence["expected_line_total"] == str(expected)


# ---- possible_duplicate ---------------------------------------------------------------


def test_possible_duplicate_triggers_for_same_store_total_and_date() -> None:
    earlier = make(store="  WARUNG makan sari ", date="2026-03-03T09:00:00+07:00")
    (finding,) = possible_duplicate(make(), history(record(earlier, id="old-1")))
    assert finding.rule_id == "possible_duplicate" and finding.severity is Severity.warning
    assert finding.evidence == {"store": "Warung Makan Sari", "currency": "IDR", "total": "60500",
                                "date": "2026-03-03", "matching_record_ids": ["old-1"]}


def test_possible_duplicate_lists_every_matching_record() -> None:
    ctx = history(record(make(), id="a"), record(make(), id="b"), record(make(total="1", subtotal="1", tax=None), id="c"))
    (finding,) = possible_duplicate(make(), ctx)
    assert finding.evidence["matching_record_ids"] == ["a", "b"]


@pytest.mark.parametrize(
    "changes",
    [{"store": "Other Store"}, {"total": "60501"}, {"date": "2026-03-04T14:30:00+07:00"},
     {"date": "2026-03-02T14:30:00+07:00"}],
)
def test_possible_duplicate_does_not_trigger_when_store_total_or_date_differs(changes) -> None:
    assert possible_duplicate(make(), history(record(make(**changes)))) == []


def test_possible_duplicate_does_not_trigger_with_no_history() -> None:
    assert possible_duplicate(make(), CTX) == []


def test_the_calendar_date_is_the_printed_date_whatever_the_utc_offset() -> None:
    same_printed_day = make(date="2026-03-03T01:00:00+07:00")  # 2026-03-02 18:00 in UTC
    assert possible_duplicate(make(date="2026-03-03T23:00:00+07:00"), history(record(same_printed_day))) != []
    next_day = make(date="2026-03-04T00:10:00+07:00")
    assert possible_duplicate(make(date="2026-03-03T23:30:00+07:00"), history(record(next_day))) == []


def test_total_is_compared_after_rounding_to_whole_rupiah() -> None:
    earlier = make(total="60500.4", subtotal="55000", tax="5500")
    assert possible_duplicate(make(total="60500"), history(record(earlier))) != []
    assert possible_duplicate(make(total="60500"), history(record(make(total="60500.5")))) == []  # 60501


BAD_CLAIMS = [
    {},
    {"store": "Warung Makan Sari"},
    {**BASE, "total": 60500.5},                # a float is not valid money
    {**BASE, "date": "2026-03-03T14:30:00"},   # naive date
    {**BASE, "date": "not a date"},
    {**BASE, "extra": 1},
    {**BASE, "items": "none"},
]


@pytest.mark.parametrize("bad", BAD_CLAIMS)
def test_unparseable_history_records_are_skipped_not_fatal(bad: dict) -> None:
    ctx = history(junk_record(bad, id="bad"), record(make(), id="good"))
    (finding,) = possible_duplicate(make(), ctx)
    assert finding.evidence["matching_record_ids"] == ["good"]
    assert possible_duplicate(make(), history(junk_record(bad))) == []
    assert unusual_price(make(), history(junk_record(bad))) == []


_store_names = st.text(alphabet=string.ascii_letters + " ", min_size=1, max_size=12).filter(lambda s: s.strip())


@FAST
@given(
    store=_store_names,
    same_store=st.booleans(),
    padding=st.sampled_from(["", " ", "  \t"]),
    total=st.integers(1, 10**9),
    total_delta=st.sampled_from([0, 1, -1]),
    day=st.dates(min_value=datetime(2024, 1, 2).date(), max_value=datetime(2026, 1, 1).date()),
    day_shift=st.sampled_from([0, 1, -1]),
    hours=st.tuples(st.integers(0, 23), st.integers(0, 23)),
    offset=st.integers(-12, 14),
)
def test_possible_duplicate_property(store, same_store, padding, total, total_delta, day, day_shift, hours, offset) -> None:
    tz = timezone(timedelta(hours=offset))

    def when(d, hour) -> str:
        return datetime(d.year, d.month, d.day, hour, 0, tzinfo=tz).isoformat()

    current = make(store=store, total=str(total), subtotal=str(total), tax=None, date=when(day, hours[0]), items=[])
    other_store = store.swapcase() if same_store else store + "X"
    earlier = make(store=padding + other_store + padding, total=str(total + total_delta), subtotal="1", tax=None,
                   date=when(day + timedelta(days=day_shift), hours[1]), items=[])
    found = possible_duplicate(current, history(record(earlier)))
    assert bool(found) == (same_store and total_delta == 0 and day_shift == 0)


# ---- unusual_price --------------------------------------------------------------------


def priced(price: str, name: str = "Es teh", currency: str = "IDR") -> ReceiptClaims:
    return make(currency=currency, items=[item(name, "1", price, price)], subtotal=price, tax=None, total=price)


def test_unusual_price_triggers_for_a_price_above_twice_the_median() -> None:
    (finding,) = unusual_price(priced("10001"), history(*price_history("5000", "5000", "5000")))
    assert finding.rule_id == "unusual_price" and finding.severity is Severity.warning
    assert finding.evidence == {"currency": "IDR", "item_index": 0, "item": "Es teh", "unit_price": "10001",
                                "median_price": "5000", "earlier_price_count": 3, "direction": "higher",
                                "high_ratio": "2", "low_ratio": "0.5"}
    assert "unusually higher" in finding.message


def test_unusual_price_triggers_for_a_price_below_half_the_median() -> None:
    (finding,) = unusual_price(priced("2499"), history(*price_history("5000", "5000", "5000")))
    assert finding.evidence["direction"] == "lower"


def test_unusual_price_constants_are_stated() -> None:
    assert (rules_module.UNUSUAL_HIGH_RATIO, rules_module.UNUSUAL_LOW_RATIO, MIN_PRICE_HISTORY) == (
        Decimal("2"), Decimal("0.5"), 3)


@pytest.mark.parametrize("price", ["2500", "5000", "7500", "10000"])
def test_unusual_price_does_not_trigger_inside_the_band_edges_included(price: str) -> None:
    assert unusual_price(priced(price), history(*price_history("5000", "5000", "5000"))) == []


def test_unusual_price_needs_at_least_three_earlier_prices() -> None:
    assert unusual_price(priced("99999"), history(*price_history("5000", "5000"))) == []
    assert unusual_price(priced("99999"), CTX) == []
    assert unusual_price(priced("99999"), history(*price_history("5000", "5000", "5000"))) != []


def test_unusual_price_uses_the_median_so_one_outlier_does_not_hide_a_problem() -> None:
    ctx = history(*price_history("5000", "5000", "5000", "5000", "90000"))
    assert unusual_price(priced("20000"), ctx) != []   # the mean would be 22000
    assert unusual_price(priced("5500"), ctx) == []


def test_unusual_price_median_of_an_even_count_is_the_midpoint() -> None:
    (finding,) = unusual_price(priced("30001"), history(*price_history("10000", "10000", "20000", "20000")))
    assert finding.evidence["median_price"] == "15000"


def test_unusual_price_matches_item_names_ignoring_case_and_spaces() -> None:
    ctx = history(*price_history("5000", "5000", "5000", name="  ES TEH "))
    assert unusual_price(priced("20000", name="es teh"), ctx) != []
    assert unusual_price(priced("20000", name="Kopi"), ctx) == []


def test_unusual_price_collects_prices_across_items_and_receipts() -> None:
    many = record(make(items=[item("Es teh", "1", "5000", "5000")] * 3, subtotal="15000", tax=None, total="15000"))
    assert unusual_price(priced("20000"), history(many)) != []


def test_unusual_price_checks_each_item_and_ignores_blank_names() -> None:
    claims = make(items=[item("Es teh", "1", "20000", "20000"), item("Kopi", "1", "100", "100"),
                         item("  ", "1", "20000", "20000")])
    ctx = history(*price_history("5000", "5000", "5000"), *price_history("100", "100", "100", name="  "))
    findings = unusual_price(claims, ctx)
    assert [(f.evidence["item_index"], f.evidence["direction"]) for f in findings] == [(0, "higher")]


def test_unusual_price_skips_a_zero_median() -> None:
    assert unusual_price(priced("5000"), history(*price_history("0", "0", "0"))) == []


def test_unusual_price_compares_whole_rupiah() -> None:
    assert unusual_price(priced("10000.4"), history(*price_history("5000", "5000", "5000"))) == []
    assert unusual_price(priced("10000.5"), history(*price_history("5000", "5000", "5000"))) != []


@FAST
@given(median=st.integers(1000, 10**6), count=st.integers(0, 6), price=st.integers(0, 3 * 10**6))
def test_unusual_price_property(median: int, count: int, price: int) -> None:
    ctx = history(*price_history(*[str(median)] * count))
    found = unusual_price(priced(str(price)), ctx)
    outside = price > 2 * median or price * 2 < median
    assert bool(found) == (count >= MIN_PRICE_HISTORY and outside)
    if found:
        assert found[0].evidence["direction"] == ("higher" if price > median else "lower")


# ---- implausible_date -------------------------------------------------------------------


def dated(moment: datetime) -> ReceiptClaims:
    return make(date=moment.isoformat())


def test_implausible_date_triggers_for_a_future_date() -> None:
    (finding,) = implausible_date(dated(NOW + timedelta(days=2)), CTX)
    assert finding.rule_id == "implausible_date" and finding.severity is Severity.warning
    assert finding.evidence == {
        "date": "2026-03-06T12:00:00+00:00", "now": "2026-03-04T12:00:00+00:00",
        "latest_allowed": "2026-03-05T12:00:00+00:00", "earliest_allowed": (NOW - MAX_AGE).isoformat(),
    }
    assert "future" in finding.message


def test_implausible_date_triggers_for_a_date_older_than_five_years() -> None:
    (finding,) = implausible_date(dated(NOW - timedelta(days=2000)), CTX)
    assert "five years" in finding.message


def test_implausible_date_does_not_trigger_for_a_normal_date() -> None:
    assert implausible_date(make(), CTX) == []
    assert implausible_date(dated(NOW), CTX) == []


def test_implausible_date_boundaries_are_inclusive() -> None:
    assert implausible_date(dated(NOW + MAX_FUTURE), CTX) == []
    assert implausible_date(dated(NOW + MAX_FUTURE + timedelta(seconds=1)), CTX) != []
    assert implausible_date(dated(NOW - MAX_AGE), CTX) == []
    assert implausible_date(dated(NOW - MAX_AGE - timedelta(seconds=1)), CTX) != []
    assert MAX_FUTURE == timedelta(days=1) and timedelta(days=1825) < MAX_AGE <= timedelta(days=1827)


def test_implausible_date_uses_ctx_now_not_the_real_clock() -> None:
    old = dated(datetime(2020, 1, 1, tzinfo=timezone.utc))
    assert implausible_date(old, history(now=datetime(2021, 1, 1, tzinfo=timezone.utc))) == []
    assert implausible_date(old, history(now=datetime(2030, 1, 1, tzinfo=timezone.utc))) != []


def test_implausible_date_compares_instants_across_offsets() -> None:
    edge = (NOW + MAX_FUTURE).astimezone(timezone(timedelta(hours=7)))
    assert implausible_date(make(date=edge.isoformat()), CTX) == []
    assert implausible_date(make(date=(edge + timedelta(seconds=1)).isoformat()), CTX) != []


_MAX_AGE_SECONDS = int(MAX_AGE.total_seconds())


@FAST
@given(seconds=st.one_of(
    st.integers(-2 * _MAX_AGE_SECONDS, 3 * 86400),
    st.sampled_from([86400, 86401, 86399, -_MAX_AGE_SECONDS, -_MAX_AGE_SECONDS - 1, -_MAX_AGE_SECONDS + 1]),
))
def test_implausible_date_property(seconds: int) -> None:
    found = implausible_date(dated(NOW + timedelta(seconds=seconds)), CTX)
    assert bool(found) == (seconds > 86400 or seconds < -_MAX_AGE_SECONDS)


# ---- end to end through core.pipeline.start ---------------------------------------------


def pipeline(payload: dict, *records: Record) -> PipelineContext:
    register(PACK)
    store = SqlAlchemyStore("sqlite://")
    for saved in records:
        store.save(saved)
    client = FakeLLMClient([json.dumps(payload)], model="fake-1")
    return PipelineContext.build(store, client, limits=Limits(100, 1000), clock=FakeClock(NOW))


def run(payload: dict, *records: Record, visitor: str = "alice"):
    return start(pipeline(payload, *records), "receipt_checker", text="struk", visitor_id=visitor)


def ids(review) -> list[str]:
    return [f.rule_id for f in review.findings]


def test_pipeline_a_clean_receipt_has_no_findings() -> None:
    review = run(BASE)
    assert review.findings == [] and review.pack == "receipt_checker" and review.owner == "alice"


def test_pipeline_finds_the_planted_arithmetic_errors() -> None:
    payload = {**BASE, "total": "61000", "items": [
        BASE["items"][0], {"name": "Es teh", "quantity": "1", "unit_price": "5000", "line_total": "6000"}]}
    review = run(payload)
    assert ids(review) == ["line_sum_matches_subtotal", "subtotal_plus_tax_equals_total",
                           "qty_times_price_equals_line"]
    by_id = {f.rule_id: f for f in review.findings}
    assert by_id["line_sum_matches_subtotal"].evidence["line_total_sum"] == "56000"
    assert by_id["subtotal_plus_tax_equals_total"].evidence["expected_total"] == "60500"
    assert by_id["qty_times_price_equals_line"].evidence["item"] == "Es teh"
    assert all(f.severity is Severity.error for f in review.findings)


def test_pipeline_null_subtotal_and_tax_check_the_lines_against_the_total() -> None:
    assert run({**BASE, "subtotal": None, "tax": None, "total": "55000"}).findings == []  # 50000 + 5000
    assert ids(run({**BASE, "subtotal": None, "tax": None, "total": "1"})) == ["line_sum_matches_subtotal"]


def test_pipeline_flags_a_future_date_using_the_injected_clock() -> None:
    review = run({**BASE, "date": "2031-03-04T10:00:00+07:00"})
    assert ids(review) == ["implausible_date"]


def test_pipeline_flags_a_duplicate_of_the_same_owners_saved_receipt() -> None:
    saved = record(make(), id="saved-1", owner="alice")
    review = run(BASE, saved)
    assert ids(review) == ["possible_duplicate"]
    assert review.findings[0].evidence["matching_record_ids"] == ["saved-1"]


def test_pipeline_history_of_another_owner_is_not_used() -> None:
    assert run(BASE, record(make(), id="bobs", owner="bob"), visitor="alice").findings == []


def test_pipeline_flags_an_unusual_price_from_saved_history() -> None:
    saved = [Record(**{**r.model_dump(), "owner": "alice"}) for r in price_history("5000", "5000", "5000")]
    review = run(priced("15000").model_dump(mode="json"), *saved)
    assert ids(review) == ["unusual_price"]
    assert review.findings[0].evidence["direction"] == "higher"
    assert review.findings[0].evidence["median_price"] == "5000"


def test_pipeline_survives_a_bad_record_in_the_history() -> None:
    bad = junk_record({"store": 5}, id="bad")
    review = run(BASE, bad, record(make(), id="good"))
    assert ids(review) == ["possible_duplicate"]
    assert review.findings[0].evidence["matching_record_ids"] == ["good"]


# ---- currencies: IDR rounds to whole rupiah, USD to the cent -----------------------------

USD = {  # a correct USD receipt with cents: 12.49 + 12.49 = 24.98, plus 1.75 tax = 26.73
    "store": "Corner Cafe",
    "currency": "USD",
    "date": "2026-03-03T10:00:00+00:00",
    "items": [item("Latte", "1", "12.49", "12.49"), item("Mocha", "1", "12.49", "12.49")],
    "subtotal": "24.98",
    "tax": "1.75",
    "total": "26.73",
}


def make_usd(**changes) -> ReceiptClaims:
    return ReceiptClaims.model_validate({**USD, **changes})


def strip_currency(saved: Record) -> Record:
    """The same Record as an older one saved before the currency field existed."""
    claims = {k: v for k, v in saved.claims.items() if k != "currency"}
    return Record(**{**saved.model_dump(), "claims": claims})


def test_minor_units_cover_exactly_the_currencies_the_schema_allows() -> None:
    from typing import get_args

    assert rules_module.MINOR_UNIT_DIGITS == {"IDR": 0, "USD": 2}
    assert set(rules_module.MINOR_UNIT_DIGITS) == set(get_args(ReceiptClaims.model_fields["currency"].annotation))


def test_a_correct_usd_receipt_with_cents_has_no_findings() -> None:
    assert [f for rule in RULES for f in rule(make_usd(), CTX)] == []


def test_usd_quantity_times_price_with_cents_is_exact() -> None:
    claims = make_usd(items=[item("Latte", "2", "12.49", "24.98")], tax="0", total="24.98")
    assert [f for rule in RULES for f in rule(claims, CTX)] == []


@pytest.mark.parametrize("total,difference", [("26.74", "0.01"), ("26.72", "-0.01"), ("27.73", "1.00")])
def test_a_usd_total_that_is_off_by_a_cent_or_more_is_flagged(total: str, difference: str) -> None:
    (finding,) = subtotal_plus_tax_equals_total(make_usd(total=total), CTX)
    assert finding.severity is Severity.error
    assert finding.evidence == {"currency": "USD", "subtotal": "24.98", "tax": "1.75", "other_charges": "0.00",
                                "expected_total": "26.73", "total": total, "difference": difference,
                                "tolerance": "0.00"}
    assert "26.73 USD" in finding.message and f"{total} USD" in finding.message


def test_a_usd_subtotal_off_by_one_cent_is_flagged() -> None:
    (finding,) = line_sum_matches_subtotal(make_usd(subtotal="24.99"), CTX)
    assert finding.evidence == {"currency": "USD", "line_total_sum": "24.98", "subtotal": "24.99",
                                "difference": "0.01", "item_count": 2, "tolerance": "0.00"}


def test_a_usd_line_total_off_by_one_cent_is_flagged() -> None:
    (finding,) = qty_times_price_equals_line(make_usd(items=[item("Latte", "1", "12.49", "12.50")]), CTX)
    assert finding.evidence["currency"] == "USD"
    assert (finding.evidence["expected_line_total"], finding.evidence["line_total"]) == ("12.49", "12.50")


def test_every_arithmetic_finding_names_the_currency() -> None:
    for claims, expected in ((make_usd(subtotal="1", total="2", items=[item("x", "1", "5", "6")]), "USD"),
                             (make(subtotal="1", total="2", items=[item("x", "1", "5", "6")]), "IDR")):
        findings = [f for rule in RULES[:3] for f in rule(claims, CTX)]
        assert len(findings) == 3 and {f.evidence["currency"] for f in findings} == {expected}


def test_idr_still_rounds_to_whole_rupiah_and_usd_to_the_cent() -> None:
    items = [item("x", "1", "100.0", "100.0")]
    assert line_sum_matches_subtotal(make(currency="IDR", items=items, subtotal="100.4"), CTX) == []
    (finding,) = line_sum_matches_subtotal(make(currency="USD", items=items, subtotal="100.4"), CTX)
    assert finding.evidence["difference"] == "0.40"
    assert line_sum_matches_subtotal(make(currency="IDR", items=items, subtotal="100.5"), CTX) != []  # 101


@pytest.mark.parametrize(
    "line_total,subtotal,mismatch",
    [
        ("10.005", "10.01", False),    # the half cent rounds up
        ("10.005", "10.00", True),
        ("10.004", "10.00", False),    # just below the half cent rounds down
        ("10.004", "10.01", True),
        ("-10.005", "-10.01", False),  # ties round away from zero for negatives too
        ("0.005", "0.01", False),
        ("0.004", "0.00", False),
        ("12.4949", "12.49", False),
        ("12.495", "12.50", False),
    ],
)
def test_usd_rounds_half_up_at_the_half_cent(line_total: str, subtotal: str, mismatch: bool) -> None:
    claims = make(currency="USD", items=[item("x", "1", line_total, line_total)], subtotal=subtotal)
    assert bool(line_sum_matches_subtotal(claims, CTX)) == mismatch


@pytest.mark.parametrize(
    "quantity,unit_price,line_total,mismatch",
    [("3", "3.335", "10.01", False), ("3", "3.335", "10.00", True),   # 10.005
     ("0.5", "0.01", "0.01", False), ("0.5", "0.01", "0.00", True),   # 0.005
     ("2", "1.115", "2.23", False), ("1", "1.005", "1.01", False), ("1", "1.004", "1.00", False)],
)
def test_usd_quantity_times_price_rounds_half_up_at_the_half_cent(quantity, unit_price, line_total, mismatch) -> None:
    claims = make(currency="USD", items=[item("x", quantity, unit_price, line_total)])
    assert bool(qty_times_price_equals_line(claims, CTX)) == mismatch


@pytest.mark.parametrize("total,mismatch", [("10.02", False), ("10.01", True), ("10.03", True)])
def test_usd_subtotal_plus_tax_rounds_each_amount_to_the_cent_first(total: str, mismatch: bool) -> None:
    claims = make(currency="USD", subtotal="10.005", tax="0.005", total=total)  # 10.01 + 0.01
    assert bool(subtotal_plus_tax_equals_total(claims, CTX)) == mismatch


def test_the_tolerance_counts_minor_units_so_one_means_one_cent_for_usd(monkeypatch: pytest.MonkeyPatch) -> None:
    assert rules_module.TOLERANCE == Decimal("0")
    assert subtotal_plus_tax_equals_total(make_usd(total="26.74"), CTX) != []
    monkeypatch.setattr(rules_module, "TOLERANCE", Decimal("1"))
    assert subtotal_plus_tax_equals_total(make_usd(total="26.74"), CTX) == []     # one cent allowed
    assert subtotal_plus_tax_equals_total(make_usd(total="26.75"), CTX) != []     # two cents is not
    assert subtotal_plus_tax_equals_total(make(total="60501"), CTX) == []         # one rupiah allowed
    assert subtotal_plus_tax_equals_total(make(total="60502"), CTX) != []


# ---- history never mixes currencies --------------------------------------------------


def test_a_usd_receipt_never_matches_an_idr_history_record_with_the_same_store_and_total() -> None:
    idr, usd = make(currency="IDR"), make(currency="USD")  # same store, total 60500, date
    assert possible_duplicate(usd, history(record(idr))) == []
    assert possible_duplicate(idr, history(record(usd))) == []
    (finding,) = possible_duplicate(usd, history(record(usd, id="u"), record(idr, id="i")))
    assert finding.evidence["matching_record_ids"] == ["u"] and finding.evidence["currency"] == "USD"


def test_a_usd_duplicate_needs_the_same_amount_to_the_cent() -> None:
    assert possible_duplicate(make_usd(), history(record(make_usd(), id="same"))) != []
    assert possible_duplicate(make_usd(), history(record(make_usd(total="26.74")))) == []


def test_unusual_price_ignores_history_in_the_other_currency() -> None:
    idr_history = history(*price_history("5000", "5000", "5000", currency="IDR"))
    assert unusual_price(priced("20000", currency="USD"), idr_history) == []
    assert unusual_price(priced("20000", currency="IDR"), idr_history) != []
    usd_history = history(*price_history("5.00", "5.00", "5.00", currency="USD"))
    assert unusual_price(priced("20000", currency="IDR"), usd_history) == []
    (finding,) = unusual_price(priced("20.00", currency="USD"), usd_history)
    assert finding.evidence["currency"] == "USD" and finding.evidence["median_price"] == "5.00"
    assert finding.evidence["unit_price"] == "20.00" and "20.00 USD" in finding.message


def test_unusual_price_counts_only_same_currency_prices_towards_the_minimum() -> None:
    mixed = history(*price_history("5.00", "5.00", currency="USD"),
                    *price_history("5000", "5000", "5000", currency="IDR", id_prefix="r"))
    assert unusual_price(priced("20.00", currency="USD"), mixed) == []   # only 2 USD prices
    assert unusual_price(priced("20000", currency="IDR"), mixed) != []   # 3 IDR prices


def test_usd_prices_are_compared_to_the_cent() -> None:
    usd_history = history(*price_history("5.00", "5.00", "5.00", currency="USD"))
    assert unusual_price(priced("10.00", currency="USD"), usd_history) == []     # exactly 2x
    assert unusual_price(priced("10.004", currency="USD"), usd_history) == []    # rounds to 10.00
    assert unusual_price(priced("10.005", currency="USD"), usd_history) != []    # rounds to 10.01
    assert unusual_price(priced("2.50", currency="USD"), usd_history) == []      # exactly 0.5x
    assert unusual_price(priced("2.49", currency="USD"), usd_history) != []


def test_a_history_record_without_a_currency_is_read_as_usd() -> None:
    old = strip_currency(record(make_usd(), id="old"))
    assert "currency" not in old.claims
    (finding,) = possible_duplicate(make_usd(), history(old))
    assert finding.evidence["matching_record_ids"] == ["old"] and finding.evidence["currency"] == "USD"
    assert possible_duplicate(make(currency="IDR", store="Corner Cafe", total="26.73"), history(old)) == []


def test_unusual_price_reads_history_without_a_currency_as_usd() -> None:
    old = [strip_currency(r) for r in price_history("5.00", "5.00", "5.00", currency="USD")]
    assert all("currency" not in r.claims for r in old)
    assert unusual_price(priced("20.00", currency="USD"), history(*old)) != []
    assert unusual_price(priced("20.00", currency="IDR"), history(*old)) == []


@FAST
@given(cents=st.lists(st.integers(-10**9, 10**9), max_size=8))
def test_a_usd_receipt_whose_items_sum_exactly_to_its_subtotal_never_gets_a_line_sum_finding(cents: list[int]) -> None:
    def dollars(amount: int) -> str:
        return str(Decimal(amount).scaleb(-2))

    items = [item(f"i{n}", "1", dollars(c), dollars(c)) for n, c in enumerate(cents)]
    claims = make(currency="USD", items=items, subtotal=dollars(sum(cents)))
    assert line_sum_matches_subtotal(claims, CTX) == []


@FAST
@given(subtotal=st.integers(0, 10**10), tax=st.integers(0, 10**10), delta=st.integers(-1000, 1000))
def test_usd_subtotal_plus_tax_flags_exactly_the_differences_of_a_cent_or_more(subtotal: int, tax: int, delta: int) -> None:
    def dollars(amount: int) -> str:
        return str(Decimal(amount).scaleb(-2))

    claims = make(currency="USD", subtotal=dollars(subtotal), tax=dollars(tax), total=dollars(subtotal + tax + delta))
    found = subtotal_plus_tax_equals_total(claims, CTX)
    assert len(found) == (delta != 0)
    if found:
        assert found[0].evidence["difference"] == dollars(delta) and found[0].evidence["currency"] == "USD"


# ---- end to end, both currencies -----------------------------------------------------


def test_pipeline_a_correct_usd_receipt_is_clean() -> None:
    review = run(USD)
    assert review.findings == [] and review.claims["currency"] == "USD"


def test_pipeline_a_usd_total_one_cent_off_is_flagged_with_its_currency() -> None:
    review = run({**USD, "total": "26.74"})
    assert ids(review) == ["subtotal_plus_tax_equals_total"]
    assert review.findings[0].evidence["currency"] == "USD" and review.findings[0].evidence["difference"] == "0.01"


def test_pipeline_the_currency_defaults_to_usd_when_the_model_leaves_it_out() -> None:
    review = run({k: v for k, v in USD.items() if k != "currency"})
    assert review.claims["currency"] == "USD" and review.findings == []


def test_pipeline_an_idr_receipt_is_still_rounded_to_whole_rupiah() -> None:
    payload = {**BASE, "subtotal": "55000.4", "tax": "5500.4", "total": "60500"}  # 55000 + 5500 = 60500
    assert run(payload).findings == []
    assert ids(run({**payload, "currency": "USD"})) == ["line_sum_matches_subtotal", "subtotal_plus_tax_equals_total"]


def test_pipeline_a_usd_receipt_is_not_a_duplicate_of_an_idr_record_with_the_same_total() -> None:
    saved = record(make(currency="IDR"), id="idr-1")
    assert run({**BASE, "currency": "USD"}, saved).findings == []
    assert ids(run({**BASE, "currency": "IDR"}, saved)) == ["possible_duplicate"]


# ---- other_charges: service charge, discounts, and rounding -----------------------------


def charged(subtotal: str, other: str | None, tax: str, total: str, **changes) -> ReceiptClaims:
    """An IDR receipt with one item that adds up to the subtotal."""
    items = [item("Menu", "1", subtotal, subtotal)]
    return make(items=items, subtotal=subtotal, other_charges=other, tax=tax, total=total, **changes)


def every_finding(claims: ReceiptClaims) -> list[Finding]:
    return [f for rule in RULES for f in rule(claims, CTX)]


def test_a_correct_idr_receipt_with_a_service_charge_and_tax_raises_no_finding() -> None:
    assert every_finding(charged("100000", "5000", "10500", "115500")) == []


@pytest.mark.parametrize(
    "subtotal,other,tax,total",
    [
        ("100000", "-10000", "9000", "99000"),   # a discount
        ("75000", "-250", "8250", "83000"),      # a rounding line down
        ("75000", "50", "8250", "83300"),        # a rounding line up
        ("100000", "3000", "10300", "113300"),   # service 5000 and discount -2000, already netted
        ("100000", "0", "10000", "110000"),      # printed, but zero
    ],
)
def test_correct_idr_receipts_with_a_discount_or_a_rounding_line_raise_no_finding(subtotal, other, tax, total) -> None:
    assert every_finding(charged(subtotal, other, tax, total)) == []


def test_a_correct_usd_receipt_with_a_negative_discount_in_cents_raises_no_finding() -> None:
    claims = make(currency="USD", items=[item("Menu", "1", "50.00", "50.00")], subtotal="50.00",
                  other_charges="-4.75", tax="3.62", total="48.87")
    assert every_finding(claims) == []


def test_a_wrong_total_with_other_charges_is_flagged_with_the_right_difference() -> None:
    (finding,) = subtotal_plus_tax_equals_total(charged("100000", "5000", "10500", "115000"), CTX)
    assert finding.rule_id == "subtotal_plus_tax_equals_total" and finding.severity is Severity.error
    assert finding.evidence == {"currency": "IDR", "subtotal": "100000", "tax": "10500", "other_charges": "5000",
                                "expected_total": "115500", "total": "115000", "difference": "-500",
                                "tolerance": "0"}
    assert "plus other charges 5000 IDR" in finding.message and "115500 IDR" in finding.message


def test_a_wrong_usd_total_with_a_negative_discount_is_flagged_in_cents() -> None:
    claims = make(currency="USD", items=[item("Menu", "1", "50.00", "50.00")], subtotal="50.00",
                  other_charges="-4.75", tax="3.62", total="48.97")
    (finding,) = subtotal_plus_tax_equals_total(claims, CTX)
    assert finding.evidence["other_charges"] == "-4.75" and finding.evidence["expected_total"] == "48.87"
    assert finding.evidence["difference"] == "0.10" and "plus other charges -4.75 USD" in finding.message


def test_the_same_receipt_without_other_charges_is_flagged_so_the_field_matters() -> None:
    (finding,) = subtotal_plus_tax_equals_total(charged("100000", None, "10500", "115500"), CTX)
    assert finding.evidence["difference"] == "5000" and finding.evidence["other_charges"] == "0"
    assert "other charges" not in finding.message


def test_a_printed_zero_is_mentioned_but_a_null_is_not() -> None:
    (zero,) = subtotal_plus_tax_equals_total(charged("100000", "0", "10500", "115500"), CTX)
    assert "plus other charges 0 IDR" in zero.message and zero.evidence["other_charges"] == "0"


def test_a_null_other_charges_behaves_exactly_as_before() -> None:
    assert subtotal_plus_tax_equals_total(make(), CTX) == []
    assert subtotal_plus_tax_equals_total(make(other_charges=None), CTX) == []
    missing, null = make(total="61000"), make(total="61000", other_charges=None)
    assert subtotal_plus_tax_equals_total(missing, CTX) == subtotal_plus_tax_equals_total(null, CTX) != []


@pytest.mark.parametrize("changes", [{"tax": None}, {"subtotal": None}, {"tax": None, "subtotal": None}])
def test_a_null_tax_or_subtotal_still_skips_the_rule_even_when_other_charges_is_set(changes) -> None:
    assert subtotal_plus_tax_equals_total(make(other_charges="5000", total="1", **changes), CTX) == []


@pytest.mark.parametrize(
    "currency,other,total",
    [("IDR", "0.5", "101"), ("IDR", "-0.5", "99"), ("IDR", "0.4", "100"), ("IDR", "-0.4", "100"),
     ("USD", "0.005", "10.01"), ("USD", "-0.005", "9.99"), ("USD", "0.004", "10.00"), ("USD", "-0.004", "10.00")],
)
def test_other_charges_is_rounded_half_up_to_the_minor_unit_before_comparing(currency, other, total) -> None:
    base = "10.00" if currency == "USD" else "100"
    tax = "0.00" if currency == "USD" else "0"
    claims = make(currency=currency, items=[item("x", "1", base, base)], subtotal=base, tax=tax,
                  other_charges=other, total=total)
    assert subtotal_plus_tax_equals_total(claims, CTX) == []


def test_other_charges_is_not_part_of_the_line_sum_or_the_item_rules() -> None:
    # a subtotal that already includes the service charge is a mismatch with the item lines
    claims = make(items=[item("Menu", "1", "100000", "100000")], subtotal="105000", tax="10500",
                  other_charges="5000", total="115500")
    (finding,) = line_sum_matches_subtotal(claims, CTX)
    assert finding.evidence["line_total_sum"] == "100000" and finding.evidence["difference"] == "5000"
    assert qty_times_price_equals_line(claims, CTX) == []


def test_the_rule_keeps_its_name_and_its_docstring_names_other_charges() -> None:
    assert subtotal_plus_tax_equals_total.__name__ == "subtotal_plus_tax_equals_total"
    assert "other_charges" in (subtotal_plus_tax_equals_total.__doc__ or "")
    assert [rule.__name__ for rule in RULES] == NAMES


def amount(minor_units: int, currency: str) -> str:
    return str(minor_units) if currency == "IDR" else str(Decimal(minor_units).scaleb(-2))


@FAST
@given(
    currency=st.sampled_from(["IDR", "USD"]),
    subtotal=st.integers(0, 10**10),
    tax=st.integers(0, 10**10),
    other=st.integers(-10**9, 10**9),
    other_printed=st.booleans(),
    delta=st.sampled_from([0, 0, 1, -1, 100, -2500]),
)
def test_a_total_equal_to_subtotal_plus_tax_plus_other_charges_is_never_flagged(
    currency: str, subtotal: int, tax: int, other: int, other_printed: bool, delta: int
) -> None:
    other = other if other_printed else 0  # a null other_charges counts as zero

    def receipt(total: int) -> ReceiptClaims:
        return make(currency=currency, items=[], subtotal=amount(subtotal, currency), tax=amount(tax, currency),
                    other_charges=amount(other, currency) if other_printed else None, total=amount(total, currency))

    expected = subtotal + tax + other
    assert subtotal_plus_tax_equals_total(receipt(expected), CTX) == []
    found = subtotal_plus_tax_equals_total(receipt(expected + delta), CTX)
    assert len(found) == (delta != 0)
    if found:
        assert found[0].evidence["difference"] == amount(delta, currency)
        assert found[0].evidence["other_charges"] == amount(other, currency)
        assert ("other charges" in found[0].message) == other_printed


def service_payload(total: str = "115500", other: str | None = "5000") -> dict:
    items = [{"name": "Menu", "quantity": "1", "unit_price": "100000", "line_total": "100000"}]
    return {**BASE, "items": items, "subtotal": "100000", "tax": "10500", "other_charges": other, "total": total}


def test_pipeline_a_service_charge_receipt_is_clean_and_keeps_other_charges_as_a_string() -> None:
    review = run(service_payload())
    assert review.findings == [] and review.claims["other_charges"] == "5000"


def test_pipeline_a_wrong_total_with_a_service_charge_is_flagged() -> None:
    review = run(service_payload(total="115000"))
    assert ids(review) == ["subtotal_plus_tax_equals_total"]
    assert review.findings[0].evidence["difference"] == "-500"


def test_pipeline_the_user_can_fix_a_missed_service_charge_by_editing_other_charges() -> None:
    ctx = pipeline(service_payload(other=None))
    review = start(ctx, "receipt_checker", text="struk", visitor_id="alice")
    assert ids(review) == ["subtotal_plus_tax_equals_total"] and review.claims["other_charges"] is None
    fixed = edit(ctx, review.id, {"other_charges": "5000"}, visitor_id="alice")
    assert fixed.findings == [] and fixed.claims["other_charges"] == "5000"
    assert [(e.field_path, e.old, e.new) for e in fixed.edits] == [("other_charges", None, "5000")]


# ---- receipts with no printed date ---------------------------------------------------------------
def test_a_receipt_without_a_date_never_triggers_the_date_rule() -> None:
    assert implausible_date(make(date=None), CTX) == []


def test_a_receipt_without_a_date_is_never_a_possible_duplicate_and_does_not_match_dated_history() -> None:
    dated = make()
    undated = make(date=None)
    assert possible_duplicate(undated, RuleContext(now=NOW, history=[record(dated), record(undated, id="h2")])) == []
    # a dated receipt is not matched against an earlier receipt that has no date either
    assert possible_duplicate(dated, RuleContext(now=NOW, history=[record(undated)])) == []


def test_a_dated_duplicate_is_still_found_next_to_undated_history() -> None:
    dated = make()
    history = [record(make(date=None), id="u1"), record(dated, id="d1")]
    (finding,) = possible_duplicate(dated, RuleContext(now=NOW, history=history))
    assert finding.evidence["matching_record_ids"] == ["d1"]


def test_every_rule_runs_on_a_receipt_without_a_date() -> None:
    claims = make(date=None)
    for rule in RULES:
        assert isinstance(rule(claims, CTX), list)


@FAST
@given(st.datetimes(min_value=datetime(2000, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(timezone.utc)))
def test_no_date_never_gives_a_date_or_duplicate_finding_whatever_the_history_dates_are(moment) -> None:
    history = [record(make(date=moment.isoformat()), id="h")]
    ctx = RuleContext(now=NOW, history=history)
    undated = make(date=None)
    assert implausible_date(undated, ctx) == [] and possible_duplicate(undated, ctx) == []


@given(lines=st.lists(st.integers(-10**9, 10**9), min_size=1, max_size=8), delta=st.integers(-10**6, 10**6))
def test_line_sum_property_without_a_subtotal_compares_with_the_total(lines: list[int], delta: int) -> None:
    items = [item(f"i{n}", "1", str(v), str(v)) for n, v in enumerate(lines)]
    simple = dict(items=items, subtotal=None, tax=None, other_charges=None)
    assert line_sum_matches_subtotal(make(**simple, total=str(sum(lines))), CTX) == []
    found = line_sum_matches_subtotal(make(**simple, total=str(sum(lines) + delta)), CTX)
    assert bool(found) == (delta != 0)
    if found:
        assert found[0].evidence["difference"] == str(delta) and "subtotal" not in found[0].evidence


# ---- fields and fixes ------------------------------------------------------------------


def _apply(claims: ReceiptClaims, fix: dict) -> ReceiptClaims:
    from core.edits import apply_changes
    edited, _ = apply_changes(claims.model_dump(mode="json"), fix)
    return ReceiptClaims.model_validate(edited)


def test_each_arithmetic_finding_names_its_fields_and_offers_a_fix() -> None:
    (line,) = line_sum_matches_subtotal(make(subtotal="56000"), CTX)
    assert line.fields == ["subtotal"] and line.fix == {"subtotal": "55000"}
    (total,) = subtotal_plus_tax_equals_total(make(total="1"), CTX)
    assert total.fields == ["subtotal", "tax", "total"] and set(total.fix) == {"total"}
    (qty,) = qty_times_price_equals_line(make(items=[item("A", "2", "3", "7")], subtotal="7"), CTX)
    assert qty.fields == ["items.0.line_total"] and qty.fix == {"items.0.line_total": "6"}


@FAST
@given(lines=st.lists(st.integers(0, 10**9), min_size=1, max_size=6), delta=st.integers(-10**6, 10**6).filter(bool))
def test_property_applying_the_line_sum_fix_clears_the_finding(lines: list[int], delta: int) -> None:
    items = [item(f"i{n}", "1", str(v), str(v)) for n, v in enumerate(lines)]
    claims = make(items=items, subtotal=str(sum(lines) + delta), tax=None, total=str(sum(lines) + delta))
    (finding,) = line_sum_matches_subtotal(claims, CTX)
    assert line_sum_matches_subtotal(_apply(claims, finding.fix), CTX) == []


@FAST
@given(subtotal=st.integers(0, 10**9), tax=st.integers(0, 10**7), delta=st.integers(-10**6, 10**6).filter(bool))
def test_property_applying_the_total_fix_clears_the_finding(subtotal: int, tax: int, delta: int) -> None:
    claims = make(subtotal=str(subtotal), tax=str(tax), total=str(subtotal + tax + delta))
    (finding,) = subtotal_plus_tax_equals_total(claims, CTX)
    assert subtotal_plus_tax_equals_total(_apply(claims, finding.fix), CTX) == []


@FAST
@given(quantity=st.integers(1, 1000), price=st.integers(0, 10**6), delta=st.integers(-10**5, 10**5).filter(bool))
def test_property_applying_the_line_total_fix_clears_the_finding(quantity: int, price: int, delta: int) -> None:
    claims = make(items=[item("A", str(quantity), str(price), str(quantity * price + delta))], subtotal=None, tax=None)
    (finding,) = qty_times_price_equals_line(claims, CTX)
    assert qty_times_price_equals_line(_apply(claims, finding.fix), CTX) == []
