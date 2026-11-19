"""Test doubles. Core tests use FakeLLMClient instead of a real model."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Call:
    prompt: str
    text: str | None
    image: bytes | None
    json_schema: dict


class FakeLLMClient:
    """Returns queued responses in order and records every call."""

    def __init__(self, responses: Iterable[str] = (), model: str = "fake-model") -> None:
        self.model = model
        self.calls: list[Call] = []
        self._queue: list[str] = list(responses)

    def queue(self, *responses: str) -> None:
        self._queue.extend(responses)

    @property
    def remaining(self) -> int:
        return len(self._queue)

    def complete(
        self,
        prompt: str,
        *,
        text: str | None,
        image: bytes | None,
        json_schema: dict,
    ) -> str:
        if not self._queue:
            raise RuntimeError(
                f"FakeLLMClient has no queued response left (already answered "
                f"{len(self.calls)} call(s)). Queue more responses in the test."
            )
        self.calls.append(Call(prompt, text, image, json_schema))
        return self._queue.pop(0)
