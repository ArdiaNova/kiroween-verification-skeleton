"""Size limits for claims schemas that stay out of the JSON schema sent to the model.

Gemini refuses a response schema with length limits ("too many states for serving"), so
packs check sizes with these validators instead of Field(max_length=...). The JSON schema
is still generated from the model; it just does not carry the limits.
"""
from __future__ import annotations

from collections.abc import Sized
from typing import TypeVar

from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

T = TypeVar("T", bound=Sized)


def at_most(limit: int, unit: str) -> AfterValidator:
    """A validator that refuses a value longer than `limit` (unit: "characters" or "items")."""
    def check(value: T) -> T:
        if len(value) > limit:
            raise PydanticCustomError("too_long", "At most {limit} {unit}.", {"limit": limit, "unit": unit})
        return value
    return AfterValidator(check)
