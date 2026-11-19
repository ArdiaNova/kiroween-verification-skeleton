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
from core.extract import MAX_RETRIES, extract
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
    assert len(client.calls) == MAX_RETRIES + 1 == 3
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

    with pytest.raises(StageError, match=r"model call failed \(ConnectionError\)") as err:
        extract(TOY, Broken(), text="x", clock=lambda: NOW)
    assert err.value.stage == "extract" and Broken.calls == 1
    assert isinstance(err.value.__cause__, ConnectionError)
    assert "secret-token" not in err.value.message


@given(st.lists(st.sampled_from(INVALID), max_size=MAX_RETRIES))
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
