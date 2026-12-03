import json
import re
from decimal import Decimal
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

import core.pack as pack_module
from apps.receipt_checker.pack import PACK
from apps.receipt_checker.rules import MAX_AGE, RULES
from apps.receipt_checker.samples import generate
from apps.receipt_checker.schema import ReceiptClaims
from core.errors import StageError
from core.limits import Limits
from core.models import Finding, Record, RuleContext
from core.pack import register
from core.pipeline import PipelineContext, start
from core.storage.sqlalchemy_store import SqlAlchemyStore, records, reviews
from tests.fakes import FakeClock, FakeLLMClient

SAMPLES_DIR = Path(generate.__file__).parent
ROOT = SAMPLES_DIR.parents[2]
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)  # the test clock for every sample
ALL = generate.build_samples()
ACCEPTED = [s for s in ALL if not s.rejected]
PLANTED = [s for s in ALL if s.expected_rules]
CLEAN = [s for s in ACCEPTED if not s.expected_rules]
HISTORY = [s for s in ALL if s.history]
EUR = next(s for s in ALL if s.rejected)
RULE_IDS = [rule.__name__ for rule in RULES]
DATE_FORMAT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
AMOUNT_FORMAT = re.compile(r"^-?\d+(\.\d+)?$")


def names(samples) -> list[str]:
    return [s.name for s in samples]


def read(name: str) -> str:
    return (SAMPLES_DIR / name).read_text(encoding="utf-8")


def claims_of(sample) -> dict:
    return json.loads(read(f"{sample.name}.json"))


def history_of(sample) -> list[dict]:
    path = SAMPLES_DIR / f"{sample.name}.history.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def history_records(sample, owner: str = "alice") -> list[Record]:
    return [
        Record(id=f"h{n}", pack="receipt_checker", owner=owner, claims=claims, findings=[], model="m",
               prompt_version="receipt-v2", approved_at=NOW - timedelta(days=1))
        for n, claims in enumerate(history_of(sample))
    ]


def run_rules(sample, with_history: bool = True) -> list[Finding]:
    claims = ReceiptClaims.model_validate(claims_of(sample))
    context = RuleContext(now=NOW, history=history_records(sample) if with_history else [])
    return [finding for rule in RULES for finding in rule(claims, context)]


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


# ---- the generator ----------------------------------------------------------------


def test_check_passes_for_the_files_on_disk() -> None:
    assert generate.check(SAMPLES_DIR) == []


def test_the_module_entry_point_checks_the_files_and_exits_zero() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "apps.receipt_checker.samples.generate", "--check"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "up to date" in result.stdout and result.stderr == ""


def test_check_exits_non_zero_and_names_the_files_when_they_differ(monkeypatch, capsys) -> None:
    monkeypatch.setattr(generate, "check", lambda directory: ["differs: clean_usd.json", "missing: x.txt"])
    assert generate.main(["--check"]) == 1
    captured = capsys.readouterr()
    assert "differs: clean_usd.json" in captured.err and "missing: x.txt" in captured.err
    assert "out of date" in captured.out


