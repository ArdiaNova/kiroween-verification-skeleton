import re
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import Field

import core.extract
from core.errors import StageError
from core.extract import DEFAULT_RETRIES, MAX_RETRIES_LIMIT, RETRY_START_LIMIT, extract
from core.models import Claim, Extraction
from packs._template.pack import PACK as TEMPLATE
from tests.fakes import FakeLLMClient

NOW = datetime(2026, 3, 4, 5, 6, tzinfo=timezone.utc)
VALID = '{"store": "Cafe", "total": "12.50"}'
INVALID = [
    "",
    "not json",
    "[]",
    "null",
    "{}",
    '{"store": 1, "total": "1"}',
    '{"store": "a", "total": "abc"}',
    '{"store": "a", "total": "1", "extra": 1}',
    '```json\n{"store": "a", "total": "1"}\n```',
]


class ToyClaims(Claim):
    store: str = Field(description="Name of the store.")
    total: Decimal = Field(description="Total amount.")


TOY = replace(
    TEMPLATE, name="toy", schema=ToyClaims, prompt="Extract the toy.", prompt_version="toy-v3"
)


def run(client: FakeLLMClient, **kw) -> Extraction:
    kw.setdefault("text", "some input")
    return extract(TOY, client, clock=lambda: NOW, **kw)


def test_valid_output_passes_on_the_first_call() -> None:
    client = FakeLLMClient([VALID], model="m-1")
    result = run(client)
    assert len(client.calls) == 1
    assert result.claims == {"store": "Cafe", "total": "12.50"}  # model_dump(mode="json")
    assert isinstance(result.claims["total"], str)


def test_extraction_records_model_prompt_version_pack_id_and_time() -> None:
    result = run(FakeLLMClient([VALID], model="m-1"))
    assert (result.model, result.prompt_version, result.pack) == ("m-1", "toy-v3", "toy")
    assert result.created_at == NOW
    assert re.fullmatch(r"[A-Za-z0-9_-]{22}", result.id)


def test_extraction_ids_are_unique() -> None:
    assert len({run(FakeLLMClient([VALID])).id for _ in range(20)}) == 20


def test_client_gets_pack_prompt_and_schema_from_the_model() -> None:
    client = FakeLLMClient([VALID])
    run(client, text="hello  ")
    (call,) = client.calls
    assert call.prompt == "Extract the toy."
    assert call.json_schema == ToyClaims.model_json_schema()
    assert call.json_schema["properties"]["total"]["description"] == "Total amount."
    assert (call.text, call.image) == ("hello  ", None)  # text passed unchanged


def test_image_is_passed_through_unchanged() -> None:
    image = b"\x89PNG\r\n\x1a\n\x00\xff"
    client = FakeLLMClient([VALID])
    run(client, text=None, image=image)
    assert client.calls[0].image is image and client.calls[0].text is None


@pytest.mark.parametrize(
    "text,image,message",
    [
        (None, None, "No input"),
        ("", None, "No input"),
        ("  \n", b"", "No input"),
        ("hi", b"\x89PNG", "not both"),
    ],
)
def test_bad_input_is_rejected_before_any_model_call(text, image, message) -> None:
    client = FakeLLMClient([VALID])
    with pytest.raises(StageError, match=message) as err:
        run(client, text=text, image=image)
    assert err.value.stage == "extract" and client.calls == [] and client.remaining == 1


def test_invalid_output_is_retried_and_then_succeeds() -> None:
    client = FakeLLMClient(["not json", "{}", VALID])
    assert run(client).claims["store"] == "Cafe"
    assert len(client.calls) == 3


def test_three_invalid_outputs_raise_stage_error_and_stop() -> None:
    client = FakeLLMClient(["not json", "{}", '{"store": 1, "total": "1"}', VALID])
    with pytest.raises(StageError) as err:
        run(client)
    assert err.value.stage == "extract"
    assert "after 3 attempts" in err.value.message and "toy schema" in err.value.message
    assert len(client.calls) == DEFAULT_RETRIES + 1 == 3
    assert client.remaining == 1  # the fourth response was never requested


def test_bad_output_is_never_repaired() -> None:
    fenced = '```json\n{"store": "a", "total": "1"}\n```'
    extra = '{"store": "a", "total": "1", "extra": 1}'
    client = FakeLLMClient([fenced, extra, "[" + VALID + "]"])
    with pytest.raises(StageError):
        run(client)


