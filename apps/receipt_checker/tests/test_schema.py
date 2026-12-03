import importlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

import apps.receipt_checker as app_package
import core.pack as pack_module
from apps.receipt_checker.pack import PACK
from apps.receipt_checker.schema import ReceiptClaims, ReceiptItem
from core.errors import StageError
from core.extract import extract
from core.pack import get, register
from tests.fakes import FakeLLMClient

WIB = timezone(timedelta(hours=7))
ITEM = {"name": "Nasi goreng", "quantity": "2", "unit_price": "25000", "line_total": "50000"}
VALID = {
    "store": "Warung Makan Sari",
    "date": "2026-03-04T14:30:00+07:00",
    "items": [ITEM, {"name": "Es teh", "quantity": "1", "unit_price": "5000", "line_total": "5000"}],
    "subtotal": "55000",
    "tax": "5500.50",
    "total": "60500.50",
}
MONEY_PATHS = [  # (where to put the bad value, how to build the payload)
    ("total", lambda v: {**VALID, "total": v}),
    ("subtotal", lambda v: {**VALID, "subtotal": v}),
    ("tax", lambda v: {**VALID, "tax": v}),
    ("other_charges", lambda v: {**VALID, "other_charges": v}),
    ("items.0.quantity", lambda v: {**VALID, "items": [{**ITEM, "quantity": v}]}),
    ("items.0.unit_price", lambda v: {**VALID, "items": [{**ITEM, "unit_price": v}]}),
    ("items.0.line_total", lambda v: {**VALID, "items": [{**ITEM, "line_total": v}]}),
]


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def rejected_fields(payload) -> list[str]:
    with pytest.raises(ValidationError) as err:
        ReceiptClaims.model_validate(payload)
    return [".".join(str(p) for p in e["loc"]) for e in err.value.errors()]


# ---- the pack ----------------------------------------------------------------


def test_pack_registers_under_the_folder_name() -> None:
    register(PACK)
    assert get("receipt_checker") is PACK
    assert PACK.name == Path(app_package.__file__).parent.name == "receipt_checker"
    assert (PACK.schema, PACK.prompt_version) == (ReceiptClaims, "receipt-v6")
    assert len(PACK.rules) == 6  # the rules themselves are tested in test_rules.py
    assert PACK.post_verify is None and PACK.prompt.strip()


def test_adapters_can_load_the_pack_by_name() -> None:
    module = importlib.import_module("apps.receipt_checker.pack")
    assert module.PACK is PACK


def test_theme_is_the_template_placeholder() -> None:
    here = Path(app_package.__file__).parent
    template = Path(app_package.__file__).parents[2] / "packs" / "_template" / "theme.json"
    assert (here / "theme.json").read_bytes() == template.read_bytes()
    assert PACK.theme.mascot.alert


def test_prompt_gives_the_instructions_the_schema_cannot() -> None:
    prompt = PACK.prompt
    for needle in ("JSON only", "ISO 8601", "No currency symbols", "no thousands separators",
                   "Do not invent"):
        assert needle in prompt, needle


def test_prompt_explains_the_two_currencies_and_their_number_and_time_zone_rules() -> None:
    prompt = PACK.prompt
    for needle in ("Only IDR and USD are supported", '"Rp" or "IDR" means "IDR"', '"$" or "USD" means "USD"',
                   'If the receipt shows no currency at all (no symbol, no code), use "USD"', "never guess a supported one",
                   "decimal separator is a dot",
                   "groups digits in threes is a thousands separator, not a decimal",
                   "+07:00 (Indonesia, WIB) for IDR receipts and +00:00 for USD receipts"):
        assert needle in prompt, needle


# ---- valid input -------------------------------------------------------------