def test_check_reports_a_changed_a_missing_and_an_unexpected_file(tmp_path: Path) -> None:
    generate.write(tmp_path)
    assert generate.check(tmp_path) == []
    (tmp_path / "clean_usd.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "clean_idr.txt").unlink()
    (tmp_path / "stale.json").write_text("[]\n", encoding="utf-8")
    # listed in file-name order, unexpected files last
    assert generate.check(tmp_path) == ["missing: clean_idr.txt", "differs: clean_usd.json", "unexpected: stale.json"]


def test_a_one_byte_change_is_detected(tmp_path: Path) -> None:
    generate.write(tmp_path)
    path = tmp_path / "clean_usd.txt"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n", 1))
    assert generate.check(tmp_path) == ["differs: clean_usd.txt"]


def test_writing_twice_gives_byte_identical_files(tmp_path: Path) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    names_first, names_second = generate.write(first), generate.write(second)
    generate.write(second)  # a second run over the same folder
    assert names_first == names_second == sorted(generate.render_files())
    for name in names_first:
        assert (first / name).read_bytes() == (second / name).read_bytes() == (SAMPLES_DIR / name).read_bytes()


def test_write_removes_stale_sample_files_and_nothing_else(tmp_path: Path) -> None:
    (tmp_path / "old.json").write_text("[]", encoding="utf-8")
    (tmp_path / "old.txt").write_text("x", encoding="utf-8")
    (tmp_path / "README.md").write_text("keep", encoding="utf-8")
    (tmp_path / "cord").mkdir()
    (tmp_path / "cord" / "photo.json").write_text("keep", encoding="utf-8")
    generate.write(tmp_path)
    assert not (tmp_path / "old.json").exists() and not (tmp_path / "old.txt").exists()
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "keep"
    assert (tmp_path / "cord" / "photo.json").exists()
    assert generate.check(tmp_path) == []


def test_files_use_unix_newlines_utf8_and_a_final_newline() -> None:
    for name, content in generate.render_files().items():
        data = (SAMPLES_DIR / name).read_bytes()
        assert b"\r" not in data and data.endswith(b"\n") and not data.endswith(b"\n\n"), name
        assert data.decode("utf-8") == content


def test_the_generator_uses_no_randomness_and_no_clock() -> None:
    source = (SAMPLES_DIR / "generate.py").read_text(encoding="utf-8")
    forbidden = r"\brandom\b|\buuid\b|\bsecrets\b|urandom|datetime\.(now|utcnow|today)|\.today\(|time\.time|time\.monotonic"
    assert not re.search(forbidden, source)
    assert re.search(r"^(import|from) (pydantic|core|apps)\b", source, re.M) is None  # standard library only


def test_building_the_samples_twice_gives_the_same_files_in_the_same_order() -> None:
    first, second = generate.render_files(), generate.render_files()
    assert first == second and list(first) == list(second)


# ---- which files exist ---------------------------------------------------------------


def test_every_sample_has_a_text_and_a_json_file_and_history_only_where_needed() -> None:
    on_disk = {p.name for p in SAMPLES_DIR.iterdir() if p.suffix in {".txt", ".json"}}
    expected = set()
    for sample in ALL:
        expected |= {f"{sample.name}.txt", f"{sample.name}.json"}
        if sample.history:
            expected.add(f"{sample.name}.history.json")
    assert on_disk == expected
    assert names(HISTORY) == ["planted_possible_duplicate_idr", "planted_unusual_price_usd"]


def test_the_samples_cover_every_rule_and_both_currencies() -> None:
    planted_rules = {rule for s in PLANTED for rule in s.expected_rules}
    assert planted_rules == set(RULE_IDS)
    assert all(len(s.expected_rules) == 1 for s in PLANTED)
    assert {s.receipt.currency for s in PLANTED} == {"IDR", "USD"}
    assert {s.receipt.currency for s in CLEAN} == {"IDR", "USD"}
    assert names(CLEAN) == [
        "clean_usd", "clean_idr", "null_tax_idr", "clean_idr_service_charge", "clean_usd_discount",
        "no_date_idr", "included_tax_idr",
    ]
    assert EUR.receipt.currency == "EUR" and EUR.name == "unsupported_currency_eur"


def test_the_usd_clean_sample_has_cents_and_the_null_tax_sample_has_no_tax_line() -> None:
    assert any("." in item[2] for item in generate.SAMPLES[0].receipt.items)
    null_tax = next(s for s in ALL if s.name == "null_tax_idr")
    assert null_tax.receipt.tax is None and null_tax.receipt.subtotal is not None
    assert "PPN" not in read("null_tax_idr.txt") and "Subtotal" in read("null_tax_idr.txt")
    assert claims_of(null_tax)["tax"] is None


# ---- the JSON files ------------------------------------------------------------------


@pytest.mark.parametrize("sample", ACCEPTED, ids=names(ACCEPTED))
def test_every_expected_extraction_validates_against_the_schema(sample) -> None:
    claims = ReceiptClaims.model_validate_json(read(f"{sample.name}.json"))
    assert claims.currency in {"IDR", "USD"} and claims.currency == sample.receipt.currency
    assert claims.date is None or claims.date.tzinfo is not None


@pytest.mark.parametrize("sample", ALL, ids=names(ALL))
def test_amounts_are_strings_and_the_date_has_a_utc_offset_matching_the_prompt(sample) -> None:
    data = claims_of(sample)
    if sample.receipt.date is None:
        assert data["date"] is None
    else:
        assert DATE_FORMAT.match(data["date"])
        assert data["date"].endswith("+07:00" if data["currency"] == "IDR" else "+00:00")
    amounts = [data["total"], *(data[k] for k in ("subtotal", "tax", "other_charges") if data.get(k) is not None)]
    for item in data["items"]:
        amounts += [item["quantity"], item["unit_price"], item["line_total"]]
    assert all(isinstance(a, str) and AMOUNT_FORMAT.match(a) for a in amounts)
    keys = ["store", "currency", "date", "items", "subtotal", "tax", "other_charges", "total"]
    assert list(data) == [k for k in keys if k != "other_charges" or "other_charges" in data]


@pytest.mark.parametrize("sample", HISTORY, ids=names(HISTORY))
def test_history_entries_are_valid_claims_in_the_same_currency(sample) -> None:
    history = history_of(sample)
    assert history and all(ReceiptClaims.model_validate(entry).currency == sample.receipt.currency for entry in history)


def test_the_unusual_price_history_has_at_least_three_earlier_prices_of_the_item() -> None:
    sample = next(s for s in ALL if s.name == "planted_unusual_price_usd")
    prices = [i["unit_price"] for entry in history_of(sample) for i in entry["items"] if i["name"] == "Cold brew"]
    assert len(prices) >= 3 and all(AMOUNT_FORMAT.match(p) for p in prices)


def test_the_eur_output_is_rejected_by_the_schema_and_only_because_of_the_currency() -> None:
    raw = claims_of(EUR)
    assert raw["currency"] == "EUR"
    with pytest.raises(ValidationError) as err:
        ReceiptClaims.model_validate(raw)
    assert [(e["loc"], e["type"]) for e in err.value.errors()] == [(("currency",), "literal_error")]
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate_json(read(f"{EUR.name}.json"))
    assert ReceiptClaims.model_validate({**raw, "currency": "USD"}).currency == "USD"  # nothing else is wrong


@pytest.mark.parametrize("sample", ALL, ids=names(ALL))
def test_dates_are_fixed_and_the_plausible_ones_sit_just_before_the_test_clock(sample) -> None:
    if sample.receipt.date is None:
        return  # no printed date, so nothing to place on the clock
    moment = datetime.fromisoformat(claims_of(sample)["date"])
    if sample.name == "planted_implausible_date_future_usd":
        assert moment - NOW > timedelta(days=3650)
    elif sample.name == "planted_implausible_date_past_idr":
        assert NOW - moment > MAX_AGE + timedelta(days=365)
    else:
        assert timedelta(0) < NOW - moment < timedelta(days=60)


# ---- the printed text ----------------------------------------------------------------


@pytest.mark.parametrize("sample", ALL, ids=names(ALL))
def test_the_text_is_a_receipt_printed_in_the_currency_format(sample) -> None:
    text = read(f"{sample.name}.txt")
    assert sample.receipt.store.upper() in text and "TOTAL" in text
    assert all(item[0] in text for item in sample.receipt.items)
    currency = sample.receipt.currency
    assert ("Rp " in text) == (currency == "IDR") and ("$" in text) == (currency == "USD")
    assert ("\u20ac" in text) == (currency == "EUR")
    assert generate.printed_amount(currency, sample.receipt.total) in text
    assert not re.search(r'"(total|currency|items)"', text)  # it is a receipt, not the JSON


def test_printed_amounts_follow_each_currency_s_own_format() -> None:
    assert generate.printed_amount("IDR", "1250000") == "Rp 1.250.000"
    assert generate.printed_amount("IDR", "0") == "Rp 0"
    assert generate.printed_amount("USD", "1234.50") == "$1,234.50"
    assert generate.printed_amount("USD", "12.49") == "$12.49"
    assert generate.printed_amount("USD", "-4.75") == "-$4.75"
    assert generate.printed_amount("IDR", "-10000") == "-Rp 10.000"
    assert generate.printed_amount("EUR", "-1.5") == "-1,50 \u20ac"
    assert generate.printed_amount("EUR", "1234.5") == "1.234,50 \u20ac"
    assert generate.printed_date("2026-05-30T10:15:00+00:00") == "30 May 2026 10:15"


def test_store_names_are_invented_no_real_brand_appears_anywhere() -> None:
    brands = r"starbucks|mcdonald|\bkfc\b|burger king|walmart|costco|indomaret|alfamart|gojek|tokopedia|shopee|" \
             r"amazon|7-eleven|subway|pizza hut|domino|dunkin|tesco|carrefour|ikea|uniqlo|sephora|\bgrab\b"
    for path in sample_files():
        assert not re.search(brands, path.read_text(encoding="utf-8"), re.I), path.name


# ---- the rules on every sample -------------------------------------------------------


@pytest.mark.parametrize("sample", CLEAN, ids=names(CLEAN))
def test_clean_samples_and_the_null_tax_sample_raise_no_finding(sample) -> None:
    assert run_rules(sample) == []


@pytest.mark.parametrize("sample", PLANTED, ids=names(PLANTED))
def test_each_planted_sample_trips_exactly_its_own_rule_and_no_other(sample) -> None:
    findings = run_rules(sample)
    assert [f.rule_id for f in findings] == list(sample.expected_rules)  # one Finding, the right rule


@pytest.mark.parametrize("sample", HISTORY, ids=names(HISTORY))
def test_the_history_samples_raise_nothing_without_their_earlier_records(sample) -> None:
    assert run_rules(sample, with_history=False) == []
    assert run_rules(sample) != []


EVIDENCE = {
    "planted_line_sum_matches_subtotal_usd": {
        "currency": "USD", "line_total_sum": "19.99", "subtotal": "21.99", "difference": "2.00"},
    "planted_subtotal_plus_tax_equals_total_idr": {
        "currency": "IDR", "expected_total": "83250", "total": "85250", "difference": "2000"},
    "planted_subtotal_plus_tax_equals_total_usd": {
        "currency": "USD", "expected_total": "33.21", "total": "35.21", "difference": "2.00"},
    "planted_qty_times_price_equals_line_usd": {
        "currency": "USD", "item": "Sandwich", "expected_line_total": "13.00", "line_total": "14.00"},
    "planted_possible_duplicate_idr": {
        "currency": "IDR", "total": "83600", "date": "2026-05-25", "matching_record_ids": ["h0"]},
    "planted_unusual_price_usd": {
        "currency": "USD", "item": "Cold brew", "unit_price": "12.00", "median_price": "4.50",
        "earlier_price_count": 4, "direction": "higher"},
    "planted_implausible_date_future_usd": {"date": "2099-01-15T12:00:00+00:00"},
    "planted_implausible_date_past_idr": {"date": "2019-08-17T10:00:00+07:00"},
}


@pytest.mark.parametrize("sample", PLANTED, ids=names(PLANTED))
def test_the_planted_error_is_the_one_the_sample_describes(sample) -> None:
    (finding,) = run_rules(sample)
    for key, expected in EVIDENCE[sample.name].items():
        assert finding.evidence[key] == expected, key
    assert set(EVIDENCE) == set(names(PLANTED))


def test_applying_the_fix_of_the_usd_total_sample_leaves_no_finding() -> None:
    sample = next(s for s in ALL if s.name == "planted_subtotal_plus_tax_equals_total_usd")
    (finding,) = run_rules(sample)
    assert finding.fix == {"total": "33.21"}
    fixed = {**claims_of(sample), **finding.fix}
    context = RuleContext(now=NOW, history=[])
    assert [f for rule in RULES for f in rule(ReceiptClaims.model_validate(fixed), context)] == []


# ---- end to end through core.pipeline.start ------------------------------------------


def pipeline_for(sample, responses: list[str]):
    register(PACK)
    store = SqlAlchemyStore("sqlite://")
    for record in history_records(sample):
        store.save(record)
    client = FakeLLMClient(responses, model="fake-1")
    ctx = PipelineContext.build(store, client, limits=Limits(100, 1000), clock=FakeClock(NOW))
    return ctx, client


def count(ctx: PipelineContext, table: sa.Table) -> int:
    with ctx.store.engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


@pytest.mark.parametrize("sample", ACCEPTED, ids=names(ACCEPTED))
def test_each_sample_runs_end_to_end_and_gives_the_same_findings(sample) -> None:
    ctx, client = pipeline_for(sample, [read(f"{sample.name}.json")])
    review = start(ctx, "receipt_checker", text=read(f"{sample.name}.txt"), visitor_id="alice")
    assert client.calls[0].text == read(f"{sample.name}.txt")  # the model reads the printed receipt
    assert review.findings == run_rules(sample)
    assert [f.rule_id for f in review.findings] == list(sample.expected_rules)
    assert review.claims["currency"] == sample.receipt.currency and review.owner == "alice"
    assert count(ctx, records) == len(history_of(sample))  # nothing saved without approval


def test_the_eur_sample_is_rejected_end_to_end_and_nothing_is_saved() -> None:
    raw = read(f"{EUR.name}.json")
    ctx, client = pipeline_for(EUR, [raw, raw, raw])
    with pytest.raises(StageError) as err:
        start(ctx, "receipt_checker", text=read(f"{EUR.name}.txt"), visitor_id="alice")
    assert err.value.stage == "extract" and "currency: Input should be 'IDR' or 'USD'" in err.value.message
    assert len(client.calls) == 3 and client.remaining == 0  # retried twice, then gave up
    assert (count(ctx, reviews), count(ctx, records)) == (0, 0)


def test_the_history_of_another_owner_does_not_trip_the_history_rules_end_to_end() -> None:
    for sample in HISTORY:
        register(PACK)
        store = SqlAlchemyStore("sqlite://")
        for record in history_records(sample, owner="bob"):
            store.save(record)
        ctx = PipelineContext.build(store, FakeLLMClient([read(f"{sample.name}.json")]),
                                    limits=Limits(100, 1000), clock=FakeClock(NOW))
        assert start(ctx, "receipt_checker", text="x", visitor_id="alice").findings == []


# ---- no personal data in the sample files -------------------------------------------

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LONG_DIGITS = re.compile(r"\d{13,}")
CARD_LIKE = re.compile(r"(?<!\d)(?:\d{4}[ -]){3}\d{1,7}(?!\d)")
PHONE_LIKE = re.compile(
    r"(?<![\d.])(?:\+\d{1,3}[ -]?)?(?:\(\d{2,4}\)[ -]?)?\d{2,4}[ -]\d{3,4}[ -]\d{3,4}(?!\d)"  # 0812-3456-7890
    r"|(?<![\d.])\+\d{8,}(?!\d)"  # +6281234567890
    r"|(?<![\d.,])\d{10,12}(?!\d)"  # 081234567890
    r"|(?<![\d.-])\d{3}-\d{4}(?![\d-])"  # 555-1234
)
CHECKS = {"email": EMAIL, "long digit run": LONG_DIGITS, "card-like number": CARD_LIKE, "phone-like number": PHONE_LIKE}


def sensitive_hits(text: str) -> list[tuple[int, str, str]]:
    """(line, kind, match) for every email, long digit run, card number, or phone number."""
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in CHECKS.items():
            hits += [(number, kind, match.group(0)) for match in pattern.finditer(line)]
    return hits


def sample_files() -> list[Path]:
    """Every file under samples/ except cord/, own/, and bytecode."""
    return sorted(
        p for p in SAMPLES_DIR.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.relative_to(SAMPLES_DIR).parts[0] not in {"cord", "own"}
        and p.suffix != ".png"  # pictures are drawn from the sample text, which is scanned
    )


def test_no_sample_file_holds_an_email_a_long_digit_run_or_a_phone_number() -> None:
    problems = [
        f"{path.name}:{line}: {kind} {match!r}"
        for path in sample_files()
        for line, kind, match in sensitive_hits(path.read_text(encoding="utf-8"))
    ]
    assert not problems, "\n".join(problems)


def test_the_scan_covers_every_sample_file_the_generator_owns_and_the_script() -> None:
    scanned = {p.name for p in sample_files()}
    assert set(generate.render_files()) <= scanned and {"generate.py", "__init__.py"} <= scanned
    assert not any(p.parts[0] in {"cord", "own"} for p in (q.relative_to(SAMPLES_DIR) for q in sample_files()))


@pytest.mark.parametrize(
    "text,kind",
    [
        ("mail me at jane.doe@example.com", "email"),
        ("id 1234567890123", "long digit run"),
        ("id 12345678901234567", "long digit run"),
        ("card 4111 1111 1111 1111", "card-like number"),
        ("card 4111-1111-1111-1111", "card-like number"),
        ("call 0812-3456-7890", "phone-like number"),
        ("call +62 812 3456 7890", "phone-like number"),
        ("call (021) 555-1234", "phone-like number"),
        ("call 555-1234", "phone-like number"),
        ("call +6281234567890", "phone-like number"),
        ("call 081234567890", "phone-like number"),
        ("call 5551234567", "phone-like number"),
    ],
)
def test_the_scanner_finds_personal_data(text: str, kind: str) -> None:
    assert kind in {k for _, k, _ in sensitive_hits(text)}


@pytest.mark.parametrize(
    "text",
    ["Rp 1.250.000", "Rp 12.500.000", "$1,234,567.89", "1.234,50 \u20ac", "30 May 2026 10:15",
     "2026-05-30T10:15:00+07:00", "2099-01-15T12:00:00+00:00", '"unit_price": "25000"', "Receipt 0001", "x 2 x $3.20"],
)
def test_the_scanner_ignores_amounts_dates_and_times(text: str) -> None:
    assert sensitive_hits(text) == []


@settings(max_examples=100, deadline=None)
@given(
    amount=st.integers(0, 99_999_999),
    day=st.dates(min_value=date(2000, 1, 1), max_value=date(2099, 12, 31)),
    hour=st.integers(0, 23), minute=st.integers(0, 59), offset=st.sampled_from(["+07:00", "+00:00", "-05:00"]),
)
def test_the_scanner_never_flags_the_amounts_dates_and_times_the_samples_use(amount, day, hour, minute, offset) -> None:
    iso = f"{day.isoformat()}T{hour:02d}:{minute:02d}:00{offset}"
    text = "\n".join([
        generate.printed_amount("IDR", str(amount)), generate.printed_amount("USD", f"{amount}.99"),
        generate.printed_amount("EUR", f"{amount}.99"), f'"total": "{amount}"', f'"date": "{iso}"',
        generate.printed_date(iso),
    ])
    assert sensitive_hits(text) == []


# ---- the cord/ and own/ folders ------------------------------------------------------


def test_the_cord_folder_has_a_readme_and_a_gitkeep() -> None:
    assert (SAMPLES_DIR / "cord" / ".gitkeep").is_file()
    text = read("cord/README.md")
    for needle in ("CORD", "CC BY 4.0", "added manually", "attribution", "https://github.com/clovaai/cord"):
        assert needle in text, needle


def test_the_own_folder_has_a_readme_and_a_gitkeep() -> None:
    assert (SAMPLES_DIR / "own" / ".gitkeep").is_file()
    text = read("own/README.md")
    for needle in ("redacted", "names, card numbers, phone numbers, addresses, and loyalty IDs",
                   "Never commit a real customer's receipt"):
        assert needle in text, needle


# ---- other_charges: the service-charge and discount samples ---------------------------

OTHER_CHARGES = {"clean_idr_service_charge": "5000", "clean_usd_discount": "-4.75", "included_tax_idr": "-9200"}


def test_the_service_charge_and_discount_samples_carry_the_net_in_other_charges() -> None:
    for name, expected in OTHER_CHARGES.items():
        data = json.loads(read(f"{name}.json"))
        assert data["other_charges"] == expected
        assert list(data)[list(data).index("tax") + 1] == "other_charges"  # right after tax
        assert str(ReceiptClaims.model_validate(data).other_charges) == expected


def test_the_earlier_samples_have_no_other_charges_key_so_their_files_did_not_change() -> None:
    older = [s for s in ALL if s.name not in OTHER_CHARGES]
    assert len(older) == 13
    assert all("other_charges" not in claims_of(s) for s in older)
    assert all(ReceiptClaims.model_validate(claims_of(s)).other_charges is None for s in older if not s.rejected)


def test_the_text_prints_the_service_charge_and_the_discount_as_their_own_lines() -> None:
    idr, usd = read("clean_idr_service_charge.txt"), read("clean_usd_discount.txt")
    assert "Service 5%" in idr and "Rp 5.000" in idr and "PB1" in idr and "PPN" not in idr
    assert "Member discount" in usd and "-$4.75" in usd and "\nTax" in usd
    assert [s.splitlines()[-4].split()[0] for s in (idr, usd)] == ["PB1", "Tax"]  # tax comes after the extra line


@pytest.mark.parametrize("name,difference", [("clean_idr_service_charge", "5000"), ("clean_usd_discount", "-4.75")])
def test_without_other_charges_the_same_receipts_would_be_flagged(name: str, difference: str) -> None:
    sample = next(s for s in ALL if s.name == name)
    data = {k: v for k, v in claims_of(sample).items() if k != "other_charges"}
    (finding,) = [f for rule in RULES for f in rule(ReceiptClaims.model_validate(data), RuleContext(now=NOW, history=[]))]
    assert finding.rule_id == "subtotal_plus_tax_equals_total" and finding.evidence["difference"] == difference
    assert run_rules(sample) == []  # with the field, they are clean


# ---- the receipt without a date and the one with an included tax ---------------------------------
def test_the_no_date_sample_prints_no_date_and_the_claim_is_null() -> None:
    text = read("no_date_idr.txt")
    assert not re.search(r"\d{4}", text.split("-----")[0]) and claims_of(next(s for s in ALL if s.name == "no_date_idr"))["date"] is None
    assert ReceiptClaims.model_validate_json(read("no_date_idr.json")).date is None


def test_the_included_tax_sample_prints_a_ppn_note_but_the_tax_claim_is_null() -> None:
    text = read("included_tax_idr.txt")
    assert "PPN 4.202 (termasuk)" in text and text.index("TOTAL") < text.index("PPN")
    claims = ReceiptClaims.model_validate_json(read("included_tax_idr.json"))
    assert claims.tax is None and claims.other_charges == Decimal("-9200") and claims.total == Decimal("42400")


def test_the_sample_pictures_are_drawn_from_the_scanned_text_and_each_sample_has_one() -> None:
    from apps.receipt_checker.samples.render_images import pictures

    samples = generate.build_samples()
    earlier = {"USD": 4, "IDR": 1, "EUR": 0}  # earlier receipts of the unusual-price and duplicate samples
    for currency, history in earlier.items():
        names = set(pictures(samples, currency))
        own = {f"{s.name}.png" for s in samples if s.receipt.currency == currency}
        assert own <= names and len(names - own) == history, currency
        on_disk = {p.name for p in (SAMPLES_DIR / "images" / currency.lower()).glob("*.png")}
        assert on_disk == names, currency
