"""DeepSeek provider and fallback tests. HTTP is mocked."""
from __future__ import annotations

import json

import httpx
import pytest

from core.errors import LLMProviderError
from core.llm_deepseek import DeepSeekClient, DeepSeekError
from core.llm_fallback import FallbackClient
from core.llm_gemini import GeminiError
from tests.fakes import FakeLLMClient


class Failing:
    model = "primary"

    def complete(self, prompt, *, text, image, json_schema):
        raise GeminiError("busy")


def deepseek(handler) -> DeepSeekClient:
    return DeepSeekClient("ds-key", "m", http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_deepseek_request_and_result() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}}]})

    out = deepseek(handler).complete("P", text="hi", image=None, json_schema={"type": "object"})
    assert out == '{"a": 1}'
    req = seen[0]
    assert req.headers["authorization"] == "Bearer ds-key"
    body = json.loads(req.content)
    assert body["response_format"] == {"type": "json_object"}
    assert "JSON" in body["messages"][0]["content"] and '"type": "object"' in body["messages"][0]["content"]
    assert body["messages"][1]["content"] == "hi"


def test_deepseek_refuses_images_and_hides_key_on_error() -> None:
    client = deepseek(lambda r: httpx.Response(401, text="ds-key"))
    with pytest.raises(DeepSeekError, match="images"):
        client.complete("P", text=None, image=b"x", json_schema={})
    with pytest.raises(DeepSeekError) as info:
        client.complete("P", text="x", image=None, json_schema={})
    assert "ds-key" not in str(info.value)


def test_deepseek_from_env() -> None:
    assert DeepSeekClient.from_env({"LLM_FALLBACK_API_KEY": "k"}).model == "deepseek-flash"
    with pytest.raises(ValueError):
        DeepSeekClient.from_env({})


def test_fallback_uses_primary_when_it_works() -> None:
    primary, backup = FakeLLMClient(["P"], model="p"), FakeLLMClient(["B"], model="b")
    client = FallbackClient(primary, backup)
    assert client.complete("x", text="t", image=None, json_schema={}) == "P"
    assert client.model == "p" and backup.remaining == 1


def test_fallback_uses_backup_when_primary_provider_fails() -> None:
    backup = FakeLLMClient(["B"], model="b")
    client = FallbackClient(Failing(), backup)
    assert client.complete("x", text="t", image=None, json_schema={}) == "B"
    assert client.model == "b"


def test_fallback_does_not_hide_unrelated_errors() -> None:
    class Broken(Failing):
        def complete(self, *a, **k):
            raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        FallbackClient(Broken(), FakeLLMClient(["B"])).complete("x", text="t", image=None, json_schema={})


def test_image_request_keeps_primary_error_when_backup_has_no_vision() -> None:
    backup = deepseek(lambda r: httpx.Response(200))
    with pytest.raises(LLMProviderError, match="busy"):
        FallbackClient(Failing(), backup).complete("x", text=None, image=b"x", json_schema={})


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Counting(Failing):
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *a, **k):
        self.calls += 1
        raise GeminiError("busy")


def test_a_failed_primary_rests_for_the_cooldown_then_is_tried_again() -> None:
    clock, primary = Clock(), Counting()
    client = FallbackClient(primary, FakeLLMClient(["B1", "B2", "B3"], model="b"), cooldown=60, clock=clock)
    assert client.complete("x", text="t", image=None, json_schema={}) == "B1"
    assert client.complete("x", text="t", image=None, json_schema={}) == "B2" and primary.calls == 1  # resting
    clock.now += 61
    assert client.complete("x", text="t", image=None, json_schema={}) == "B3" and primary.calls == 2


def test_an_image_still_goes_to_a_resting_primary_when_the_backup_cannot_read_images() -> None:
    clock, primary = Clock(), Counting()
    class TextOnly(Failing):
        supports_images = False
    client = FallbackClient(primary, TextOnly(), cooldown=60, clock=clock)
    with pytest.raises(LLMProviderError):
        client.complete("x", text="t", image=None, json_schema={})  # the text backup fails here
    with pytest.raises(LLMProviderError, match="busy"):
        client.complete("x", text=None, image=b"x", json_schema={})
    assert primary.calls == 2


def test_a_chain_of_two_vision_models_and_a_text_model_reads_images_with_the_second() -> None:
    second = FakeLLMClient(["S"], model="second")
    chain = FallbackClient(Failing(), FallbackClient(second, deepseek(lambda r: httpx.Response(200))))
    assert chain.supports_images is True
    assert chain.complete("x", text=None, image=b"x", json_schema={}) == "S" and chain.model == "second"


class BusyThenGood:
    """Fails once (a busy provider), then answers well."""
    model = "primary"

    def __init__(self, answer: str) -> None:
        self.calls, self._answer = 0, answer

    def complete(self, prompt, *, text, image, json_schema):
        self.calls += 1
        if self.calls == 1:
            raise GeminiError("busy")
        return self._answer


def test_a_rejected_backup_answer_sends_the_next_call_to_the_primary_again() -> None:
    primary, backup = BusyThenGood("P"), FakeLLMClient(["bad", "bad"], model="b")
    client = FallbackClient(primary, backup, cooldown=60, clock=Clock())
    assert client.complete("x", text="t", image=None, json_schema={}) == "bad"
    client.answer_rejected()
    assert client.complete("x", text="t", image=None, json_schema={}) == "P" and client.model == "primary"
    client.answer_rejected()  # the primary's own answer: nothing changes
    assert primary.calls == 2


def test_without_a_rejection_the_resting_primary_stays_resting() -> None:
    primary = BusyThenGood("P")
    client = FallbackClient(primary, FakeLLMClient(["b1", "b2"], model="b"), cooldown=60, clock=Clock())
    client.complete("x", text="t", image=None, json_schema={})
    client.complete("x", text="t", image=None, json_schema={})
    assert primary.calls == 1


def test_the_root_cause_scenario_invalid_backup_answers_no_longer_pin_every_retry_to_the_backup() -> None:
    """The primary times out once; the backup answers badly. The retry must reach the primary."""
    from datetime import datetime, timezone
    from core.extract import extract
    from tests.test_extract import TOY, VALID
    primary = BusyThenGood(VALID)
    chain = FallbackClient(primary, FakeLLMClient(["{}", "{}", "{}"], model="b"), cooldown=60, clock=Clock())
    result = extract(TOY, chain, text="x", clock=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    assert result.claims["store"] == "Cafe" and result.model == "primary"
    assert primary.calls == 2
