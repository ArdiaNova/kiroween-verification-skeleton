"""The routes only call core.pipeline functions and format the result.

These tests read the source of the adapter. A route that grew pipeline logic (extracting,
verifying, editing claims, touching storage or the limiter) would fail them.
"""

import ast
from pathlib import Path

import adapters.web.app as app_module
import adapters.web.inputs as inputs_module
import adapters.web.replay as replay_module
import core.pipeline

ROUTE_METHODS = {"get", "post"}
EXPECTED_ROUTES = {"health", "edit_route", "approve_route", "reject_route", "samples_route", "sample_route", "start_route"}
# Everything a route body may call: the four pipeline functions, the sample replay, and adapter helpers
# that only read the request or shape the answer.
ALLOWED_CALLS = {
    "start", "edit", "approve", "reject", "replay_sample",
    "review_view", "record_view", "visitor", "pack_named", "hint_for", "decode_image", "_expire_old_reviews", "page_response",
    "WebError", "list",
    "get", "values",  # dict.get and dict.values on the loaded packs and samples
}
FORBIDDEN_CORE_MODULES = {"core.extract", "core.edits", "core.session", "core.limits.RateLimiter"}
MAX_STATEMENTS_IN_A_ROUTE = 12


def parse(module) -> ast.Module:
    return ast.parse(Path(module.__file__).read_text(encoding="utf-8"))


def route_functions(tree: ast.Module) -> list[ast.FunctionDef]:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                call = decorator if isinstance(decorator, ast.Call) else None
                if call and isinstance(call.func, ast.Attribute) and call.func.attr in ROUTE_METHODS:
                    found.append(node)
    return found


def called_names(function: ast.FunctionDef) -> set[str]:
    names = set()
    for statement in function.body:  # the body only, not the @app.post(...) decorator
        for node in ast.walk(statement):
            if isinstance(node, ast.Call):
                callee = node.func
                names.add(callee.id if isinstance(callee, ast.Name) else callee.attr if isinstance(callee, ast.Attribute) else "?")
    return names


def statement_count(function: ast.FunctionDef) -> int:
    return sum(isinstance(node, ast.stmt) for node in ast.walk(function)) - 1  # not the def itself


def test_every_expected_route_is_found_in_the_source() -> None:
    names = {function.name for function in route_functions(parse(app_module))}
    assert EXPECTED_ROUTES <= names


def test_a_route_only_calls_pipeline_functions_and_adapter_helpers() -> None:
    for function in route_functions(parse(app_module)):
        unexpected = called_names(function) - ALLOWED_CALLS
        assert not unexpected, f"{function.name} calls {sorted(unexpected)}"


def test_the_pipeline_names_the_routes_call_are_the_real_core_pipeline_functions() -> None:
    for name in ("start", "edit", "approve", "reject"):
        assert getattr(app_module, name) is getattr(core.pipeline, name)
    assert replay_module.start is core.pipeline.start and replay_module.approve is core.pipeline.approve


def test_a_route_stays_short() -> None:
    for function in route_functions(parse(app_module)):
        assert statement_count(function) <= MAX_STATEMENTS_IN_A_ROUTE, function.name


def test_the_adapter_does_not_import_the_stages_it_must_not_run_itself() -> None:
    for module in (app_module, inputs_module, replay_module):
        imported = {
            node.module for node in ast.walk(parse(module)) if isinstance(node, ast.ImportFrom) and node.module
        } | {alias.name for node in ast.walk(parse(module)) if isinstance(node, ast.Import) for alias in node.names}
        assert not (imported & FORBIDDEN_CORE_MODULES), (module.__name__, imported & FORBIDDEN_CORE_MODULES)
    # core.verify is imported by the replay module for one constant only, the history size
    verify_imports = [
        [alias.name for alias in node.names]
        for node in ast.walk(parse(replay_module)) if isinstance(node, ast.ImportFrom) and node.module == "core.verify"
    ]
    assert verify_imports == [["HISTORY_LIMIT"]]
    assert not any(isinstance(node, ast.ImportFrom) and node.module == "core.verify" for node in ast.walk(parse(app_module)))


def test_the_routes_never_touch_the_limiter_or_the_store_directly() -> None:
    for function in route_functions(parse(app_module)):
        source = ast.unparse(function)
        for word in (".limiter", ".store", "check_and_record", ".save(", "model_validate"):
            assert word not in source, (function.name, word)
