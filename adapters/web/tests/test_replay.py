import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from hypothesis import given
from hypothesis import strategies as st

import core.pack as pack_module
from adapters.web.replay import HISTORY_TEXT, NoLimiter, ReplayClient, load_samples, replay_sample
from apps.receipt_checker.pack import PACK
from apps.receipt_checker.samples import generate
from apps.receipt_checker.schema import ReceiptClaims
from core.limits import Limits, RateLimiter
from core.llm import LLMClient
from core.pack import register
from core.pipeline import PipelineContext
from core.storage.sqlalchemy_store import SqlAlchemyStore, records, request_log, reviews
from tests.fakes import FakeClock, FakeLLMClient

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
SAMPLES_DIR = Path(generate.__file__).parent


def sample_text(name: str, suffix: str = "json") -> str:
    return (SAMPLES_DIR / f"{name}.{suffix}").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def make_ctx() -> PipelineContext:
    ctx = PipelineContext.build(SqlAlchemyStore("sqlite://"), FakeLLMClient([]), limits=Limits(100, 1000), clock=FakeClock(NOW))
    return PipelineContext(ctx.store, ctx.sessions, NoLimiter(), ctx.client, ctx.clock)


def count(ctx: PipelineContext, table: sa.Table) -> int:
    with ctx.store.engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()


# ---- ReplayClient and NoLimiter ---------------------------------------------------------------


def test_the_replay_client_is_an_llm_client_with_the_sample_model_name() -> None:
    client = ReplayClient("{}")
    assert isinstance(client, LLMClient) and client.model == "sample-replay"
    assert ReplayClient.model == "sample-replay"


@given(st.text(), st.text(), st.one_of(st.none(), st.binary()), st.dictionaries(st.text(max_size=5), st.integers(), max_size=3))
def test_the_replay_client_always_returns_its_one_answer(answer: str, prompt: str, image, schema: dict) -> None:
    client = ReplayClient(answer)
    assert client.complete(prompt, text=None, image=image, json_schema=schema) == answer
    assert client.complete("other", text="x", image=None, json_schema={}) == answer  # no queue, no state


def test_the_replay_client_does_not_live_in_the_tests_package() -> None:
    assert ReplayClient.__module__ == "adapters.web.replay"


def test_the_no_op_limiter_has_the_rate_limiters_interface_and_does_nothing() -> None:
    assert inspect.signature(NoLimiter.check_and_record).parameters.keys() == inspect.signature(RateLimiter.check_and_record).parameters.keys()
    limiter = NoLimiter()
    assert all(limiter.check_and_record("anyone") is None for _ in range(5000))


# ---- load_samples ------------------------------------------------------------------------------------


