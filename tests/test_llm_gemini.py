"""Gemini provider tests. The HTTP layer is mocked, nothing leaves the machine."""
from __future__ import annotations

import base64
import json

import httpx
import pytest

from core.llm import LLMClient
from core.llm_gemini import (
    DEFAULT_MODEL, GeminiClient, GeminiError, GeminiOverloadedError, GeminiTranscriber,
)
from core.transcribe import Transcriber

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 8
OK = {"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}


def make(handler, **kw) -> tuple[GeminiClient, list[float]]:
    sleeps: list[float] = []
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiClient("secret-key", "m1", http=http, sleep=sleeps.append, **kw), sleeps


def test_is_an_llm_client() -> None:
    client, _ = make(lambda r: httpx.Response(200, json=OK))
    assert isinstance(client, LLMClient)


def test_text_request_shape_and_result() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=OK)

    client, _ = make(handler)
    out = client.complete("P", text="hello", image=None, json_schema={"type": "object"})
    assert out == '{"a": 1}'
    req = seen[0]
    assert req.url.path.endswith("/models/m1:generateContent")
    assert req.headers["x-goog-api-key"] == "secret-key"
    assert "secret-key" not in str(req.url)
    body = json.loads(req.content)
    assert body["contents"][0]["parts"] == [{"text": "P"}, {"text": "hello"}]
    cfg = body["generationConfig"]
    assert cfg["responseMimeType"] == "application/json"
    assert cfg["responseJsonSchema"] == {"type": "object"}


def test_image_is_sent_as_inline_data() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=OK)

    client, _ = make(handler)
    client.complete("P", text=None, image=PNG, json_schema={})
    part = seen[0]["contents"][0]["parts"][1]["inline_data"]
    assert part == {"mime_type": "image/png", "data": base64.b64encode(PNG).decode()}


def test_unknown_image_type_is_rejected() -> None:
    client, _ = make(lambda r: httpx.Response(200, json=OK))
    with pytest.raises(GeminiError):
        client.complete("P", text=None, image=b"not an image", json_schema={})


def test_busy_then_ok_retries() -> None:
    answers = [httpx.Response(503), httpx.Response(429), httpx.Response(200, json=OK)]
    client, sleeps = make(lambda r: answers.pop(0))
    assert client.complete("P", text="x", image=None, json_schema={}) == '{"a": 1}'
    assert len(sleeps) == 2


def test_persistent_busy_raises_overloaded() -> None:
    client, sleeps = make(lambda r: httpx.Response(503))
    with pytest.raises(GeminiOverloadedError, match="busy"):
        client.complete("P", text="x", image=None, json_schema={})
    assert len(sleeps) == 2


def test_other_http_error_is_not_retried_and_hides_key() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(400, text="secret-key leaked?")

    client, _ = make(handler)
    with pytest.raises(GeminiError) as info:
        client.complete("P", text="x", image=None, json_schema={})
    assert len(calls) == 1
    assert "secret-key" not in str(info.value)


def test_network_failure_becomes_gemini_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client, _ = make(handler)
    with pytest.raises(GeminiError, match="ConnectError"):
        client.complete("P", text="x", image=None, json_schema={})


def test_empty_answer_is_an_error() -> None:
    client, _ = make(lambda r: httpx.Response(200, json={"candidates": []}))
    with pytest.raises(GeminiError):
        client.complete("P", text="x", image=None, json_schema={})


def test_from_env_defaults_and_requires_key() -> None:
    assert GeminiClient.from_env({"LLM_API_KEY": "k"}).model == DEFAULT_MODEL
    assert GeminiClient.from_env({"LLM_API_KEY": "k", "LLM_MODEL": "x"}).model == "x"
    with pytest.raises(ValueError):
        GeminiClient.from_env({})


# ---- audio transcription ---------------------------------------------------------------------
OGG = b"OggS" + b"\x00" * 8


def test_the_transcriber_sends_the_audio_inline_without_a_json_schema_and_returns_the_text() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "dua kopi"}]}}]})

    client, _ = make(handler)
    transcriber = GeminiTranscriber(client)
    assert isinstance(transcriber, Transcriber) and transcriber.transcribe(OGG) == "dua kopi"
    body = seen[0]
    inline = body["contents"][0]["parts"][1]["inline_data"]
    assert inline == {"mime_type": "audio/ogg", "data": base64.b64encode(OGG).decode()}
    assert "responseJsonSchema" not in body["generationConfig"]


@pytest.mark.parametrize("audio, mime", [
    (b"OggS....", "audio/ogg"), (b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav"),
    (b"fLaC\x00", "audio/flac"), (b"ID3\x04", "audio/mp3"), (b"\xff\xfb\x90\x00", "audio/mp3"),
])
def test_audio_types_are_recognised_by_their_first_bytes(audio, mime) -> None:
    from core.llm_gemini import _audio_mime_type

    assert _audio_mime_type(audio) == mime


def test_an_unknown_audio_type_and_an_answer_without_text() -> None:
    client, _ = make(lambda r: httpx.Response(200, json={"candidates": []}))
    with pytest.raises(GeminiError, match="Unsupported audio"):
        GeminiTranscriber(client).transcribe(b"not audio")
    assert GeminiTranscriber(client).transcribe(OGG) == ""


def test_a_busy_gemini_is_reported_as_overloaded_for_audio_too() -> None:
    client, _ = make(lambda r: httpx.Response(503))
    with pytest.raises(GeminiOverloadedError):
        GeminiTranscriber(client).transcribe(OGG)