def test_a_valid_sample_validates_with_exact_decimals_and_an_aware_date() -> None:
    claims = ReceiptClaims.model_validate(VALID)
    assert claims.store == "Warung Makan Sari"
    assert claims.date == datetime(2026, 3, 4, 14, 30, tzinfo=WIB) and claims.date.utcoffset() == timedelta(hours=7)
    assert (claims.subtotal, claims.tax, claims.total) == (Decimal("55000"), Decimal("5500.50"), Decimal("60500.50"))
    assert [i.line_total for i in claims.items] == [Decimal("50000"), Decimal("5000")]
    assert all(isinstance(v, Decimal) for v in (claims.total, claims.items[0].quantity, claims.items[0].unit_price))


def test_valid_json_text_validates_the_same_way() -> None:
    assert ReceiptClaims.model_validate_json(json.dumps(VALID)) == ReceiptClaims.model_validate(VALID)


def test_integers_and_utc_dates_are_accepted() -> None:
    payload = {**VALID, "total": 60500, "date": "2026-03-04T07:30:00Z",
               "items": [{**ITEM, "quantity": 2, "unit_price": 25000, "line_total": 50000}]}
    claims = ReceiptClaims.model_validate(payload)
    assert claims.total == Decimal("60500") and claims.date.utcoffset() == timedelta(0)
    assert ReceiptClaims.model_validate_json(json.dumps(payload)) == claims


def test_subtotal_and_tax_may_be_null_but_the_keys_are_required() -> None:
    claims = ReceiptClaims.model_validate({**VALID, "subtotal": None, "tax": None})
    assert claims.subtotal is None and claims.tax is None
    missing = {k: v for k, v in VALID.items() if k != "tax"}
    assert rejected_fields(missing) == ["tax"]


def test_validated_claims_survive_the_json_mode_round_trip_the_pipeline_uses() -> None:
    claims = ReceiptClaims.model_validate(VALID)
    dumped = claims.model_dump(mode="json")  # what extract stores in Extraction.claims
    assert dumped["total"] == "60500.50" and dumped["date"].startswith("2026-03-04T14:30:00")
    assert ReceiptClaims.model_validate(dumped) == claims  # verify() validates it again


# ---- unknown fields, naive dates ---------------------------------------------


def test_unknown_fields_are_rejected_at_both_levels() -> None:
    assert rejected_fields({**VALID, "payment_method": "cash"}) == ["payment_method"]
    assert rejected_fields({**VALID, "items": [{**ITEM, "sku": "A1"}]}) == ["items.0.sku"]
    with pytest.raises(ValidationError):
        ReceiptItem.model_validate({**ITEM, "extra": 1})


@pytest.mark.parametrize("missing", list(VALID))
def test_every_field_is_required(missing: str) -> None:
    assert rejected_fields({k: v for k, v in VALID.items() if k != missing}) == [missing]


@pytest.mark.parametrize(
    "date",
    ["2026-03-04T14:30:00", "2026-03-04 14:30:00", "2026-03-04", datetime(2026, 3, 4, 14, 30)],
)
def test_a_naive_date_is_rejected(date) -> None:
    assert rejected_fields({**VALID, "date": date}) == ["date"]
    if isinstance(date, str):
        with pytest.raises(ValidationError):
            ReceiptClaims.model_validate_json(json.dumps({**VALID, "date": date}))


def test_an_aware_python_datetime_is_accepted() -> None:
    claims = ReceiptClaims.model_validate({**VALID, "date": datetime(2026, 3, 4, 14, 30, tzinfo=WIB)})
    assert claims.date.tzinfo is not None


# ---- floats: one rule, everywhere --------------------------------------------


@pytest.mark.parametrize("path,build", MONEY_PATHS)
@pytest.mark.parametrize("value", [12.5, 0.1, 150000.0, 1e3, -3.25])
def test_a_python_float_is_rejected_in_every_money_and_quantity_field(path, build, value) -> None:
    assert rejected_fields(build(value)) == [path]


