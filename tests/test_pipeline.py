import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st

import core.edits
import core.pack as pack_module
import core.pipeline
import core.verify
from core.errors import StageError
from core.limits import Limits
from core.models import AuditEntry, Record, Review
from core.pack import register
from core.pipeline import NOT_FOUND, PipelineContext, approve, edit, reject, start
from core.storage.sqlalchemy_store import SqlAlchemyStore, records, request_log, reviews
from tests.fakes import FakeClock, FakeLLMClient
from tests.toy import make_pack, response, total_positive

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=timezone.utc)
TTL = timedelta(minutes=10)
ALICE, BOB = "alice", "bob"


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def make_ctx(responses=None, *, rules=(total_positive,), post_verify=None, client=None,
             limits=Limits(100, 1000)):
    clock = FakeClock(NOW)
    register(make_pack(rules, post_verify))
    store = SqlAlchemyStore("sqlite://")
    client = client or FakeLLMClient(responses if responses is not None else [response()], model="fake-1")
    return PipelineContext.build(store, client, limits=limits, ttl=TTL, clock=clock), client, clock


def count(ctx: PipelineContext, table: sa.Table) -> int:
    with ctx.store.engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


def begin(ctx, visitor_id=ALICE, **kw) -> Review:
    return start(ctx, "toy", text="receipt text", visitor_id=visitor_id, **kw)


# ---- start -----------------------------------------------------------------


def test_start_runs_rate_limit_then_extract_then_verify_then_store() -> None:
    events: list[tuple[str, int]] = []
    holder: dict = {}

    class SpyClient(FakeLLMClient):
        def complete(self, *args, **kwargs):
            events.append(("extract", count(holder["ctx"], request_log)))
            return super().complete(*args, **kwargs)

    def spy_rule(claims, ctx):
        events.append(("verify", count(holder["ctx"], reviews)))
        return []

    ctx, _, _ = make_ctx(rules=[spy_rule], client=SpyClient([response()]))
    holder["ctx"] = ctx
    review = begin(ctx)
    # the request was logged before extract, and no review existed yet during verify
    assert events == [("extract", 1), ("verify", 0)]
    assert count(ctx, reviews) == 1 and ctx.sessions.get(review.id) is not None


def test_start_stores_a_pending_review_owned_by_the_visitor() -> None:
    ctx, client, _ = make_ctx([response(total="-5.00")])
    review = begin(ctx)
    assert (review.owner, review.pack, review.status.value) == (ALICE, "toy", "pending")
    assert review.claims == {"store": "Cafe", "total": "-5.00", "items": []}
    assert [f.rule_id for f in review.findings] == ["total_positive"]
    assert review.extraction.model == "fake-1" and review.extraction.prompt_version == "toy-v3"
    assert ctx.sessions.get(review.id).findings[0].evidence == {"total": "-5.00"}
    assert client.calls[0].text == "receipt text"
    assert count(ctx, records) == 0  # nothing in Record storage


def test_start_passes_the_image_to_the_client() -> None:
    ctx, client, _ = make_ctx()
    start(ctx, "toy", image=b"\x89PNG", visitor_id=ALICE)
    assert client.calls[0].image == b"\x89PNG" and client.calls[0].text is None


def test_extract_failure_names_the_stage_and_stores_nothing() -> None:
    ctx, client, _ = make_ctx(["bad", "bad", "bad"])
    with pytest.raises(StageError) as err:
        begin(ctx)
    assert err.value.stage == "extract" and len(client.calls) == 3
    assert (count(ctx, reviews), count(ctx, records)) == (0, 0)


def test_verify_failure_names_the_stage_and_stores_nothing() -> None:
    def broken(claims, ctx):
        raise ValueError("bad rule")

    ctx, _, _ = make_ctx(rules=[broken])
    with pytest.raises(StageError) as err:
        begin(ctx)
    assert err.value.stage == "verify" and "Rule broken failed" in err.value.message
    assert (count(ctx, reviews), count(ctx, records)) == (0, 0)


