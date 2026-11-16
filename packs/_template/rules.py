"""Template rules. Rules are pure functions: no network, no model calls, no I/O.

Take the current time from ctx.now and earlier Records from ctx.history.
"""

from core.models import Finding, RuleContext, Severity
from packs._template.schema import TemplateClaims


def amount_not_negative(claims: TemplateClaims, ctx: RuleContext) -> list[Finding]:
    if claims.amount >= 0:
        return []
    return [
        Finding(
            rule_id="amount_not_negative",
            severity=Severity.error,
            message="Amount is negative.",
            evidence={"amount": claims.amount},
        )
    ]


RULES = [amount_not_negative]