@pytest.mark.parametrize("path,build", MONEY_PATHS)
@pytest.mark.parametrize("text", ["12.5", "0.1", "150000.0", "1e3", "-3.25", "1E-2"])
def test_a_json_number_with_a_decimal_point_or_exponent_is_rejected_the_same_way(path, build, text) -> None:
    raw = json.dumps(build("PLACEHOLDER")).replace('"PLACEHOLDER"', text)
    with pytest.raises(ValidationError) as err:
        ReceiptClaims.model_validate_json(raw)
    assert [".".join(str(p) for p in e["loc"]) for e in err.value.errors()] == [path]


def test_the_float_error_tells_the_model_what_to_send() -> None:
    with pytest.raises(ValidationError) as err:
        ReceiptClaims.model_validate({**VALID, "total": 12.5})
    (error,) = err.value.errors()
    assert error["type"] == "no_float" and '"12.50"' in error["msg"] and "string" in error["msg"]


@pytest.mark.parametrize("text", ["12", "-5", "0", "150000"])
def test_json_integers_are_accepted(text: str) -> None:
    raw = json.dumps(VALID).replace('"60500.50"', text)
    assert ReceiptClaims.model_validate_json(raw).total == Decimal(text)


@pytest.mark.parametrize(
    "bad", ["Rp 12.500", "1,000", "12,50", "abc", "", "  ", "NaN", "Infinity", "-Infinity", True, False, None, [], {}]
)
def test_other_bad_money_values_are_rejected(bad) -> None:
    assert rejected_fields({**VALID, "total": bad}) == ["total"]


def test_float_money_is_never_silently_repaired() -> None:
    payload = {**VALID, "total": 60500.5}
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate(payload)
    assert payload["total"] == 60500.5  # the input was not changed


@given(st.floats(allow_nan=False, allow_infinity=False))
def test_any_float_is_rejected_as_python_value_and_as_json_number(value: float) -> None:
    assert rejected_fields({**VALID, "total": value}) == ["total"]
    raw = json.dumps({**VALID, "total": value})
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate_json(raw)


@given(st.decimals(allow_nan=False, allow_infinity=False, min_value=-10**15, max_value=10**15, places=2))
def test_any_decimal_string_round_trips_exactly(amount: Decimal) -> None:
    claims = ReceiptClaims.model_validate({**VALID, "total": str(amount)})
    assert claims.total == amount
    again = ReceiptClaims.model_validate_json(claims.model_dump_json())
    assert again.total == amount and again == claims


# ---- the JSON schema the model sees --------------------------------------------


def test_json_schema_is_generated_from_the_model_and_asks_for_strings() -> None:
    schema = ReceiptClaims.model_json_schema()
    props = schema["properties"]
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(VALID)  # nullable, but never omitted
    assert props["total"]["type"] == "string"
    assert {"type": "string", "format": "date-time"} in props["date"]["anyOf"] and {"type": "null"} in props["date"]["anyOf"]
    assert {"type": "null"} in props["tax"]["anyOf"] and {"type": "string"} in props["tax"]["anyOf"]
    item = schema["$defs"]["ReceiptItem"]
    assert item["additionalProperties"] is False
    for name in ("quantity", "unit_price", "line_total"):
        assert item["properties"][name]["type"] == "string"
    assert _schema_types(schema) <= {"string", "object", "array", "null"}  # nothing invites a float


def _schema_types(node) -> set[str]:
    """All values of "type" in a JSON schema, at any depth. Ignores descriptions."""
    found: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            found.add(node["type"])
        for value in node.values():
            found |= _schema_types(value)
    elif isinstance(node, list):
        for value in node:
            found |= _schema_types(value)
    return found


def test_every_field_has_a_description() -> None:
    for model in (ReceiptClaims, ReceiptItem):
        for name, field in model.model_fields.items():
            assert field.description and field.description.strip(), f"{model.__name__}.{name}"
    schema = ReceiptClaims.model_json_schema()
    assert all("description" in p for p in schema["properties"].values())
    assert all("description" in p for p in schema["$defs"]["ReceiptItem"]["properties"].values())


# ---- with the extract stage ---------------------------------------------------