def test_rate_limit_failure_names_the_stage_and_skips_extract() -> None:
    ctx, client, _ = make_ctx([response(), response()], limits=Limits(1, 100))
    begin(ctx)
    with pytest.raises(StageError) as err:
        begin(ctx)
    assert err.value.stage == "limit" and len(client.calls) == 1 and count(ctx, reviews) == 1


def test_audio_is_refused_when_no_transcriber_is_configured() -> None:
    ctx, client, _ = make_ctx()
    with pytest.raises(StageError, match="Audio input is turned off") as err:
        start(ctx, "toy", audio=b"RIFF", visitor_id=ALICE)
    assert err.value.stage == "start" and client.calls == []
    assert count(ctx, request_log) == 0 and count(ctx, reviews) == 0  # no slot used
def test_unknown_pack_and_blank_visitor_are_start_errors() -> None:
    ctx, client, _ = make_ctx()
    with pytest.raises(StageError, match="unknown pack: nope") as err:
        start(ctx, "nope", text="x", visitor_id=ALICE)
    assert err.value.stage == "start"
    with pytest.raises(StageError, match="visitor id is required") as err:
        start(ctx, "toy", text="x", visitor_id="")
    assert err.value.stage == "start" and client.calls == []


def test_start_uses_only_the_owners_history_in_rules() -> None:
    seen: list[list[str]] = []

    def spy(claims, rule_ctx):
        seen.append([r.id for r in rule_ctx.history])
        return []

    ctx, _, _ = make_ctx([response(), response()], rules=[spy])
    for rec_id, owner in (("a1", ALICE), ("b1", BOB)):
        ctx.store.save(Record(id=rec_id, pack="toy", owner=owner, claims={}, findings=[],
                              model="m", prompt_version="v", approved_at=NOW))
    begin(ctx, ALICE)
    begin(ctx, "carol")
    assert seen == [["a1"], []]


# ---- edit ------------------------------------------------------------------


def test_edit_reruns_the_rules_and_saves_the_review_with_an_audit_entry() -> None:
    calls: list[str] = []

    def counting(claims, ctx):
        calls.append(str(claims.total))
        return total_positive(claims, ctx)

    ctx, _, clock = make_ctx([response(total="-5.00")], rules=[counting])
    review = begin(ctx)
    assert [f.rule_id for f in review.findings] == ["total_positive"]
    clock.advance(timedelta(minutes=2))
    edited = edit(ctx, review.id, {"total": Decimal("5.00")}, visitor_id=ALICE)
    assert calls == ["-5.00", "5.00"]  # rules ran again on the edited claims
    assert edited.findings == [] and edited.claims["total"] == "5.00"
    assert edited.edits == [
        AuditEntry(at=NOW + timedelta(minutes=2), kind="edit", field_path="total",
                   old="-5.00", new="5.00")
    ]
    stored = ctx.sessions.get(review.id)
    assert stored.claims == edited.claims and stored.edits == edited.edits and stored.findings == []


def test_edit_can_change_nested_values() -> None:
    items = [{"name": "tea", "price": "3.00"}]
    ctx, _, _ = make_ctx([response(items=items)])
    review = begin(ctx)
    edited = edit(ctx, review.id, {"items.0.price": "4.25"}, visitor_id=ALICE)
    assert edited.claims["items"][0]["price"] == "4.25"
    assert (edited.edits[0].field_path, edited.edits[0].old, edited.edits[0].new) == (
        "items.0.price", "3.00", "4.25")


def test_edits_accumulate_in_order() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    edit(ctx, review.id, {"total": "1.00"}, visitor_id=ALICE)
    review = edit(ctx, review.id, {"store": "Shop", "total": "2.00"}, visitor_id=ALICE)
    assert [(e.field_path, e.old, e.new) for e in review.edits] == [
        ("total", "12.50", "1.00"), ("store", "Cafe", "Shop"), ("total", "1.00", "2.00")]


