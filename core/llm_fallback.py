"""Try the primary client, and use a backup client when the primary provider fails."""
from __future__ import annotations

import logging
import threading

from core.errors import LLMProviderError
from core.llm import LLMClient

log = logging.getLogger(__name__)


class FallbackClient:
    """`model` is the model that answered the most recent call in this thread."""

    def __init__(self, primary: LLMClient, backup: LLMClient) -> None:
        self._primary = primary
        self._backup = backup
        self._local = threading.local()

    @property
    def model(self) -> str:
        return getattr(self._local, "model", self._primary.model)

    def complete(
        self, prompt: str, *, text: str | None, image: bytes | None, json_schema: dict
    ) -> str:
        try:
            answer = self._primary.complete(prompt, text=text, image=image, json_schema=json_schema)
            self._local.model = self._primary.model
            return answer
        except LLMProviderError as exc:
            if image and not getattr(self._backup, "supports_images", True):
                raise
            log.warning("Primary model failed (%s). Using the backup.", type(exc).__name__)
        answer = self._backup.complete(prompt, text=text, image=image, json_schema=json_schema)
        self._local.model = self._backup.model
        return answer
