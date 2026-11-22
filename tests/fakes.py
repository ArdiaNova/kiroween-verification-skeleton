"""Test doubles. Core tests use FakeLLMClient instead of a real model."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta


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


class FakeClock:
    """A clock the test controls. Pass it wherever the Core takes a Clock."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


class FakeTranscriber:
    """Returns a fixed transcript (or raises) and records the audio it was given."""

    def __init__(self, transcript: str = "", error: Exception | None = None) -> None:
        self.transcript, self.error = transcript, error
        self.calls: list[bytes] = []

    def transcribe(self, audio: bytes) -> str:
        self.calls.append(audio)
        if self.error is not None:
            raise self.error
        return self.transcript