def test_retry_keeps_input_and_adds_only_the_error_to_the_prompt() -> None:
    image = b"\x89PNG"
    secret = "SECRET-MARKER"
    client = FakeLLMClient([f'{{"store": "{secret}", "total": "abc"}}', VALID])
    run(client, text=None, image=image)
    first, second = client.calls
    assert first.prompt == "Extract the toy."
    assert second.prompt.startswith("Extract the toy.")
    assert "total: " in second.prompt and "valid decimal" in second.prompt
    assert secret not in second.prompt  # rejected values are not echoed back
    assert (second.text, second.image, second.json_schema) == (first.text, first.image, first.json_schema)
    assert second.image is image


def test_retry_prompt_carries_only_the_latest_error() -> None:
    client = FakeLLMClient(["not json", '{"store": "a"}', VALID])
    run(client)
    assert "Invalid JSON" in client.calls[1].prompt
    assert "total: Field required" in client.calls[2].prompt
    assert "Invalid JSON" not in client.calls[2].prompt


def test_model_call_failure_becomes_a_stage_error_without_retry() -> None:
    class Broken:
        model = "m"
        calls = 0

        def complete(self, prompt, *, text, image, json_schema) -> str:
            Broken.calls += 1
            raise ConnectionError("secret-token in url")

    with pytest.raises(StageError, match=r"model could not answer right now \(ConnectionError\)") as err:
        extract(TOY, Broken(), text="x", clock=lambda: NOW)
    assert err.value.stage == "extract" and Broken.calls == 1
    assert isinstance(err.value.__cause__, ConnectionError)
    assert "secret-token" not in err.value.message


@given(st.lists(st.sampled_from(INVALID), max_size=DEFAULT_RETRIES))
def test_up_to_two_invalid_responses_then_a_valid_one_succeeds(bad: list[str]) -> None:
    client = FakeLLMClient([*bad, VALID])
    assert run(client).claims == {"store": "Cafe", "total": "12.50"}
    assert len(client.calls) == len(bad) + 1


@given(st.lists(st.sampled_from(INVALID), min_size=3, max_size=3))
def test_three_invalid_responses_always_raise(bad: list[str]) -> None:
    client = FakeLLMClient([*bad, VALID])
    with pytest.raises(StageError) as err:
        run(client)
    assert err.value.stage == "extract" and len(client.calls) == 3


def test_the_retry_prompt_carries_the_field_errors_and_the_attempt_count_is_reported() -> None:
    client = FakeLLMClient(["{}", '{"store": 1, "total": "1"}'])
    with pytest.raises(StageError) as err:
        extract(TOY, client, text="x", clock=lambda: NOW, retries=1)
    assert "after 2 attempts" in err.value.message and len(client.calls) == 2
    assert client.calls[0].prompt != client.calls[1].prompt
    assert "store: Field required" in client.calls[1].prompt


def test_retries_zero_makes_one_call() -> None:
    client = FakeLLMClient(["{}", VALID])
    with pytest.raises(StageError, match="after 1 attempts"):
        extract(TOY, client, text="x", clock=lambda: NOW, retries=0)
    assert len(client.calls) == 1


@pytest.mark.parametrize("retries", [-1, MAX_RETRIES_LIMIT + 1, True, 1.5])
def test_an_out_of_range_retry_count_is_refused_before_any_call(retries) -> None:
    client = FakeLLMClient([VALID])
    with pytest.raises(StageError, match="retry count") as err:
        extract(TOY, client, text="x", clock=lambda: NOW, retries=retries)
    assert err.value.stage == "extract" and client.calls == []


def test_no_new_attempt_starts_after_the_time_limit() -> None:
    ticks = iter([0.0, RETRY_START_LIMIT + 1, RETRY_START_LIMIT + 2])
    client = FakeLLMClient(["{}", VALID])
    with pytest.raises(StageError, match="after 1 attempts"):
        extract(TOY, client, text="x", clock=lambda: NOW, monotonic=lambda: next(ticks))
    assert len(client.calls) == 1 and client.remaining == 1


