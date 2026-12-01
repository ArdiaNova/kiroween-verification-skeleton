"""Google Gemini provider behind the LLMClient protocol (REST, via httpx).

Reads LLM_API_KEY and LLM_MODEL. Rate-limit and overload answers (429, 500, 503)
are retried a little, then raised as GeminiOverloadedError so the cause is clear.
"""
from __future__ import annotations

import base64
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from core.errors import LLMProviderError

DEFAULT_MODEL = "gemini-3.1-flash-lite"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
RETRY_STATUSES = frozenset({429, 500, 503})
RETRY_DELAYS = (1.0, 3.0)


class GeminiError(LLMProviderError):
    """The Gemini call failed. The message never contains the API key."""


class GeminiOverloadedError(GeminiError):
    """Gemini is rate limiting or overloaded (high traffic). Try again later."""


def _mime_type(image: bytes) -> str:
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if image.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    raise GeminiError("Unsupported image type. Use PNG, JPEG or WebP.")


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,  # a slow answer gives way to the backup instead of the host's time limit
    ) -> None:
        if not api_key:
            raise ValueError("LLM_API_KEY is empty.")
        self.model = model
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=timeout)
        self._sleep = sleep

    @classmethod
    def from_env(cls, environ: Mapping[str, str], **kwargs: Any) -> GeminiClient:
        key = environ.get("LLM_API_KEY", "")
        return cls(key, environ.get("LLM_MODEL") or DEFAULT_MODEL, **kwargs)

    def complete(
        self, prompt: str, *, text: str | None, image: bytes | None, json_schema: dict
    ) -> str:
        body = self._body(prompt, text, image, json_schema)
        data = self._post(body)
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise GeminiError("Gemini returned no text (blocked or empty answer).") from exc

    def _body(self, prompt: str, text: str | None, image: bytes | None, schema: dict) -> dict:
        parts: list[dict] = [{"text": prompt}]
        if text:
            parts.append({"text": text})
        if image:
            encoded = base64.b64encode(image).decode("ascii")
            parts.append({"inline_data": {"mime_type": _mime_type(image), "data": encoded}})
        return {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "temperature": 0,
            },
        }

    def _post(self, body: dict) -> dict:
        url = f"{BASE_URL}/{self.model}:generateContent"
        headers = {"x-goog-api-key": self._api_key}
        for delay in (*RETRY_DELAYS, None):
            try:
                response = self._http.post(url, json=body, headers=headers)
            except httpx.TransportError as exc:
                raise GeminiError(f"Could not reach Gemini ({type(exc).__name__}).") from exc
            if response.status_code == 200:
                return response.json()
            if response.status_code not in RETRY_STATUSES:
                raise GeminiError(f"Gemini returned HTTP {response.status_code}.")
            if delay is None:
                raise GeminiOverloadedError(
                    f"Gemini is busy or rate limited (HTTP {response.status_code})."
                )
            self._sleep(delay)
        raise AssertionError("unreachable")


def _audio_mime_type(audio: bytes) -> str:
    if audio.startswith(b"OggS"):
        return "audio/ogg"
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        return "audio/wav"
    if audio.startswith(b"fLaC"):
        return "audio/flac"
    if audio.startswith(b"ID3") or audio[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return "audio/mp3"
    raise GeminiError("Unsupported audio type. Use OGG, WAV, MP3 or FLAC.")


TRANSCRIBE_PROMPT = (
    "Transcribe the speech in this audio. Write only what is said, in the language spoken. "
    "Do not translate, summarize or add comments. If there is no speech, answer with an empty text."
)


class GeminiTranscriber:
    """Audio to text with Gemini. Follows the core.transcribe.Transcriber protocol."""

    def __init__(self, client: GeminiClient) -> None:
        self._client = client

    def transcribe(self, audio: bytes) -> str:
        encoded = base64.b64encode(audio).decode("ascii")
        parts = [{"text": TRANSCRIBE_PROMPT}, {"inline_data": {"mime_type": _audio_mime_type(audio), "data": encoded}}]
        data = self._client._post({"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": 0}})
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError):
            return ""  # no text in the answer: the caller reports that no speech was found
