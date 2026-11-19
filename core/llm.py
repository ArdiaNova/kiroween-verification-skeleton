"""The model interface. The Core talks to any model through this protocol only.

Provider implementations are not part of this module.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class LLMClient(Protocol):
    model: str

    def complete(
        self,
        prompt: str,
        *,
        text: str | None,
        image: bytes | None,
        json_schema: dict,
    ) -> str: ...
