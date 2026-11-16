"""Domain Pack interface, registration, and lookup. Generic: no domain logic."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from core.errors import PackError
from core.models import Finding, RuleContext, ThemeTokens

# A rule is a pure function: (claims, context) -> findings. No I/O, no model calls.
Rule = Callable[[Any, RuleContext], list[Finding]]
PostVerify = Callable[[Any, RuleContext], list[Finding]]


@dataclass(frozen=True)
class DomainPack:
    name: str
    schema: type[BaseModel]  # claims schema
    prompt: str  # extraction prompt
    prompt_version: str
    rules: list[Rule]
    theme: ThemeTokens
    post_verify: PostVerify | None = None  # optional hook, runs after the rules


_registry: dict[str, DomainPack] = {}


def validate(pack: DomainPack) -> None:
    """Raise PackError naming the first missing part."""
    if not pack.name or not pack.name.strip():
        raise PackError("missing part: name")
    if pack.schema is None:
        raise PackError("missing part: schema")
    if not pack.prompt or not pack.prompt.strip():
        raise PackError("missing part: prompt")
    if not pack.prompt_version or not pack.prompt_version.strip():
        raise PackError("missing part: prompt_version")
    if pack.rules is None:
        raise PackError("missing part: rules")
    if pack.theme is None:
        raise PackError("missing part: theme")


def register(pack: DomainPack) -> None:
    """Validate and store a pack. Registering the same name again replaces it."""
    validate(pack)
    _registry[pack.name] = pack


def get(name: str) -> DomainPack:
    try:
        return _registry[name]
    except KeyError:
        raise PackError(f"unknown pack: {name}") from None