def test_extract_retries_a_float_answer_and_accepts_the_string_answer() -> None:
    with_float = json.dumps({**VALID, "total": 60500.5}).replace("60500.5", "60500.5")
    client = FakeLLMClient([with_float, json.dumps(VALID)], model="fake-1")
    result = extract(PACK, client, text="struk", clock=lambda: datetime(2026, 3, 4, tzinfo=timezone.utc))
    assert len(client.calls) == 2
    assert "total: Give amounts and quantities as a string" in client.calls[1].prompt
    assert result.claims["total"] == "60500.50" and result.claims["tax"] == "5500.50"
    assert (result.pack, result.prompt_version) == ("receipt_checker", "receipt-v6")
    assert client.calls[0].json_schema == ReceiptClaims.model_json_schema()


def test_extract_gives_up_after_three_float_answers() -> None:
    bad = json.dumps({**VALID, "total": 12.5})
    client = FakeLLMClient([bad, bad, bad])
    with pytest.raises(StageError) as err:
        extract(PACK, client, text="struk")
    assert err.value.stage == "extract" and len(client.calls) == 3


# ---- currency -------------------------------------------------------------------


def test_currency_defaults_to_usd_when_it_is_missing() -> None:
    assert "currency" not in VALID
    claims = ReceiptClaims.model_validate(VALID)
    assert claims.currency == "USD"
    assert claims.model_dump(mode="json")["currency"] == "USD"  # the default is written out
    assert ReceiptClaims.model_validate_json(json.dumps(VALID)).currency == "USD"


@pytest.mark.parametrize("code", ["IDR", "USD"])
def test_the_two_supported_currencies_are_accepted(code: str) -> None:
    assert ReceiptClaims.model_validate({**VALID, "currency": code}).currency == code
    assert ReceiptClaims.model_validate_json(json.dumps({**VALID, "currency": code})).currency == code


@pytest.mark.parametrize(
    "code", ["EUR", "GBP", "JPY", "usd", "idr", "Usd", "", " USD", "USD ", "US", "USDX", "Rp", "$", 840, 1.0, None, True]
)
def test_any_other_currency_is_rejected(code) -> None:
    assert rejected_fields({**VALID, "currency": code}) == ["currency"]
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate_json(json.dumps({**VALID, "currency": code}))


def test_the_currency_error_names_the_two_allowed_codes() -> None:
    with pytest.raises(ValidationError) as err:
        ReceiptClaims.model_validate({**VALID, "currency": "EUR"})
    (error,) = err.value.errors()
    assert error["type"] == "literal_error" and "'IDR' or 'USD'" in error["msg"]


def test_the_json_schema_lets_the_model_write_any_currency_code_while_validation_allows_only_idr_and_usd() -> None:
    schema = ReceiptClaims.model_json_schema()
    currency = schema["properties"]["currency"]
    # no enum: the model must be able to write EUR, so that the receipt is rejected and not relabeled as USD
    assert "enum" not in currency and currency["type"] == "string"
    assert currency["default"] == "USD"
    assert currency["description"].startswith("ISO 4217 code printed on the receipt. Use USD if no currency is shown.")
    assert "EUR" in currency["description"] and "rejected" in currency["description"]
    assert "currency" not in schema["required"]  # optional, with a default
    assert ReceiptClaims.model_validate({**VALID, "currency": "IDR"}).currency == "IDR"


def test_a_currency_extraction_goes_through_the_extract_stage_and_defaults_to_usd() -> None:
    client = FakeLLMClient([json.dumps({**VALID, "currency": "IDR"}), json.dumps(VALID)])
    first = extract(PACK, client, text="struk")
    second = extract(PACK, FakeLLMClient([json.dumps(VALID)]), text="receipt")
    assert (first.claims["currency"], second.claims["currency"]) == ("IDR", "USD")