@pytest.mark.parametrize(
    "changes", [{"total": "abc"}, {"nope": 1}, {"items.3.name": "x"}, {"store": 5}, {"total": object()}]
)
def test_invalid_edits_raise_stage_error_edit_and_change_nothing(changes) -> None:
    runs: list[int] = []

    def counting(claims, ctx):
        runs.append(1)
        return []

    ctx, _, _ = make_ctx(rules=[counting])
    review = begin(ctx)
    before = ctx.sessions.get(review.id)
    with pytest.raises(StageError) as err:
        edit(ctx, review.id, changes, visitor_id=ALICE)
    assert err.value.stage == "edit"
    assert ctx.sessions.get(review.id) == before
    assert len(runs) == 1  # rules did not run for the rejected edit


def test_a_valid_edit_followed_by_an_invalid_one_in_the_same_call_changes_nothing() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    before = ctx.sessions.get(review.id)
    with pytest.raises(StageError):
        edit(ctx, review.id, {"total": "9.00", "nope": 1}, visitor_id=ALICE)
    assert ctx.sessions.get(review.id) == before


def test_verify_failure_during_edit_names_verify_and_changes_nothing() -> None:
    state = {"fail": False}

    def flaky(claims, ctx):
        if state["fail"]:
            raise RuntimeError("down")
        return []

    ctx, _, _ = make_ctx(rules=[flaky])
    review = begin(ctx)
    before = ctx.sessions.get(review.id)
    state["fail"] = True
    with pytest.raises(StageError) as err:
        edit(ctx, review.id, {"total": "9.00"}, visitor_id=ALICE)
    assert err.value.stage == "verify" and ctx.sessions.get(review.id) == before


# ---- reject and approve ----------------------------------------------------


def test_reject_deletes_the_review_and_saves_nothing() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    assert reject(ctx, review.id, visitor_id=ALICE) is None
    assert ctx.sessions.get(review.id) is None
    assert (count(ctx, reviews), count(ctx, records)) == (0, 0)
    with pytest.raises(StageError, match=NOT_FOUND):
        approve(ctx, review.id, visitor_id=ALICE)  # a rejected review cannot be approved


def test_nothing_is_saved_without_approve() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    edit(ctx, review.id, {"total": "3.00"}, visitor_id=ALICE)
    assert count(ctx, records) == 0 and ctx.store.list("toy", ALICE, 10) == []


def test_approve_saves_the_record_with_the_full_audit_trail_and_deletes_the_review() -> None:
    ctx, _, clock = make_ctx([response(total="-5.00")])
    review = begin(ctx)
    clock.advance(timedelta(minutes=1))
    edit(ctx, review.id, {"total": "5.00"}, visitor_id=ALICE)
    clock.advance(timedelta(minutes=1))
    edit(ctx, review.id, {"store": "Shop"}, visitor_id=ALICE)
    clock.advance(timedelta(minutes=1))
    record = approve(ctx, review.id, visitor_id=ALICE)

    assert (record.owner, record.pack, record.model, record.prompt_version) == (
        ALICE, "toy", "fake-1", "toy-v3")
    assert record.approved_at == NOW + timedelta(minutes=3)
    assert record.claims == {"store": "Shop", "total": "5.00", "items": []}
    assert record.findings == []
    original, first, second = record.audit
    assert (original.kind, original.field_path, original.at) == ("extraction", "$", NOW)
    assert original.new == {"store": "Cafe", "total": "-5.00", "items": []}
    assert [(e.kind, e.field_path, e.old, e.new) for e in (first, second)] == [
        ("edit", "total", "-5.00", "5.00"), ("edit", "store", "Cafe", "Shop")]
    assert ctx.store.get(record.id) == record  # saved, with the audit entries
    assert ctx.sessions.get(review.id) is None


def test_approving_twice_never_creates_a_second_record() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    approve(ctx, review.id, visitor_id=ALICE)
    with pytest.raises(StageError) as err:
        approve(ctx, review.id, visitor_id=ALICE)
    assert (err.value.stage, err.value.message) == ("approve", NOT_FOUND)
    assert count(ctx, records) == 1


