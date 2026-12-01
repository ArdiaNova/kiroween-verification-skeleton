"""Sandbox tests. Tests that need Docker and the sandbox image are skipped without them."""
from __future__ import annotations

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import apps.repo_necromancer.sandbox as sandbox
from apps.repo_necromancer.sandbox import (
    IMAGE, MARK, docker_available, docker_command, freeform_allowed, is_bundled, parse_output, run_tests,
)
from apps.repo_necromancer.schema import CodeClaims
from apps.repo_necromancer.testgen import generate_module
from core.errors import StageError

needs_docker = pytest.mark.skipif(not docker_available(), reason="Docker or the sandbox image is not available")
FREE = {"ALLOW_FREEFORM_CODE": "true"}


# ---- policy (no Docker needed) ------------------------------------------------------
@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), (" YES ", True),
                                             ("false", False), ("", False), ("0", False), ("maybe", False)])
def test_freeform_flag_parsing(value, expected) -> None:
    assert freeform_allowed({"ALLOW_FREEFORM_CODE": value}) is expected


def test_freeform_is_off_by_default() -> None:
    assert freeform_allowed({}) is False


def test_free_form_code_is_refused_when_the_flag_is_false(monkeypatch) -> None:
    monkeypatch.setattr(sandbox, "docker_available", lambda: True)
    with pytest.raises(StageError, match="Free-form code is switched off"):
        run_tests("def f(x): return x", "", {})


def test_nothing_runs_when_docker_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(sandbox, "docker_available", lambda: False)
    monkeypatch.setattr(sandbox.subprocess, "Popen", lambda *a, **k: pytest.fail("a process was started"))
    with pytest.raises(StageError, match="Docker is not available") as info:
        run_tests("def f(x): return x", "", FREE)
    assert info.value.stage == "verify"


def test_oversized_source_is_refused() -> None:
    with pytest.raises(StageError, match="too large"):
        run_tests("x" * (sandbox.MAX_SOURCE_BYTES + 1), "", FREE)


def test_bundled_sources_are_matched_exactly(tmp_path) -> None:
    (tmp_path / "a.py").write_text("def f(x):\n    return x\n", encoding="utf-8")
    assert is_bundled("def f(x):\n    return x", tmp_path)
    assert not is_bundled("def f(x):\n    return x + 1", tmp_path)
    assert not is_bundled("anything", tmp_path / "missing")


def test_docker_command_has_the_isolation_options(tmp_path) -> None:
    cmd = docker_command(tmp_path, "n1")
    joined = " ".join(cmd)
    assert cmd[:2] == ["docker", "run"] and IMAGE in cmd
    assert "--network none" in joined
    assert "--memory 256m" in joined and "--memory-swap 256m" in joined
    assert "--cpus 1" in joined and "--pids-limit" in cmd
    assert "--read-only" in cmd and "--cap-drop ALL" in joined
    assert "no-new-privileges" in joined and "--user 65534:65534" in joined
    assert f"{tmp_path}:/work:ro" in cmd
    assert cmd[cmd.index("timeout") + 1:cmd.index("timeout") + 4] == ["-s", "KILL", "20"]


# ---- output parsing -------------------------------------------------------------------
ENTRY = {"test": "test_claim_1", "status": "failed", "examples": 200, "counterexample": "x=-1", "error": "AssertionError"}
BAD_ENTRY = json.dumps([{"bad": 1}])


def test_parse_output_reads_the_last_result_line() -> None:
    out = f"noise\n{MARK}[]\nmore noise\n{MARK}{json.dumps([ENTRY])}\n"
    (result,) = parse_output(out)
    assert result.status == "failed" and result.counterexample == "x=-1" and result.examples == 200


@pytest.mark.parametrize("out", ["", "no marker", f"{MARK}not json", f"{MARK}{BAD_ENTRY}"])
def test_parse_output_rejects_missing_or_broken_results(out) -> None:
    with pytest.raises(StageError):
        parse_output(out)


@settings(max_examples=60, deadline=None)
@given(st.text(max_size=200))
def test_parse_output_only_ever_raises_a_stage_error(text) -> None:
    try:
        parse_output(text)
    except StageError:
        pass