def test_an_unsupported_currency_is_never_repaired_and_ends_in_a_stage_error() -> None:
    bad = json.dumps({**VALID, "currency": "EUR"})
    client = FakeLLMClient([bad, bad, bad])
    with pytest.raises(StageError, match="currency: Input should be 'IDR' or 'USD'") as err:
        extract(PACK, client, text="receipt")
    assert err.value.stage == "extract" and len(client.calls) == 3
    assert "currency: Input should be 'IDR' or 'USD'" in client.calls[1].prompt


# ---- other_charges ----------------------------------------------------------------


def test_an_old_record_without_other_charges_parses_with_none() -> None:
    assert "other_charges" not in VALID
    claims = ReceiptClaims.model_validate(VALID)
    assert claims.other_charges is None
    assert claims.model_dump(mode="json")["other_charges"] is None
    assert ReceiptClaims.model_validate_json(json.dumps(VALID)).other_charges is None
    stored = {k: v for k, v in claims.model_dump(mode="json").items() if k != "other_charges"}
    assert ReceiptClaims.model_validate(stored) == claims  # a record saved before the field existed


@pytest.mark.parametrize("value,expected", [("5000", "5000"), ("-2000", "-2000"), ("-4.75", "-4.75"),
                                            ("0", "0"), (5000, "5000"), (-250, "-250"), (None, None)])
def test_other_charges_is_signed_exact_and_may_be_null(value, expected) -> None:
    claims = ReceiptClaims.model_validate({**VALID, "other_charges": value})
    assert (None if claims.other_charges is None else str(claims.other_charges)) == expected
    again = ReceiptClaims.model_validate_json(claims.model_dump_json())
    assert again.other_charges == claims.other_charges


def test_other_charges_sits_after_tax_and_before_total() -> None:
    fields = list(ReceiptClaims.model_fields)
    assert fields.index("tax") + 1 == fields.index("other_charges") == fields.index("total") - 1


@pytest.mark.parametrize("bad", ["Rp 5.000", "5,000", "abc", "", "NaN", "Infinity", True, [], {}])
def test_other_bad_values_for_other_charges_are_rejected(bad) -> None:
    assert rejected_fields({**VALID, "other_charges": bad}) == ["other_charges"]


def test_the_json_schema_describes_other_charges_as_an_optional_signed_string() -> None:
    schema = ReceiptClaims.model_json_schema()
    prop = schema["properties"]["other_charges"]
    assert "other_charges" not in schema["required"]  # not required: old records still validate
    assert {"type": "string"} in prop["anyOf"] and {"type": "null"} in prop["anyOf"]
    assert prop["default"] is None
    assert prop["description"] == (
        "Net total of printed lines that are not items, subtotal or tax: service charge, discounts "
        "and rounding, as a plain number string. Positive adds to the bill, negative reduces it. "
        "null if the receipt prints none."
    )


def test_extract_retries_a_float_other_charges_and_keeps_the_string_answer() -> None:
    bad = json.dumps({**VALID, "other_charges": 5000.5})
    good = json.dumps({**VALID, "other_charges": "-2000"})
    client = FakeLLMClient([bad, good])
    result = extract(PACK, client, text="struk")
    assert len(client.calls) == 2 and "other_charges: Give amounts" in client.calls[1].prompt
    assert result.claims["other_charges"] == "-2000"


def test_the_prompt_explains_other_charges() -> None:
    prompt = PACK.prompt
    for needle in ("other_charges", '"service", "biaya layanan"', '"diskon", "potongan"', "negative numbers",
                   '"pembulatan"', "positive or negative", "Do not include tax in it", "Use null if the receipt prints none",
                   "These lines are never items", "use the printed amount. Never compute it",
                   "Do not add entries for the subtotal, tax, other charges, total"):
        assert needle in prompt, needle


# ---- the user-stated currency hint -----------------------------------------------------

HINT = "The receipt currency is IDR."
HINT_LINE = "Information given by the user (trust it over guessing): " + HINT


def test_the_prompt_tells_the_model_to_use_a_currency_the_user_states() -> None:
    assert 'If the user states the currency, use it.' in PACK.prompt
    assert '"Information given by the user"' in PACK.prompt
    assert "the printed one wins" in PACK.prompt and "Never relabel a receipt" in PACK.prompt
    assert PACK.prompt_version == "receipt-v6"