@given(st.integers(0, MAX_RETRIES_LIMIT), st.data())
def test_any_retry_count_allows_exactly_that_many_extra_calls(retries: int, data) -> None:
    bad = data.draw(st.lists(st.sampled_from(INVALID), min_size=retries + 1, max_size=retries + 1))
    client = FakeLLMClient([*bad, VALID])
    with pytest.raises(StageError) as err:
        extract(TOY, client, text="x", clock=lambda: NOW, retries=retries)
    assert len(client.calls) == retries + 1 and f"after {retries + 1} attempts" in err.value.message
    ok = FakeLLMClient([*bad[:retries], VALID])
    assert extract(TOY, ok, text="x", clock=lambda: NOW, retries=retries).claims["store"] == "Cafe"


def test_extract_module_is_generic_and_does_not_touch_storage() -> None:
    source = Path(core.extract.__file__).read_text(encoding="utf-8")
    assert not re.search(r"receipt|necromancer|datetime\.now\(|storage|session", source, re.I)
    probe = (
        "import sys, core.extract\n"
        "bad = [m for m in sys.modules if m.startswith(('core.storage', 'core.session', 'sqlalchemy'))]\n"
        "print(bad)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True,
        cwd=Path(core.extract.__file__).parents[1],
    )
    assert out.stdout.strip() == "[]"


# ---- the hint: one short line the caller states as fact ----------------------------------

import inspect  # noqa: E402

from tests.fakes import Call  # noqa: E402

HINT = "The input is written in English."
LABEL = "Information given by the user (trust it over guessing):"
HINT_LINE = f"{LABEL} {HINT}"


def test_a_hint_goes_at_the_end_of_the_prompt_after_a_blank_line() -> None:
    client = FakeLLMClient([VALID])
    run(client, hint=HINT)
    assert client.calls[0].prompt == "Extract the toy.\n\n" + HINT_LINE


def test_a_prompt_that_already_ends_with_newlines_still_gets_exactly_one_blank_line() -> None:
    pack = replace(TOY, prompt="Line one.\nLine two.\n\n")
    client = FakeLLMClient([VALID])
    extract(pack, client, text="x", clock=lambda: NOW, hint=HINT)
    assert client.calls[0].prompt == "Line one.\nLine two.\n\n" + HINT_LINE


@pytest.mark.parametrize("hint", ["IDR", "  padded  ", "Mata uang struk: rupiah.", "\u65e5\u672c\u8a9e\u306e\u30d2\u30f3\u30c8", "ok \U0001f642"])
def test_a_short_plain_hint_is_added_with_its_spaces_stripped(hint: str) -> None:
    client = FakeLLMClient([VALID])
    run(client, hint=hint)
    assert client.calls[0].prompt == f"Extract the toy.\n\n{LABEL} {hint.strip()}"


def test_the_hint_does_not_change_the_input_or_the_schema_the_model_gets() -> None:
    plain, hinted = FakeLLMClient([VALID]), FakeLLMClient([VALID])
    run(plain, text=None, image=b"\x89PNG")
    run(hinted, text=None, image=b"\x89PNG", hint=HINT)
    a, b = plain.calls[0], hinted.calls[0]
    assert (a.text, a.image, a.json_schema) == (b.text, b.image, b.json_schema) and a.prompt != b.prompt


def test_the_retry_prompt_keeps_the_hint_on_every_retry() -> None:
    client = FakeLLMClient(["not json", '{"store": "a"}', VALID])
    run(client, hint=HINT)
    first, second, third = (call.prompt for call in client.calls)
    assert first == "Extract the toy.\n\n" + HINT_LINE
    assert second.startswith(first + "\n\nYour previous answer was rejected by schema validation: (root): Invalid JSON")
    assert third.startswith(first + "\n\nYour previous answer was rejected by schema validation: total: Field required")
    assert HINT_LINE in second and HINT_LINE in third and second.count(HINT) == 1 and third.count(HINT) == 1


def test_the_retry_prompt_without_a_hint_is_unchanged() -> None:
    client = FakeLLMClient(["not json", VALID])
    run(client)
    assert client.calls[1].prompt.startswith("Extract the toy.\n\nYour previous answer was rejected")
    assert LABEL not in client.calls[0].prompt + client.calls[1].prompt


