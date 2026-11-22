"""Runs inside the sandbox container. Standard library only.

Imports test_generated, calls each test_* function, and prints one result line:
@@RESULT@@<json list>. Each entry: test, status (passed, failed, error),
examples, counterexample, error.
"""
import importlib
import json
import re

MARK = "@@RESULT@@"
MAX_TEXT = 500


def _counterexample(exc: BaseException) -> str | None:
    """The counterexample in the exception notes. For a group of failures, the shortest one."""
    if isinstance(exc, BaseExceptionGroup):
        found = [c for c in map(_counterexample, exc.exceptions) if c is not None]
        return min(found, key=len) if found else None
    notes = "\n".join(getattr(exc, "__notes__", []))
    match = re.search(r"(?:Falsifying example|Failing test case): \w+\((.*?)\)\s*$", notes, re.S)
    if not match:
        return None
    lines = [re.sub(r"\s*#.*$", "", ln) for ln in match.group(1).splitlines()]
    return " ".join(" ".join(lines).split()).rstrip(",")[:MAX_TEXT]


def _run(name: str, fn) -> dict:
    settings = getattr(fn, "_hypothesis_internal_use_settings", None)
    entry = {"test": name, "status": "passed", "examples": getattr(settings, "max_examples", None),
             "counterexample": None, "error": None}
    try:
        fn()
    except BaseException as exc:  # a crash in the checked code is a finding too
        entry["counterexample"] = _counterexample(exc)
        entry["status"] = "failed" if entry["counterexample"] is not None else "error"
        entry["error"] = f"{type(exc).__name__}: {str(exc)[:MAX_TEXT]}"
    return entry


def main() -> None:
    module = importlib.import_module("test_generated")
    names = [n for n in dir(module) if n.startswith("test_")]
    names.sort(key=lambda n: int(n.rsplit("_", 1)[1]))
    print(MARK + json.dumps([_run(n, getattr(module, n)) for n in names]))


if __name__ == "__main__":
    main()
