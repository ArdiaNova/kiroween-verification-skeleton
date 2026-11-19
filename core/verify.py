"""Verify stage: run the pack's rules, then its post_verify hook, on the claims.

Rules are pure functions supplied by the pack. A rule that raises, or returns
anything but a list of Finding, stops the pipeline with StageError("verify").
The model is never involved. The current time comes from the injected clock.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ValidationError

from core.clock import Clock, utc_now
from core.errors import StageError
from core.extract import describe_errors
from core.models import Finding, RuleContext
from core.pack import DomainPack
from core.storage.base import Storage

HISTORY_LIMIT = 200  # most recent Records of the same pack and owner given to rules


def verify(
    pack: DomainPack,
    claims: dict[str, Any],
    *,
    owner: str,
    storage: Storage,
    clock: Clock = utc_now,
) -> list[Finding]:
    typed = _typed(pack, claims)
    history = tuple(storage.list(pack.name, owner, HISTORY_LIMIT))
    context = RuleContext(now=clock(), history=history)
    findings: list[Finding] = []
    for rule in pack.rules:
        findings += _run(rule, typed, context)
    if pack.post_verify is not None:
        findings += _run(pack.post_verify, typed, context)
    return findings


def _typed(pack: DomainPack, claims: dict[str, Any]) -> BaseModel:
    try:
        return pack.schema.model_validate(claims)
    except ValidationError as exc:
        message = f"The claims do not match the schema: {describe_errors(exc)}"
        raise StageError("verify", message) from exc


def _run(rule: Any, claims: BaseModel, context: RuleContext) -> list[Finding]:
    name = getattr(rule, "__name__", repr(rule))
    try:
        result = rule(claims, context)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {str(exc)[:300]}"
        raise StageError("verify", f"Rule {name} failed: {detail}") from exc
    if not isinstance(result, list) or not all(isinstance(f, Finding) for f in result):
        raise StageError("verify", f"Rule {name} must return a list of Finding objects.")
    return result
