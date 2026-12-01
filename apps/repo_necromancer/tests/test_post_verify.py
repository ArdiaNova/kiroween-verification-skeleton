"""post_verify tests with a mocked sandbox, and the bundled samples through the pipeline."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

import core.pack as pack_module
from apps.repo_necromancer.pack import PACK
from apps.repo_necromancer.postverify import make_post_verify
from apps.repo_necromancer.sandbox import TestResult, is_bundled
from apps.repo_necromancer.samples import generate
from apps.repo_necromancer.schema import CodeClaims
from core.errors import StageError
from core.limits import Limits
from core.models import RuleContext, Severity
from core.pipeline import PipelineContext, start
from core.storage.sqlalchemy_store import SqlAlchemyStore
from tests.fakes import FakeClock, FakeLLMClient

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
CTX = RuleContext(now=NOW, history=[])
SAMPLES = Path(generate.__file__).parent


def claim(id="c1", kind="non_negative", params=None) -> dict:
    params = {"function": "f", "arg_type": "int"} if params is None else params
    return {"id": id, "statement": f"Statement {id}.", "kind": kind, "params": params}


def make(*claims: dict) -> CodeClaims:
    return CodeClaims.model_validate({"source": "def f(x): return x", "description": "d", "claims": list(claims)})


def result(status="passed", examples=200, counterexample=None, error=None, test="test_claim_1") -> TestResult:
    return TestResult(test, status, examples, counterexample, error)


class FakeSandbox:
    def __init__(self, *results: TestResult) -> None:
        self.results, self.calls = list(results), []

    def __call__(self, source, module, environ):
        self.calls.append((source, module, dict(environ)))
        return self.results


def hook(sandbox: FakeSandbox):
    return make_post_verify(sandbox, lambda: {"ALLOW_FREEFORM_CODE": "false"})


# ---- findings -----------------------------------------------------------------------
def test_failed_test_becomes_an_error_finding_with_the_counterexample() -> None:
    (finding,) = hook(FakeSandbox(result("failed", counterexample="x=-1", error="AssertionError")))(make(claim()), CTX)
    assert finding.severity is Severity.error and finding.rule_id == "claim_test"
    assert finding.evidence["counterexample"] == "x=-1" and finding.evidence["claim_id"] == "c1"
    assert "x=-1" in finding.message


def test_passed_test_says_no_counterexample_found_and_never_proved() -> None:
    (finding,) = hook(FakeSandbox(result("passed", examples=200)))(make(claim()), CTX)
    assert finding.severity is Severity.info
    assert "no counterexample found in 200 examples" in finding.message
    assert "proved" not in finding.message.lower() and "proven" not in finding.message.lower()


def test_error_status_is_an_error_finding_without_a_counterexample() -> None:
    (finding,) = hook(FakeSandbox(result("error", error="ImportError: nope")))(make(claim()), CTX)
    assert finding.severity is Severity.error and "could not be tested" in finding.message
    assert finding.evidence["counterexample"] is None


def test_results_are_matched_to_claims_in_order() -> None:
    sandbox = FakeSandbox(result("passed"), result("failed", counterexample="x=1", test="test_claim_2"))
    findings = hook(sandbox)(make(claim("a"), claim("b")), CTX)
    assert [f.evidence["claim_id"] for f in findings] == ["a", "b"]
    assert [f.severity for f in findings] == [Severity.info, Severity.error]


# ---- what is sent to the sandbox ------------------------------------------------------------
def test_only_testable_claims_are_sent_and_the_others_are_left_to_the_rules() -> None:
    sandbox = FakeSandbox(result("passed"))
    bad = claim("bad", kind="sorted", params={})
    findings = hook(sandbox)(make(bad, claim("good")), CTX)
    assert [f.evidence["claim_id"] for f in findings] == ["good"]
    source, module, environ = sandbox.calls[0]
    assert source == "def f(x): return x" and "test_claim_1" in module and "test_claim_2" not in module
    assert environ == {"ALLOW_FREEFORM_CODE": "false"}


def test_no_testable_claims_means_no_sandbox_call() -> None:
    sandbox = FakeSandbox()
    assert hook(sandbox)(make(), CTX) == []
    assert hook(sandbox)(make(claim(kind="sorted", params={})), CTX) == []
    assert sandbox.calls == []


def test_sandbox_errors_are_not_swallowed() -> None:
    def refuse(source, module, environ):
        raise StageError("verify", "Docker is not available")

    with pytest.raises(StageError, match="Docker"):
        make_post_verify(refuse, dict)(make(claim()), CTX)


def test_a_wrong_number_of_results_is_an_error() -> None:
    with pytest.raises(StageError, match="different number"):
        hook(FakeSandbox())(make(claim()), CTX)


# ---- bundled samples -----------------------------------------------------------------------
NAMES = sorted(generate.SAMPLES)


def test_generated_sample_files_are_up_to_date() -> None:
    assert generate.main(["--check"]) == 0


@pytest.mark.parametrize("name", NAMES)
def test_every_sample_has_the_three_files_and_its_source_is_bundled(name) -> None:
    for suffix in (".py", ".txt", ".json"):
        assert (SAMPLES / f"{name}{suffix}").is_file()
    claims = PACK.schema.model_validate_json((SAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    assert is_bundled(claims.source)
    assert all(rule(claims, CTX) == [] for rule in PACK.rules)


@pytest.mark.parametrize("name", NAMES)
def test_samples_run_through_the_pipeline_with_a_fake_client_and_a_mocked_sandbox(name) -> None:
    text = (SAMPLES / f"{name}.json").read_text(encoding="utf-8")
    sandbox = FakeSandbox(result("failed", counterexample="x=0", error="AssertionError"))
    pack = replace(PACK, post_verify=hook(sandbox))
    pack_module.register(pack)
    try:
        ctx = PipelineContext.build(
            SqlAlchemyStore("sqlite://"), FakeLLMClient([text]), limits=Limits(100, 1000), clock=FakeClock(NOW)
        )
        review = start(ctx, "repo_necromancer", text=(SAMPLES / f"{name}.txt").read_text(encoding="utf-8"), visitor_id="v")
    finally:
        pack_module.register(PACK)
    assert [f.severity for f in review.findings] == [Severity.error]
    assert "x=0" in review.findings[0].message
    assert sandbox.calls[0][0].strip() == (SAMPLES / f"{name}.py").read_text(encoding="utf-8").strip()


def test_a_recorded_result_says_so_in_the_message_and_the_evidence() -> None:
    from apps.repo_necromancer.postverify import RECORDED_NOTE, _finding
    claims = CodeClaims.model_validate_json((Path(generate.__file__).parent / "planted_rounding.json").read_text())
    result = TestResult("test_claim_1", "failed", 200, "x=-1.0", "AssertionError: ", recorded=True)
    finding = _finding(claims.claims[0], result)
    assert finding.message.endswith(RECORDED_NOTE) and finding.evidence["recorded_run"] is True
