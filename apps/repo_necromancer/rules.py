"""RepoNecromancer structural rules. Pure functions: no I/O, no model calls, no clock.
They check the shape of the extracted claims, not the behavior of the code.
"""
from __future__ import annotations

from apps.repo_necromancer.schema import CLAIM_KINDS, REQUIRED_PARAMS, CodeClaims
from core.models import Finding, RuleContext, Severity


def _finding(rule_id: str, message: str, evidence: dict) -> Finding:
    return Finding(rule_id=rule_id, severity=Severity.error, message=message, evidence=evidence)


def empty_claim_list(claims: CodeClaims, ctx: RuleContext) -> list[Finding]:
    """Error if no claim was extracted."""
    if claims.claims:
        return []
    return [_finding("empty_claim_list", "No claims were extracted, so nothing can be tested.", {"claims": 0})]


def unsupported_kind(claims: CodeClaims, ctx: RuleContext) -> list[Finding]:
    """Error for each claim whose kind is not one of CLAIM_KINDS."""
    return [
        _finding(
            "unsupported_kind",
            f"Claim {c.id} has an unsupported kind: {c.kind!r}.",
            {"claim_id": c.id, "kind": c.kind, "supported": list(CLAIM_KINDS)},
        )
        for c in claims.claims
        if c.kind not in CLAIM_KINDS
    ]


def missing_params(claims: CodeClaims, ctx: RuleContext) -> list[Finding]:
    """Error for each supported claim that lacks a param or has a blank one."""
    findings = []
    for c in claims.claims:
        needed = REQUIRED_PARAMS.get(c.kind, ())
        missing = [k for k in needed if not c.params.get(k, "").strip()]
        if missing:
            findings.append(
                _finding(
                    "missing_params",
                    f"Claim {c.id} ({c.kind}) is missing: {', '.join(missing)}.",
                    {"claim_id": c.id, "kind": c.kind, "missing": missing},
                )
            )
    return findings


RULES = [empty_claim_list, unsupported_kind, missing_params]
