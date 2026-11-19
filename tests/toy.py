"""A toy Domain Pack for Core tests. Keeps the Core tests free of real domains."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from decimal import Decimal

from pydantic import Field

from core.models import Claim, Finding, RuleContext, Severity
from core.pack import DomainPack
from packs._template.pack import PACK as TEMPLATE


class ToyItem(Claim):
    name: str = Field(description="Item name.")
    price: Decimal = Field(description="Item price.")


class ToyClaims(Claim):
    store: str = Field(description="Name of the store.")
    total: Decimal = Field(description="Total amount.")
    items: list[ToyItem] = Field(default_factory=list, description="Line items.")


def total_positive(claims: ToyClaims, ctx: RuleContext) -> list[Finding]:
    if claims.total > 0:
        return []
    return [
        Finding(
            rule_id="total_positive",
            severity=Severity.error,
            message="Total must be positive.",
            evidence={"total": claims.total},
        )
    ]


def make_pack(
    rules: Sequence[Callable] = (total_positive,),
    post_verify: Callable | None = None,
) -> DomainPack:
    return replace(
        TEMPLATE,
        name="toy",
        schema=ToyClaims,
        prompt="Extract the toy.",
        prompt_version="toy-v3",
        rules=list(rules),
        post_verify=post_verify,
    )


def response(total: str = "12.50", store: str = "Cafe", items: list[dict] | None = None) -> str:
    data = {"store": store, "total": total, "items": items or []}
    return json.dumps(data)
