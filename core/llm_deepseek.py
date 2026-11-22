"""DeepSeek provider (OpenAI-style chat API, via httpx). Text input only.

Reads LLM_FALLBACK_API_KEY and LLM_FALLBACK_MODEL. Image input is refused because
vision support for this API is not confirmed.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import httpx

from core.errors import LLMProviderError

DEFAULT_MODEL = "deepseek-flash"
URL = "https://api.deepseek.com/chat/completions"


class DeepSeekError(LLMProviderError):
    """The DeepSeek call failed. The message never contains the API key."""


class DeepSeekClient:
    supports_images = False

    def __init__(
        self, api_key: str, model: str = DEFAULT_MODEL, *,
        http: httpx.Client | None = None, timeout: float = 60.0,
    ) -> None:
        if not api_key:
            raise ValueError("LLM_FALLBACK_API_KEY is empty.")
        self.model = model
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=timeout)

    @classmethod
    def from_env(cls, environ: Mapping[str, str], **kwargs: Any) -> DeepSeekClient:
        key = environ.get("LLM_FALLBACK_API_KEY", "")
        return cls(key, environ.get("LLM_FALLBACK_MODEL") or DEFAULT_MODEL, **kwargs)

    def complete(
        self, prompt: str, *, text: str | None, image: bytes | None, json_schema: dict
    ) -> str:
        if image:
            raise DeepSeekError("The DeepSeek backup does not read images.")
        system = f"{prompt}\n\nAnswer with JSON only, matching this JSON schema:\n{json.dumps(json_schema)}"
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text or ""}],
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "stream": False,
        }
        data = self._post(body)
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise DeepSeekError("DeepSeek returned no text.") from exc

    def _post(self, body: dict) -> dict:
        try:
            response = self._http.post(URL, json=body, headers={"Authorization": f"Bearer {self._api_key}"})
        except httpx.TransportError as exc:
            raise DeepSeekError(f"Could not reach DeepSeek ({type(exc).__name__}).") from exc
        if response.status_code != 200:
            raise DeepSeekError(f"DeepSeek returned HTTP {response.status_code}.")
        return response.json()
