"""Try the primary client, and use a backup client when the primary provider fails.

After a provider failure the primary rests for COOLDOWN_SECONDS: calls go straight to the
backup, so a busy provider does not cost every request a slow failure. An image request
still goes to the primary when the backup cannot read images.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

from core.errors import LLMProviderError
from core.llm import LLMClient

log = logging.getLogger(__name__)

COOLDOWN_SECONDS = 60.0


def reads_images(client: LLMClient) -> bool:
    return bool(getattr(client, "supports_images", True))


class FallbackClient:
    """`model` is the model that answered the most recent call in this thread."""

    def __init__(
        self,
        primary: LLMClient,
        backup: LLMClient,
        *,
        cooldown: float = COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self._backup = backup
        self._cooldown = cooldown
        self._clock = clock
        self._rest_until = 0.0
        self._local = threading.local()

    @property
    def model(self) -> str:
        return getattr(self._local, "model", self._primary.model)

    @property
    def supports_images(self) -> bool:
        return reads_images(self._primary) or reads_images(self._backup)

    def complete(
        self, prompt: str, *, text: str | None, image: bytes | None, json_schema: dict
    ) -> str:
        backup_ok = not image or reads_images(self._backup)
        if not backup_ok or self._clock() >= self._rest_until:
            try:
                answer = self._primary.complete(prompt, text=text, image=image, json_schema=json_schema)
                self._rest_until = 0.0
                self._local.model = self._primary.model
                self._local.from_backup = False
                return answer
            except LLMProviderError as exc:
                if not backup_ok:
                    raise
                self._rest_until = self._clock() + self._cooldown
                log.warning("Primary model failed (%s). Using the backup.", type(exc).__name__)
        answer = self._backup.complete(prompt, text=text, image=image, json_schema=json_schema)
        self._local.model = self._backup.model
        self._local.from_backup = True
        return answer

    def answer_rejected(self) -> None:
        """The caller found the last answer unusable. If the backup gave it, the next call tries the primary again."""
        if not getattr(self._local, "from_backup", False):
            return
        self._rest_until = 0.0
        notify = getattr(self._backup, "answer_rejected", None)
        if callable(notify):
            notify()