def write(directory: Path, name: str, text: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(text, encoding="utf-8")


def test_only_names_with_both_a_text_and_a_json_file_are_samples(tmp_path: Path) -> None:
    claims = sample_text("clean_usd")
    for name in ("a.txt", "a.json", "d.txt", "d.json", "e.txt", "e.json", "b.txt", "c.json", "f.history.json", "x.history.txt", "x.history.json"):
        write(tmp_path, name, claims if name.endswith(".json") else "printed")
    write(tmp_path, "d.history.json", json.dumps([json.loads(claims)]))
    write(tmp_path / "sub", "g.txt", "x")
    write(tmp_path / "sub", "g.json", claims)
    samples = load_samples(tmp_path, ReceiptClaims)
    assert list(samples) == ["a", "d", "e"]  # sorted; no lone files, no history files, no sub folders
    assert samples["a"].text == "printed" and samples["a"].claims == claims and samples["a"].history == ()


def test_history_entries_are_kept_as_json_text_and_validated(tmp_path: Path) -> None:
    claims = json.loads(sample_text("clean_usd"))
    write(tmp_path, "s.txt", "t")
    write(tmp_path, "s.json", json.dumps(claims))
    write(tmp_path, "s.history.json", json.dumps([claims, claims]))
    (history,) = [load_samples(tmp_path, ReceiptClaims)["s"].history]
    assert len(history) == 2 and all(json.loads(entry) == claims for entry in history)


@pytest.mark.parametrize("history", ["{}", '"text"', "[1]", '[{"store": "x"}]', "not json"])
def test_a_broken_history_file_stops_startup(tmp_path: Path, history: str) -> None:
    write(tmp_path, "s.txt", "t")
    write(tmp_path, "s.json", sample_text("clean_usd"))
    write(tmp_path, "s.history.json", history)
    with pytest.raises(ValueError):
        load_samples(tmp_path, ReceiptClaims)


def test_the_rejection_flag_marks_an_expected_extraction_the_schema_refuses(tmp_path: Path) -> None:
    write(tmp_path, "good.txt", "t")
    write(tmp_path, "good.json", sample_text("clean_usd"))
    write(tmp_path, "bad.txt", "t")
    write(tmp_path, "bad.json", sample_text("unsupported_currency_eur"))
    write(tmp_path, "junk.txt", "t")
    write(tmp_path, "junk.json", "not json at all")
    samples = load_samples(tmp_path, ReceiptClaims)
    assert [(n, samples[n].expected_rejection) for n in samples] == [("bad", True), ("good", False), ("junk", True)]


def test_a_missing_samples_folder_means_no_samples(tmp_path: Path) -> None:
    assert load_samples(tmp_path / "nope", ReceiptClaims) == {}


def test_the_bundled_receipt_samples_load_with_their_history() -> None:
    samples = load_samples(SAMPLES_DIR, ReceiptClaims)
    assert sorted(samples) == sorted(s.name for s in generate.build_samples())
    assert len(samples["planted_unusual_price_usd"].history) == 4 and len(samples["planted_possible_duplicate_idr"].history) == 1
    assert samples["clean_usd"].history == () and [n for n, s in samples.items() if s.expected_rejection] == ["unsupported_currency_eur"]


# ---- replay_sample -----------------------------------------------------------------------------------


def test_replaying_a_sample_runs_the_real_pipeline_and_labels_the_model() -> None:
    register(PACK)
    ctx, samples = make_ctx(), load_samples(SAMPLES_DIR, ReceiptClaims)
    review = replay_sample(ctx, PACK, samples["planted_line_sum_matches_subtotal_usd"], "alice")
    assert [f.rule_id for f in review.findings] == ["line_sum_matches_subtotal"]
    assert review.owner == "alice" and review.extraction.model == "sample-replay"
    assert (count(ctx, reviews), count(ctx, records), count(ctx, request_log)) == (1, 0, 0)


def test_history_is_seeded_once_per_visitor_and_never_shared() -> None:
    register(PACK)
    ctx, samples = make_ctx(), load_samples(SAMPLES_DIR, ReceiptClaims)
    sample = samples["planted_unusual_price_usd"]
    for _ in range(3):
        assert [f.rule_id for f in replay_sample(ctx, PACK, sample, "alice").findings] == ["unusual_price"]
    assert len(ctx.store.list("receipt_checker", "alice", 200)) == 4 and ctx.store.list("receipt_checker", "bob", 200) == []
    assert [f.rule_id for f in replay_sample(ctx, PACK, sample, "bob").findings] == ["unusual_price"]
    assert len(ctx.store.list("receipt_checker", "bob", 200)) == 4 and len(ctx.store.list("receipt_checker", "alice", 200)) == 4
    assert count(ctx, reviews) == 4  # one pending review per click, none left over from seeding


def test_seeding_goes_through_start_and_approve_with_the_history_text() -> None:
    register(PACK)
    ctx, samples = make_ctx(), load_samples(SAMPLES_DIR, ReceiptClaims)
    replay_sample(ctx, PACK, samples["planted_possible_duplicate_idr"], "alice")
    (saved,) = ctx.store.list("receipt_checker", "alice", 200)
    assert saved.owner == "alice" and saved.model == "sample-replay" and saved.audit[0].kind == "extraction"
    assert HISTORY_TEXT  # the placeholder text for the earlier receipts is a fixed, non-blank string
