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