def test_a_save_failure_keeps_the_review_and_names_approve() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)

    class FailingStore:
        def __init__(self, inner):
            self.inner = inner

        def list(self, *args):
            return self.inner.list(*args)

        def save(self, record):
            raise RuntimeError("disk full")

    broken = replace(ctx, store=FailingStore(ctx.store))
    with pytest.raises(StageError, match="Nothing was approved") as err:
        approve(broken, review.id, visitor_id=ALICE)
    assert err.value.stage == "approve" and isinstance(err.value.__cause__, RuntimeError)
    assert ctx.sessions.get(review.id) is not None and count(ctx, records) == 0
    approve(ctx, review.id, visitor_id=ALICE)  # can be retried


# ---- ownership and uniform "not found" ---------------------------------------

ACTIONS = {
    "edit": lambda ctx, rid, visitor: edit(ctx, rid, {"total": "1.00"}, visitor_id=visitor),
    "approve": lambda ctx, rid, visitor: approve(ctx, rid, visitor_id=visitor),
    "reject": lambda ctx, rid, visitor: reject(ctx, rid, visitor_id=visitor),
}


@pytest.mark.parametrize("action", ACTIONS)
def test_a_different_visitor_gets_a_stage_error_and_changes_nothing(action: str) -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx, ALICE)
    before = ctx.sessions.get(review.id)
    with pytest.raises(StageError) as err:
        ACTIONS[action](ctx, review.id, BOB)
    assert (err.value.stage, err.value.message) == (action, NOT_FOUND)
    assert ctx.sessions.get(review.id) == before and count(ctx, records) == 0
    ACTIONS["reject"](ctx, review.id, ALICE)  # the real owner still can act


@pytest.mark.parametrize("action", ACTIONS)
def test_missing_expired_and_foreign_reviews_look_exactly_the_same(action: str) -> None:
    ctx, _, clock = make_ctx([response(), response(), response()])
    foreign = begin(ctx, ALICE)
    expired = begin(ctx, BOB)
    clock.advance(TTL)
    live_foreign = begin(ctx, ALICE)  # a fresh review, owned by someone else
    outcomes = set()
    for review_id, visitor in (("no-such-id", BOB), (expired.id, BOB), (live_foreign.id, BOB),
                               (foreign.id, BOB), ("", BOB), (live_foreign.id, "")):
        with pytest.raises(StageError) as err:
            ACTIONS[action](ctx, review_id, visitor)
        outcomes.add((err.value.stage, err.value.message))
    assert outcomes == {(action, "Review not found.")}


def test_a_blank_visitor_id_never_matches_an_owner() -> None:
    ctx, _, _ = make_ctx()
    review = begin(ctx)
    for action in ACTIONS:
        with pytest.raises(StageError, match=NOT_FOUND):
            ACTIONS[action](ctx, review.id, "")


# ---- clock and generic core ------------------------------------------------


def test_every_timestamp_comes_from_the_injected_clock() -> None:
    seen: list[datetime] = []

    def spy(claims, rule_ctx):
        seen.append(rule_ctx.now)
        return []

    ctx, _, clock = make_ctx(rules=[spy])
    review = begin(ctx)
    clock.advance(timedelta(minutes=1))
    edited = edit(ctx, review.id, {"total": "2.00"}, visitor_id=ALICE)
    clock.advance(timedelta(minutes=1))
    record = approve(ctx, review.id, visitor_id=ALICE)
    assert review.extraction.created_at == NOW
    assert seen == [NOW, NOW + timedelta(minutes=1)]
    assert edited.edits[0].at == NOW + timedelta(minutes=1)
    assert record.approved_at == NOW + timedelta(minutes=2)


@pytest.mark.parametrize("module", [core.verify, core.pipeline, core.edits])
def test_modules_are_generic_and_never_read_real_time(module) -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"receipt|necromancer|hypothesis|\bapps\b|from packs|import packs", source, re.I)
    assert not re.search(r"datetime\.(now|utcnow)\(|time\.time\(", source)


# ---- property --------------------------------------------------------------


