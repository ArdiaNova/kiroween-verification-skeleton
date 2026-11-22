"""Test generation tests: modules compile, params are validated, injected code stays text."""
from __future__ import annotations

import ast
import keyword
import sys
import types

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from apps.repo_necromancer.schema import CLAIM_KINDS, CodeClaims
from apps.repo_necromancer.testgen import generate_module
from core.errors import StageError

FAST = settings(max_examples=60, deadline=None)
GOOD = {
    "non_negative": {"function": "f", "arg_type": "int"},
    "idempotent": {"function": "f", "arg_type": "str"},
    "bounded": {"function": "f", "arg_type": "float", "min": "0", "max": "1.5"},
    "round_trip": {"function": "f", "inverse": "g", "arg_type": "decimal"},
}
ALLOWED_IMPORTS = {"decimal", "hypothesis", "target"}


def make(kind="non_negative", params=None, statement="s") -> CodeClaims:
    params = GOOD[kind] if params is None else params
    claim = {"id": "c1", "statement": statement, "kind": kind, "params": params}
    return CodeClaims.model_validate({"source": "x", "description": "d", "claims": [claim]})


def imports(module: str) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(module)):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add(node.module)
    return found


@pytest.mark.parametrize("kind", CLAIM_KINDS)
def test_every_kind_produces_a_module_that_compiles(kind) -> None:
    module = generate_module(make(kind))
    compile(module, "<generated>", "exec")
    assert imports(module) == ALLOWED_IMPORTS


def run_tests(module: str, target: types.ModuleType) -> None:
    sys.modules["target"] = target
    try:
        namespace: dict = {}
        exec(compile(module, "<generated>", "exec"), namespace)
        for name, value in namespace.items():
            if name.startswith("test_"):
                value()
    finally:
        del sys.modules["target"]


def fake(**functions) -> types.ModuleType:
    module = types.ModuleType("target")
    module.__dict__.update(functions)
    return module


def test_generated_tests_pass_on_correct_code_and_fail_on_buggy_code() -> None:
    run_tests(generate_module(make("non_negative")), fake(f=abs))
    with pytest.raises(AssertionError):
        run_tests(generate_module(make("non_negative")), fake(f=lambda x: x))
    run_tests(generate_module(make("idempotent")), fake(f=str.strip))
    with pytest.raises(AssertionError):
        run_tests(generate_module(make("idempotent")), fake(f=lambda s: s + "a"))
    run_tests(generate_module(make("bounded")), fake(f=lambda x: 1 if x > 0 else 0))
    with pytest.raises(AssertionError):
        run_tests(generate_module(make("bounded")), fake(f=lambda x: 2))
    run_tests(generate_module(make("round_trip")), fake(f=lambda x: x, g=lambda x: x))
    with pytest.raises(AssertionError):
        run_tests(generate_module(make("round_trip")), fake(f=lambda x: 0, g=lambda x: x))


@pytest.mark.parametrize(
    "kind, change",
    [
        ("non_negative", {"function": "f); import os #"}),
        ("non_negative", {"function": "class"}),
        ("non_negative", {"function": "a.b"}),
        ("non_negative", {"function": "f g"}),
        ("non_negative", {"arg_type": "bytes"}),
        ("non_negative", {"arg_type": "int); import os"}),
        ("bounded", {"min": "__import__('os')"}),
        ("bounded", {"max": "NaN"}),
        ("bounded", {"max": "Infinity"}),
        ("bounded", {"min": "5", "max": "1"}),
        ("round_trip", {"inverse": "g()"}),
    ],
)
def test_bad_params_are_rejected_before_use(kind, change) -> None:
    with pytest.raises(StageError) as info:
        generate_module(make(kind, {**GOOD[kind], **change}))
    assert info.value.stage == "verify"


def test_missing_param_and_unsupported_kind_are_rejected() -> None:
    with pytest.raises(StageError, match="missing params"):
        generate_module(make("bounded", {"function": "f", "arg_type": "int"}))
    with pytest.raises(StageError, match="unsupported kind"):
        generate_module(make("sorted", {}))


def test_injected_code_in_statement_stays_a_string() -> None:
    evil = "'''\nimport os\nos.system('x')\n__import__('os')\n'''; import sys"
    module = generate_module(make(statement=evil))
    assert imports(module) == ALLOWED_IMPORTS
    names = {n.id for n in ast.walk(ast.parse(module)) if isinstance(n, ast.Name)}
    assert "os" not in names and "__import__" not in names


@FAST
@given(st.text(max_size=80))
def test_any_statement_keeps_the_module_valid_and_imports_fixed(statement) -> None:
    module = generate_module(make(statement=statement))
    assert imports(module) == ALLOWED_IMPORTS
    strings = [n.value for n in ast.walk(ast.parse(module)) if isinstance(n, ast.Constant)]
    assert statement in strings


@FAST
@given(st.text(max_size=20))
def test_any_function_name_is_either_rejected_or_a_plain_name(name) -> None:
    try:
        module = generate_module(make(params={"function": name, "arg_type": "int"}))
    except StageError:
        clean = name.strip()
        assert not (clean.isidentifier() and clean.isascii()) or keyword.iskeyword(clean)
        return
    assert imports(module) == ALLOWED_IMPORTS
    compile(module, "<generated>", "exec")
