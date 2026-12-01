"""post_verify for RepoNecromancer: run the generated tests in the sandbox, report Findings.

Claims that the structural rules already reject are skipped here. A claim that fails
gets an error Finding with the smallest counterexample. A claim that passes gets an
info Finding: passing is not proof, so the text says only that nothing was found.
Sandbox problems are not hidden: they raise StageError("verify").
"""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping

from apps.repo_necromancer import sandbox
from apps.repo_necromancer.sandbox import TestResult
from apps.repo_necromancer.schema import CodeClaim, CodeClaims
from apps.repo_necromancer.testgen import generate_module
from core.errors import StageError
from core.models import Finding, RuleContext, Severity

RunTests = Callable[[str, str, Mapping[str, str]], list[TestResult]]


def testable_claims(claims: CodeClaims) -> list[CodeClaim]:
    """Claims that testgen accepts, in order. The others are left to the structural rules."""
    good = []
    for claim in claims.claims:
        try:
            generate_module(claims.model_copy(update={"claims": [claim]}))
        except StageError:
            continue
        good.append(claim)
    return good


RECORDED_NOTE = " (Recorded run: this server has no Docker sandbox.)"


def _finding(claim: CodeClaim, result: TestResult) -> Finding:
    evidence = {"claim_id": claim.id, "statement": claim.statement, "kind": claim.kind}
    note = RECORDED_NOTE if result.recorded else ""
    if result.recorded:
        evidence["recorded_run"] = True
    if result.status == "passed":
        message = f"Claim {claim.id}: no counterexample found in {result.examples} examples.{note}"
        return Finding(rule_id="claim_test", severity=Severity.info, message=message, evidence=evidence)
    evidence |= {"counterexample": result.counterexample, "error": result.error}
    if result.status == "failed":
        message = f"Claim {claim.id} broke: {claim.statement} Smallest counterexample: {result.counterexample}.{note}"
    else:
        message = f"Claim {claim.id} could not be tested: {result.error}.{note}"
    return Finding(rule_id="claim_test", severity=Severity.error, message=message, evidence=evidence)


def make_post_verify(
    run: RunTests | None = None, environ: Callable[[], Mapping[str, str]] = lambda: os.environ
) -> Callable[[CodeClaims, RuleContext], list[Finding]]:
    """Build the hook. `run` and `environ` can be replaced in tests."""
    def post_verify(claims: CodeClaims, ctx: RuleContext) -> list[Finding]:
        testable = testable_claims(claims)
        if not testable:
            return []
        module = generate_module(claims.model_copy(update={"claims": testable}))
        results = (run or sandbox.run_tests)(claims.source, module, environ())
        if len(results) != len(testable):
            raise StageError("verify", "The sandbox returned a different number of results than claims.")
        return [_finding(c, r) for c, r in zip(testable, results)]
    return post_verify
