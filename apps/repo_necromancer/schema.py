"""Claims schema for RepoNecromancer: behavioral claims about one Python function.

`kind` is a plain string on purpose. The allowed kinds are listed in CLAIM_KINDS
and in the field description. A claim with another kind is not dropped by the
schema: the `unsupported_kind` rule flags it, so the reviewer sees it.
`params` holds short strings only, so no number ever becomes a float.
"""
from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, Field

from core.bounds import at_most
from core.models import Claim

CLAIM_KINDS = ("non_negative", "idempotent", "bounded", "round_trip")
# Params each kind needs before a test can be generated for it.
REQUIRED_PARAMS: dict[str, tuple[str, ...]] = {
    "non_negative": ("function", "arg_type"),
    "idempotent": ("function", "arg_type"),
    "bounded": ("function", "arg_type", "min", "max"),
    "round_trip": ("function", "inverse", "arg_type"),
}
MAX_SOURCE_CHARS = 20_000


def _blank_for_null(value: Any) -> Any:
    """A param the reviewer cleared arrives as null. It is blank, so missing_params reports it."""
    if isinstance(value, dict):
        return {key: "" if item is None else item for key, item in value.items()}
    return value


Params = Annotated[dict[str, str], BeforeValidator(_blank_for_null)]


class CodeClaim(Claim):
    id: Annotated[str, at_most(50, "characters")] = Field(description='Short id for the claim, for example "c1".')
    statement: Annotated[str, at_most(1000, "characters")] = Field(description="The claim in one sentence, as the description makes it.")
    kind: Annotated[str, at_most(50, "characters")] = Field(
        description="Kind of claim. One of: " + ", ".join(CLAIM_KINDS) + "."
    )
    params: Params = Field(
        description=(
            "Values the test needs, all as strings. Keys: function (function name), "
            "arg_type (int, float, str or decimal), min and max (only for bounded), "
            "inverse (only for round_trip, the name of the inverse function)."
        )
    )


class CodeClaims(Claim):
    source: str = Field(
        max_length=MAX_SOURCE_CHARS,
        description="The Python source of the single function or module that is checked.",
    )
    description: Annotated[str, at_most(5000, "characters")] = Field(description="What the author says the code does.")
    claims: Annotated[list[CodeClaim], at_most(20, "claims")] = Field(description="Behavioral claims taken from the description.")
