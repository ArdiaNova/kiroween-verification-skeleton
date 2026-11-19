from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from core.errors import StageError
from core.models import Finding, Record, Severity
from core.storage.sqlalchemy_store import SqlAlchemyStore
from core.verify import HISTORY_LIMIT, verify
from tests.fakes import FakeClock
from tests.toy import ToyClaims, make_pack, total_positive

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
CLAIMS = {"store": "Cafe", "total": "12.50", "items": []}


def finding(rule_id: str) -> Finding:
    return Finding(rule_id=rule_id, severity=Severity.info, message=rule_id, evidence={})


def run(pack, claims=CLAIMS, *, owner="alice", store=None, clock=None):
    store = store or SqlAlchemyStore("sqlite://")
    return verify(pack, claims, owner=owner, storage=store, clock=clock or FakeClock(NOW))


def record(id: str, owner: str, pack: str = "toy") -> Record:
    return Record(
        id=id, pack=pack, owner=owner, claims={}, findings=[], model="m",
        prompt_version="v1", approved_at=NOW,
    )


def test_no_rules_gives_no_findings() -> None:
    assert run(make_pack(rules=[])) == []


def test_every_rule_runs_then_post_verify_and_findings_are_concatenated() -> None:
    order: list[str] = []

    def one(claims, ctx):
        order.append("one")
        return [finding("one")]

    def two(claims, ctx):
        order.append("two")
        return [finding("two-a"), finding("two-b")]

    def after(claims, ctx):
        order.append("post")
        return [finding("post")]

    result = run(make_pack(rules=[one, two], post_verify=after))
    assert order == ["one", "two", "post"]
    assert [f.rule_id for f in result] == ["one", "two-a", "two-b", "post"]


def test_rules_get_typed_claims_and_a_context_with_now_from_the_clock() -> None:
    seen = []

    def spy(claims, ctx):
        seen.append((claims, ctx))
        return []

    clock = FakeClock(NOW)
    run(make_pack(rules=[spy]), clock=clock)
    claims, ctx = seen[0]
    assert isinstance(claims, ToyClaims) and claims.total == Decimal("12.50")
    assert ctx.now == NOW


def test_history_holds_only_records_of_the_same_owner_and_pack() -> None:
    store = SqlAlchemyStore("sqlite://")
    for rec in (record("a1", "alice"), record("b1", "bob"), record("a2", "alice", pack="other")):
        store.save(rec)
    seen = []

    def spy(claims, ctx):
        seen.append([r.id for r in ctx.history])
        return []

    run(make_pack(rules=[spy]), owner="alice", store=store)
    run(make_pack(rules=[spy]), owner="carol", store=store)
    assert seen == [["a1"], []]


def test_history_is_limited() -> None:
    assert HISTORY_LIMIT == 200


def test_a_rule_that_raises_becomes_a_verify_stage_error_with_its_cause() -> None:
    def broken(claims, ctx):
        raise ZeroDivisionError("boom")

    with pytest.raises(StageError) as err:
        run(make_pack(rules=[total_positive, broken]))
    assert err.value.stage == "verify"
    assert "Rule broken failed: ZeroDivisionError: boom" in err.value.message
    assert isinstance(err.value.__cause__, ZeroDivisionError)


def test_post_verify_that_raises_is_not_swallowed() -> None:
    def hook(claims, ctx):
        raise RuntimeError("sandbox down")

    with pytest.raises(StageError, match="Rule hook failed: RuntimeError: sandbox down") as err:
        run(make_pack(rules=[], post_verify=hook))
    assert err.value.stage == "verify"


@pytest.mark.parametrize("bad", [None, "finding", [None], (finding("x"),), [finding("x"), 1]])
def test_a_rule_must_return_a_list_of_findings(bad) -> None:
    def wrong(claims, ctx):
        return bad

    with pytest.raises(StageError, match="Rule wrong must return a list of Finding objects") as err:
        run(make_pack(rules=[wrong]))
    assert err.value.stage == "verify"


def test_claims_that_do_not_match_the_schema_are_a_verify_error() -> None:
    with pytest.raises(StageError, match="do not match the schema: total: Field required") as err:
        run(make_pack(), claims={"store": "Cafe"})
    assert err.value.stage == "verify"


def test_clock_advance_is_seen_by_the_next_run() -> None:
    times = []

    def spy(claims, ctx):
        times.append(ctx.now)
        return []

    clock = FakeClock(NOW)
    pack = make_pack(rules=[spy])
    run(pack, clock=clock)
    clock.advance(timedelta(hours=1))
    run(pack, clock=clock)
    assert times == [NOW, NOW + timedelta(hours=1)]
