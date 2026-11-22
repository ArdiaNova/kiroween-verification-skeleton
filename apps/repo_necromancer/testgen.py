"""Turn validated claims into a Hypothesis test module from fixed templates.

No model-written code is ever used. Each claim kind has one template. A template is
filled only with values that passed validation: a Python identifier, a fixed argument
type, or a finite Decimal. The claim statement is written as a string literal
(repr), never as code. The module imports the checked code as `target` and calls
`target.<function>`, so a function name cannot clash with names the module uses.
"""
from __future__ import annotations

import keyword
from decimal import Decimal, InvalidOperation

from apps.repo_necromancer.schema import CLAIM_KINDS, REQUIRED_PARAMS, CodeClaim, CodeClaims
from core.errors import StageError

MAX_EXAMPLES = 200
STRATEGIES = {
    "int": "st.integers()",
    "float": "st.floats(allow_nan=False, allow_infinity=False)",
    "str": "st.text()",
    "decimal": "st.decimals(allow_nan=False, allow_infinity=False)",
}
HEADER = (
    "from decimal import Decimal\n\n"
    "from hypothesis import given, settings, strategies as st\n\n"
    "import target\n"
)
_TEMPLATES = {
    "non_negative": "    assert target.{function}(x) >= 0",
    "idempotent": "    once = target.{function}(x)\n    assert target.{function}(once) == once",
    "bounded": "    assert Decimal({lo!r}) <= Decimal(target.{function}(x)) <= Decimal({hi!r})",
    "round_trip": "    assert target.{inverse}(target.{function}(x)) == x",
}


def _fail(claim: CodeClaim, message: str) -> StageError:
    return StageError("verify", f"Cannot generate a test for claim {claim.id!r}: {message}")


def _identifier(claim: CodeClaim, key: str) -> str:
    value = claim.params[key].strip()
    if not value.isidentifier() or keyword.iskeyword(value) or not value.isascii():
        raise _fail(claim, f"{key} must be a plain Python name.")
    return value


def _number(claim: CodeClaim, key: str) -> str:
    try:
        number = Decimal(claim.params[key].strip())
    except InvalidOperation:
        raise _fail(claim, f"{key} must be a number.") from None
    if not number.is_finite():
        raise _fail(claim, f"{key} must be a finite number.")
    return str(number)


def _values(claim: CodeClaim) -> dict[str, str]:
    if claim.kind not in CLAIM_KINDS:
        raise _fail(claim, f"unsupported kind {claim.kind!r}.")
    missing = [k for k in REQUIRED_PARAMS[claim.kind] if not claim.params.get(k, "").strip()]
    if missing:
        raise _fail(claim, f"missing params: {', '.join(missing)}.")
    arg_type = claim.params["arg_type"].strip()
    if arg_type not in STRATEGIES:
        raise _fail(claim, f"arg_type must be one of {', '.join(STRATEGIES)}.")
    values = {"function": _identifier(claim, "function"), "strategy": STRATEGIES[arg_type]}
    if claim.kind == "round_trip":
        values["inverse"] = _identifier(claim, "inverse")
    if claim.kind == "bounded":
        values["lo"], values["hi"] = _number(claim, "min"), _number(claim, "max")
        if Decimal(values["lo"]) > Decimal(values["hi"]):
            raise _fail(claim, "min must not be greater than max.")
    return values


def claim_test(claim: CodeClaim, index: int) -> str:
    """The test function source for one claim. `index` (from 1) names the test."""
    values = _values(claim)
    body = _TEMPLATES[claim.kind].format(**values)
    return (
        f"CLAIM_{index} = {claim.statement!r}\n\n"
        f"@settings(max_examples={MAX_EXAMPLES}, deadline=None)\n"
        f"@given({values['strategy']})\n"
        f"def test_claim_{index}(x):\n{body}\n"
    )


def generate_module(claims: CodeClaims) -> str:
    """A complete test module for all claims. Raises StageError("verify") on a bad claim."""
    tests = [claim_test(claim, i) for i, claim in enumerate(claims.claims, start=1)]
    return HEADER + "\n\n" + "\n\n".join(tests)
