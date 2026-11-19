import inspect

import pytest
from hypothesis import given
from hypothesis import strategies as st

import core.llm
from core.llm import LLMClient
from tests.fakes import Call, FakeLLMClient

SCHEMA = {"type": "object", "properties": {"total": {"type": "string"}}}


def ask(client: LLMClient, prompt: str = "p") -> str:
    return client.complete(prompt, text="t", image=None, json_schema=SCHEMA)


def test_fake_satisfies_the_protocol() -> None:
    client: LLMClient = FakeLLMClient(["a"])  # typed assignment, checked by type checkers
    assert isinstance(client, LLMClient)  # runtime check: has `model` and `complete`


def test_objects_missing_a_member_do_not_satisfy_the_protocol() -> None:
    class NoModel:
        def complete(self, prompt, *, text, image, json_schema) -> str:
            return ""

    class NoComplete:
        model = "m"

    assert not isinstance(NoModel(), LLMClient)
    assert not isinstance(NoComplete(), LLMClient)


def test_protocol_signature_matches_the_design() -> None:
    params = inspect.signature(LLMClient.complete).parameters
    assert list(params) == ["self", "prompt", "text", "image", "json_schema"]
    assert all(params[n].kind is inspect.Parameter.KEYWORD_ONLY for n in ("text", "image", "json_schema"))
    assert LLMClient.__annotations__ == {"model": "str"}


def test_llm_module_defines_only_the_protocol() -> None:
    classes = {n for n, v in vars(core.llm).items() if inspect.isclass(v) and v.__module__ == "core.llm"}
    assert classes == {"LLMClient"}


def test_returns_queued_responses_in_order() -> None:
    client = FakeLLMClient(["one", "two"])
    client.queue("three")
    assert [ask(client), ask(client), ask(client)] == ["one", "two", "three"]
    assert client.remaining == 0


@given(st.lists(st.text(), max_size=20))
def test_any_queue_comes_back_in_order(responses: list[str]) -> None:
    client = FakeLLMClient(responses)
    assert [ask(client) for _ in responses] == responses


def test_exposes_its_model_name() -> None:
    assert FakeLLMClient().model == "fake-model"
    assert FakeLLMClient(model="gpt-test").model == "gpt-test"


def test_records_every_call_with_all_arguments() -> None:
    client = FakeLLMClient(["a", "b"])
    client.complete("first", text="hello", image=None, json_schema=SCHEMA)
    client.complete("second", text=None, image=b"\x89PNG", json_schema={})
    assert client.calls == [
        Call(prompt="first", text="hello", image=None, json_schema=SCHEMA),
        Call(prompt="second", text=None, image=b"\x89PNG", json_schema={}),
    ]


def test_empty_queue_raises_a_clear_error() -> None:
    client = FakeLLMClient()
    with pytest.raises(RuntimeError, match="no queued response left.*already answered 0 call"):
        ask(client)
    assert client.calls == []  # the failed call is not recorded


def test_queue_running_out_raises_and_reports_the_call_count() -> None:
    client = FakeLLMClient(["only"])
    ask(client)
    with pytest.raises(RuntimeError, match="already answered 1 call"):
        ask(client)
    client.queue("more")  # the fake can be refilled afterwards
    assert ask(client) == "more"