@pytest.mark.parametrize("hint", [None, "", " ", "   ", "\t", "\n", " \r\n ", "\u2003", "\n\n\n"])
def test_a_missing_or_blank_hint_gives_the_same_call_as_no_hint(hint) -> None:
    without, with_blank = FakeLLMClient([VALID]), FakeLLMClient([VALID])
    run(without)
    run(with_blank, hint=hint)
    assert with_blank.calls[0].prompt.encode() == without.calls[0].prompt.encode() == b"Extract the toy."
    assert with_blank.calls == without.calls


TOO_LONG = "x" * 201
BAD_HINTS = {
    "too long": TOO_LONG,
    "too long with spaces around": " " + "x" * 200,
    "newline": "line one\nline two",
    "trailing newline": "IDR\n",
    "carriage return": "a\rb",
    "tab": "a\tb",
    "null byte": "a\x00b",
    "escape": "a\x1bb",
    "vertical tab": "a\x0bb",
    "next line": "a\x85b",
    "line separator": "a\u2028b",
    "paragraph separator": "a\u2029b",
    "zero width space": "a\u200bb",
    "right to left override": "a\u202eb",
    "delete": "a\x7fb",
}


@pytest.mark.parametrize("hint", list(BAD_HINTS.values()), ids=list(BAD_HINTS))
def test_a_long_or_multiline_or_control_hint_raises_before_any_model_call(hint: str) -> None:
    client = FakeLLMClient([VALID])
    with pytest.raises(StageError) as err:
        run(client, hint=hint)
    assert err.value.stage == "extract"
    assert client.calls == [] and client.remaining == 1  # the model was never asked
    assert hint.strip() not in err.value.message  # the message never repeats the hint


def test_the_error_messages_say_what_is_wrong() -> None:
    with pytest.raises(StageError, match="too long. Use at most 200 characters"):
        run(FakeLLMClient([VALID]), hint=TOO_LONG)
    with pytest.raises(StageError, match="one line of plain text, with no control characters"):
        run(FakeLLMClient([VALID]), hint="a\nb")


def test_the_limit_is_200_characters_counted_on_the_hint_as_given() -> None:
    assert core.extract.MAX_HINT_CHARS == 200
    client = FakeLLMClient([VALID])
    run(client, hint="x" * 200)
    assert client.calls[0].prompt.endswith("x" * 200)
    padded = FakeLLMClient([VALID])
    run(padded, hint=" " + "x" * 198 + " ")  # 200 characters with spaces around
    assert padded.calls[0].prompt == f"Extract the toy.\n\n{LABEL} " + "x" * 198  # the spaces are stripped


def test_a_bad_hint_stops_before_the_model_even_when_the_input_is_fine_and_a_bad_input_is_still_reported() -> None:
    with pytest.raises(StageError, match="No input"):
        run(FakeLLMClient([VALID]), text=None, hint="x" * 500)  # the input is checked first


def test_the_hint_is_a_keyword_only_argument_that_defaults_to_none() -> None:
    parameter = inspect.signature(extract).parameters["hint"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is None


@given(st.text(
    alphabet=st.one_of(
        st.characters(blacklist_categories=("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs")), st.just(" ")),
    max_size=200,
))
def test_for_any_printable_single_line_hint_the_first_prompt_ends_with_the_stripped_hint(hint: str) -> None:
    assert hint.isprintable() and len(hint) <= 200
    client = FakeLLMClient([VALID])
    run(client, hint=hint)
    assert len(client.calls) == 1
    prompt, stripped = client.calls[0].prompt, hint.strip()
    if stripped:
        assert prompt.endswith(stripped) and prompt == f"Extract the toy.\n\n{LABEL} {stripped}"
    else:
        assert prompt == "Extract the toy."  # a blank hint is no hint


def test_the_call_record_for_a_hinted_call_has_the_same_shape_as_any_other() -> None:
    client = FakeLLMClient([VALID])
    run(client, hint=HINT)
    assert isinstance(client.calls[0], Call) and client.calls[0].text == "some input"


def test_the_core_sources_that_handle_the_hint_name_no_domain_word() -> None:
    domain = re.compile(r"currenc|receipt|invoice|\bIDR\b|\bUSD\b|rupiah|dollar|\bcafe\b|necromancer", re.I)
    for module in (core.extract, __import__("core.pipeline", fromlist=["x"])):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert not domain.search(source), module.__name__