def test_a_currency_hint_is_added_to_the_end_of_the_receipt_prompt() -> None:
    client = FakeLLMClient([json.dumps({**VALID, "currency": "IDR"})])
    result = extract(PACK, client, text="struk", hint=HINT)
    assert client.calls[0].prompt == PACK.prompt.rstrip() + "\n\n" + HINT_LINE
    assert client.calls[0].prompt.startswith("You read a receipt.") and client.calls[0].prompt.endswith(HINT)
    assert result.claims["currency"] == "IDR" and result.prompt_version == "receipt-v6"


def test_without_a_hint_the_receipt_prompt_is_the_pack_prompt_exactly() -> None:
    for hint in (None, "", "   ", "\n"):
        client = FakeLLMClient([json.dumps(VALID)])
        extract(PACK, client, text="struk", hint=hint)
        assert client.calls[0].prompt == PACK.prompt


def test_the_currency_hint_survives_a_retry_with_the_validation_note() -> None:
    client = FakeLLMClient([json.dumps({**VALID, "total": 12.5}), json.dumps({**VALID, "currency": "IDR"})])
    extract(PACK, client, text="struk", hint=HINT)
    first, second = client.calls[0].prompt, client.calls[1].prompt
    assert second.startswith(first) and HINT_LINE in second and "total: Give amounts" in second


# ---- a receipt with no printed date -------------------------------------------------------------
def test_a_null_date_is_accepted_but_the_key_is_still_required() -> None:
    assert ReceiptClaims.model_validate({**VALID, "date": None}).date is None
    without_key = {k: v for k, v in VALID.items() if k != "date"}
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate(without_key)


def test_a_null_date_survives_a_json_round_trip() -> None:
    claims = ReceiptClaims.model_validate({**VALID, "date": None})
    again = ReceiptClaims.model_validate(claims.model_dump(mode="json"))
    assert again.date is None and claims.model_dump(mode="json")["date"] is None


def test_a_naive_date_is_still_rejected() -> None:
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate({**VALID, "date": "2026-03-04T14:30:00"})


def test_the_prompt_tells_the_model_not_to_invent_a_date_a_store_or_an_included_tax() -> None:
    text = PACK.prompt
    assert "use null" in text and "Never guess a date" in text
    assert 'Do not use the name written there as the store' in text and 'empty string ""' in text
    assert "already included" in text and "Never copy an included tax" in text
    assert "V.2026.9.2" in text


BOUNDED = {
    "store": "S", "currency": "IDR", "date": None, "subtotal": None, "tax": None, "total": "1",
    "items": [{"name": "A", "quantity": "1", "unit_price": "1", "line_total": "1"}],
}


@pytest.mark.parametrize("change", [
    {"store": "x" * 201},
    {"items": [BOUNDED["items"][0]] * 201},
    {"total": "1e999999999"},
    {"total": "0.00000000001"},
])
def test_values_outside_the_bounds_are_rejected_with_a_message(change: dict) -> None:
    from apps.receipt_checker.schema import ReceiptClaims
    with pytest.raises(ValidationError):
        ReceiptClaims.model_validate({**BOUNDED, **change})


@given(st.decimals(min_value=Decimal("-1e15"), max_value=Decimal("1e15"), places=2, allow_nan=False))
def test_any_realistic_amount_is_still_accepted(amount: Decimal) -> None:
    from apps.receipt_checker.schema import ReceiptClaims
    claims = ReceiptClaims.model_validate({**BOUNDED, "total": str(amount)})
    assert claims.total == amount


def test_the_schema_sent_to_the_model_has_no_length_limits() -> None:
    # Gemini refuses a response schema with them ("too many states for serving")
    text = json.dumps(PACK.schema.model_json_schema())
    assert "maxLength" not in text and "maxItems" not in text
