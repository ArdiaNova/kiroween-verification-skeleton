"""Structural rule tests: one example test and one Hypothesis test per rule."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import core.pack as pack_module
from apps.repo_necromancer.pack import PACK
from apps.repo_necromancer.rules import RULES, empty_claim_list, missing_params, unsupported_kind
from apps.repo_necromancer.schema import CLAIM_KINDS, REQUIRED_PARAMS, CodeClaims
from core.models import RuleContext, Severity
from core.pack import register

CTX = RuleContext(now=datetime(2026, 3, 4, tzinfo=timezone.utc), history=[])
FAST = settings(max_examples=60, deadline=None)
FULL = {"function": "f", "arg_type": "int", "min": "0", "max": "9", "inverse": "g"}


def claim(id="c1", kind="non_negative", params=None) -> dict:
    params = {k: FULL[k] for k in REQUIRED_PARAMS.get(kind, ())} if params is None else params
    return {"id": id, "statement": "s", "kind": kind, "params": params}


def make(*claims: dict) -> CodeClaims:
    return CodeClaims.model_validate({"source": "def f(x): return x", "description": "d", "claims": list(claims)})


# ---- pack ---------------------------------------------------------------------
def test_pack_registers_with_all_rules() -> None:
    register(PACK)
    assert pack_module.get("repo_necromancer") is PACK
    assert PACK.rules == RULES and len(RULES) == 3


def test_schema_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        CodeClaims.model_validate({"source": "x", "description": "d", "claims": [], "extra": 1})


# ---- empty_claim_list -----------------------------------------------------------
def test_empty_claim_list_triggers_and_passes() -> None:
    (finding,) = empty_claim_list(make(), CTX)
    assert finding.rule_id == "empty_claim_list" and finding.severity is Severity.error
    assert empty_claim_list(make(claim()), CTX) == []


@FAST
@given(st.lists(st.sampled_from(CLAIM_KINDS), max_size=5))
def test_empty_claim_list_triggers_exactly_when_empty(kinds) -> None:
    claims = make(*[claim(id=f"c{i}", kind=k) for i, k in enumerate(kinds)])
    assert bool(empty_claim_list(claims, CTX)) == (not kinds)


# ---- unsupported_kind -----------------------------------------------------------
def test_unsupported_kind_triggers_and_passes() -> None:
    (finding,) = unsupported_kind(make(claim(kind="sorted", params={})), CTX)
    assert finding.evidence["kind"] == "sorted" and finding.severity is Severity.error
    assert unsupported_kind(make(*[claim(kind=k) for k in CLAIM_KINDS]), CTX) == []


@FAST
@given(st.lists(st.text(max_size=12), max_size=5))
def test_unsupported_kind_flags_exactly_the_unknown_kinds(kinds) -> None:
    claims = make(*[claim(id=f"c{i}", kind=k, params={}) for i, k in enumerate(kinds)])
    flagged = [f.evidence["kind"] for f in unsupported_kind(claims, CTX)]
    assert flagged == [k for k in kinds if k not in CLAIM_KINDS]


# ---- missing_params -------------------------------------------------------------
def test_missing_params_triggers_and_passes() -> None:
    (finding,) = missing_params(make(claim(kind="bounded", params={"function": "f", "arg_type": "int"})), CTX)
    assert finding.evidence["missing"] == ["min", "max"]
    assert missing_params(make(*[claim(kind=k) for k in CLAIM_KINDS]), CTX) == []


def test_missing_params_treats_blank_as_missing_and_ignores_unknown_kinds() -> None:
    blank = claim(params={"function": "  ", "arg_type": "int"})
    assert missing_params(make(blank), CTX)[0].evidence["missing"] == ["function"]
    assert missing_params(make(claim(kind="other", params={})), CTX) == []


@FAST
@given(
    st.sampled_from(CLAIM_KINDS),
    st.dictionaries(st.sampled_from(sorted(FULL)), st.text(max_size=3), max_size=5),
)
def test_missing_params_matches_the_required_keys(kind, params) -> None:
    findings = missing_params(make(claim(kind=kind, params=params)), CTX)
    expected = [k for k in REQUIRED_PARAMS[kind] if not params.get(k, "").strip()]
    assert (findings[0].evidence["missing"] if findings else []) == expected


def test_a_cleared_param_is_blank_and_reported_as_missing() -> None:
    # the web page sends null for a text box the reviewer emptied
    claims = CodeClaims.model_validate({"source": "def f(x): return x", "description": "d", "claims": [
        {"id": "c1", "statement": "s", "kind": "non_negative", "params": {"function": None, "arg_type": "int"}}]})
    assert claims.claims[0].params == {"function": "", "arg_type": "int"}
    (finding,) = missing_params(claims, CTX)
    assert finding.message == "Claim c1 (non_negative) is missing: function."


@given(keys=st.lists(st.sampled_from(["function", "arg_type", "min", "max", "inverse"]), unique=True, min_size=1))
def test_property_null_params_become_blank_and_others_are_kept(keys: list[str]) -> None:
    params = {key: (None if n % 2 == 0 else f"v{n}") for n, key in enumerate(keys)}
    claims = CodeClaims.model_validate({"source": "s", "description": "d", "claims": [
        {"id": "c1", "statement": "s", "kind": "idempotent", "params": params}]})
    assert claims.claims[0].params == {k: ("" if v is None else v) for k, v in params.items()}