@settings(max_examples=25, deadline=None)
@given(st.lists(st.integers(0, 10**6).map(lambda n: f"{n}.00"), max_size=6))
def test_audit_trail_has_the_extraction_and_one_entry_per_real_change(totals: list[str]) -> None:
    ctx, _, _ = make_ctx([response(total="12.50")])
    review = begin(ctx)
    previous, expected = "12.50", []
    for total in totals:
        review = edit(ctx, review.id, {"total": total}, visitor_id=ALICE)
        if total != previous:
            expected.append((previous, total))
            previous = total
    record = approve(ctx, review.id, visitor_id=ALICE)
    assert record.audit[0].kind == "extraction"
    assert [(e.old, e.new) for e in record.audit[1:]] == expected
    assert all(e.kind == "edit" and e.field_path == "total" for e in record.audit[1:])
    assert record.claims["total"] == previous
    assert ctx.store.get(record.id).audit == record.audit


# ---- the hint ---------------------------------------------------------------------------

import inspect  # noqa: E402

HINT = "The input is written in English."
HINT_LINE = "Information given by the user (trust it over guessing): " + HINT
MARKER = "UNIQUE-HINT-MARKER-4417"


def database_text(ctx: PipelineContext) -> str:
    """Every row of every table, as one string."""
    with ctx.store.engine.connect() as conn:
        rows = [row for table in ("reviews", "records", "audit_entries", "request_log")
                for row in conn.execute(sa.text(f"select * from {table}")).fetchall()]
    return " ".join(str(row) for row in rows)


def test_start_passes_the_hint_to_the_extract_stage() -> None:
    ctx, client, _ = make_ctx()
    review = start(ctx, "toy", text="some text", hint=HINT, visitor_id=ALICE)
    assert client.calls[0].prompt == "Extract the toy.\n\n" + HINT_LINE
    assert review.owner == ALICE and review.claims["store"] == "Cafe"


def test_start_without_a_hint_sends_the_pack_prompt_exactly_as_before() -> None:
    ctx, client, _ = make_ctx()
    begin(ctx)
    assert client.calls[0].prompt == "Extract the toy."


@pytest.mark.parametrize("hint", [None, "", "  ", "\n"])
def test_start_treats_a_blank_hint_as_no_hint(hint) -> None:
    ctx, client, _ = make_ctx()
    start(ctx, "toy", text="some text", hint=hint, visitor_id=ALICE)
    assert client.calls[0].prompt == "Extract the toy."


def test_start_keeps_the_hint_when_the_model_has_to_retry() -> None:
    ctx, client, _ = make_ctx(["not json", response()])
    review = start(ctx, "toy", text="some text", hint=HINT, visitor_id=ALICE)
    assert len(client.calls) == 2 and HINT_LINE in client.calls[0].prompt and HINT_LINE in client.calls[1].prompt
    assert ctx.sessions.get(review.id) is not None


def test_the_hint_is_not_stored_in_the_review_the_record_or_the_database() -> None:
    ctx, _, _ = make_ctx()
    review = start(ctx, "toy", text="some text", hint=MARKER, visitor_id=ALICE)
    assert MARKER not in review.model_dump_json() and MARKER not in database_text(ctx)
    edited = edit(ctx, review.id, {"total": "9.00"}, visitor_id=ALICE)
    record = approve(ctx, review.id, visitor_id=ALICE)
    assert MARKER not in edited.model_dump_json() and MARKER not in record.model_dump_json()
    assert MARKER not in database_text(ctx)
    for model in (Review, Record, type(review.extraction)):
        assert "hint" not in model.model_fields


def test_start_rejects_a_bad_hint_before_the_model_and_stores_nothing() -> None:
    for bad in ("x" * 201, "a\nb", "a\x00b", "a\u2028b"):
        ctx, client, _ = make_ctx()
        with pytest.raises(StageError) as err:
            start(ctx, "toy", text="some text", hint=bad, visitor_id=ALICE)
        assert err.value.stage == "extract" and client.calls == []
        assert (count(ctx, reviews), count(ctx, records)) == (0, 0)


def test_the_hint_is_a_keyword_only_argument_of_start_with_no_effect_on_ownership() -> None:
    parameter = inspect.signature(start).parameters["hint"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is None
    ctx, _, _ = make_ctx()
    review = start(ctx, "toy", text="some text", hint=HINT, visitor_id=ALICE)
    with pytest.raises(StageError, match=NOT_FOUND):
        edit(ctx, review.id, {"total": "1.00"}, visitor_id=BOB)
