"""The dashboard routes stay thin, and the erp package stays pure.

These tests read the source. A route that grew logic or touched storage, or an erp module that
did I/O, read the clock or used float, would fail them.
"""

import ast
from pathlib import Path

import adapters.web.erp as erp_routes
import apps.receipt_checker.erp as erp_package

ROUTE_METHODS = {"get", "post", "api_route"}
MAX_STATEMENTS_IN_A_ROUTE = 12
ALLOWED_CALLS = {
    "ensure_visitor_cookie", "client_ip",
    # erp package functions
    "audit_view", "records_view", "products_view", "movement_view", "product_rows", "normalize_name",
    "ledger_view", "ledger_lines",
    # adapter helpers
    "load_rows", "owned_record", "seed_demo", "pack_for", "private_json", "page_response", "visitor",
    "check_product", "export_body", "clock", "WebError", "Response", "JSONResponse",
}
FORBIDDEN_ROUTE_WORDS = (".store", ".save(", ".delete(", ".update(", "model_validate")
FORBIDDEN_IMPORTS = {
    "os", "sqlite3", "sqlalchemy", "requests", "urllib", "socket", "time", "httpx",
}
FORBIDDEN_IMPORT_PREFIXES = ("core.storage", "core.llm", "sqlalchemy", "urllib")
FORBIDDEN_CALLS = {"open", "now", "utcnow", "today", "float"}
ERP_DIR = Path(erp_package.__file__).parent


def route_functions() -> list[ast.FunctionDef]:
    tree = ast.parse(Path(erp_routes.__file__).read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in ROUTE_METHODS
                ):
                    found.append(node)
    return found


def called_names(function: ast.FunctionDef) -> set[str]:
    names = set()
    for statement in function.body:  # the body only, not the decorator
        for node in ast.walk(statement):
            if isinstance(node, ast.Call):
                callee = node.func
                names.add(callee.id if isinstance(callee, ast.Name) else callee.attr if isinstance(callee, ast.Attribute) else "?")
    return names


def statement_count(function: ast.FunctionDef) -> int:
    return sum(isinstance(node, ast.stmt) for node in ast.walk(function)) - 1


def erp_trees() -> dict[str, ast.Module]:
    return {path.name: ast.parse(path.read_text(encoding="utf-8")) for path in sorted(ERP_DIR.glob("*.py"))}


def imported_modules(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
    return names


def test_the_expected_routes_are_found() -> None:
    names = {function.name for function in route_functions()}
    expected = {
        "erp_page", "erp_script", "erp_style", "records_route", "products_route",
        "ledger_route", "movement_route", "audit_route", "export_route", "demo_route",
    }
    assert expected <= names


def test_a_route_stays_short() -> None:
    for function in route_functions():
        assert statement_count(function) <= MAX_STATEMENTS_IN_A_ROUTE, function.name


def test_a_route_only_calls_the_allowed_helpers() -> None:
    for function in route_functions():
        unexpected = called_names(function) - ALLOWED_CALLS
        assert not unexpected, f"{function.name} calls {sorted(unexpected)}"


def test_a_route_never_touches_the_store_or_validates_models() -> None:
    for function in route_functions():
        source = ast.unparse(function)
        for word in FORBIDDEN_ROUTE_WORDS:
            assert word not in source, (function.name, word)


def test_the_erp_package_has_no_io_or_core_storage_imports() -> None:
    for name, tree in erp_trees().items():
        for module in imported_modules(tree):
            root = module.split(".")[0]
            assert root not in FORBIDDEN_IMPORTS, (name, module)
            assert not module.startswith(FORBIDDEN_IMPORT_PREFIXES), (name, module)


def test_the_erp_package_makes_no_io_clock_or_float_calls() -> None:
    for name, tree in erp_trees().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                callee = node.func
                called = callee.id if isinstance(callee, ast.Name) else callee.attr if isinstance(callee, ast.Attribute) else ""
                assert called not in FORBIDDEN_CALLS, (name, called, node.lineno)


def test_the_erp_package_has_no_float_annotation() -> None:
    for name, tree in erp_trees().items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "float":
                raise AssertionError(f"{name}:{node.lineno} uses float")
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                raise AssertionError(f"{name}:{node.lineno} has a float literal")


def test_path_is_used_only_in_demo_and_only_at_import_time() -> None:
    for name, tree in erp_trees().items():
        uses_path = "pathlib" in imported_modules(tree)
        if name != "demo.py":
            assert not uses_path, name
            continue
        assert uses_path
        for function in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
            names = {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
            assert "Path" not in names, function.name
            attrs = {n.attr for n in ast.walk(function) if isinstance(n, ast.Attribute)}
            assert not attrs & {"read_text", "read_bytes", "open"}, function.name