# ---- real Docker ------------------------------------------------------------------------
def module_for(kind: str, params: dict) -> str:
    claim = {"id": "c1", "statement": "s", "kind": kind, "params": params}
    claims = CodeClaims.model_validate({"source": "x", "description": "d", "claims": [claim]})
    return generate_module(claims)


NON_NEG = module_for("non_negative", {"function": "f", "arg_type": "int"})


@needs_docker
def test_docker_correct_code_passes() -> None:
    (result,) = run_tests("def f(x):\n    return abs(x)\n", NON_NEG, FREE)
    assert result.status == "passed" and result.examples == 200 and result.counterexample is None


@needs_docker
def test_docker_buggy_code_gives_the_smallest_counterexample() -> None:
    (result,) = run_tests("def f(x):\n    return x\n", NON_NEG, FREE)
    assert result.status == "failed" and result.counterexample == "x=-1"


@needs_docker
def test_docker_code_cannot_use_the_network() -> None:
    source = ("import socket\n"
              "def f(x):\n"
              "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
              "    return 1\n")
    (result,) = run_tests(source, NON_NEG, FREE)
    assert result.status != "passed" and "OSError" in (result.error or "")


@needs_docker
def test_docker_filesystem_is_read_only() -> None:
    source = "def f(x):\n    open('/work/hack.txt', 'w').write('x')\n    return 1\n"
    (result,) = run_tests(source, NON_NEG, FREE)
    assert result.status != "passed"


@needs_docker
def test_docker_infinite_loop_is_stopped_by_the_time_limit(monkeypatch) -> None:
    monkeypatch.setattr(sandbox, "TIMEOUT_SECONDS", 3)
    with pytest.raises(StageError, match="longer than 3 seconds"):
        run_tests("def f(x):\n    while True:\n        pass\n", NON_NEG, FREE)


# ---- runner counterexample parsing (no Docker needed) ---------------------------------------
def _noted(note: str) -> Exception:
    exc = AssertionError()
    exc.add_note(note)
    return exc


def test_runner_reads_both_wordings_and_drops_hypothesis_comments() -> None:
    from apps.repo_necromancer.sandbox_runner import _counterexample

    assert _counterexample(_noted("Falsifying example: test_claim_1(\n    x=-1,\n)")) == "x=-1"
    assert _counterexample(_noted("Failing test case: test_claim_1(\n    x=0,  # or any other generated value\n)")) == "x=0"
    assert _counterexample(AssertionError()) is None


def test_runner_picks_the_shortest_counterexample_of_a_failure_group() -> None:
    from apps.repo_necromancer.sandbox_runner import _counterexample

    group = ExceptionGroup("g", [_noted("Failing test case: t(\n    x=-1e300,\n)"), _noted("Failing test case: t(\n    x=-1.0,\n)")])
    assert _counterexample(group) == "x=-1.0"


def test_a_bundled_sample_replays_its_recorded_run_when_docker_is_missing(monkeypatch) -> None:
    from apps.repo_necromancer.samples.record_runs import sample_modules
    monkeypatch.setattr(sandbox, "docker_available", lambda: False)
    monkeypatch.setattr(sandbox.subprocess, "Popen", lambda *a, **k: pytest.fail("a process was started"))
    modules = sample_modules()
    assert len(modules) == 3
    for _, source, module in modules:
        results = run_tests(source, module, {})
        assert results and all(result.recorded for result in results)
        with pytest.raises(StageError, match="Docker is not available"):
            run_tests(source, module + "\n# edited", {})  # an edited test module has no recording


def test_every_bundled_sample_has_an_up_to_date_recording() -> None:
    import json
    from apps.repo_necromancer.samples.record_runs import sample_modules
    recorded = json.loads(sandbox.RECORDED_RUNS.read_text(encoding="utf-8"))
    keys = {sandbox.recording_key(source, module) for _, source, module in sample_modules()}
    assert keys == set(recorded), "run: python -m apps.repo_necromancer.samples.record_runs"
