import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st

import core.limits
from core.errors import StageError
from core.limits import DEFAULT_PER_DAY, DEFAULT_PER_VISITOR, Limits, RateLimiter
from core.storage.sqlalchemy_store import SqlAlchemyStore, request_log

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def make(per_visitor: int = 3, per_day: int = 100, clock: FakeClock | None = None):
    store = SqlAlchemyStore("sqlite://")
    clock = clock or FakeClock()
    return store, clock, RateLimiter(store, Limits(per_visitor, per_day), clock=clock)


def rows(store: SqlAlchemyStore) -> int:
    with store.engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(request_log)).scalar_one()


def test_request_after_the_limit_is_rejected_with_stage_limit() -> None:
    store, _, limiter = make(per_visitor=3)
    for _ in range(3):
        limiter.check_and_record("alice")
    with pytest.raises(StageError) as err:
        limiter.check_and_record("alice")
    assert err.value.stage == "limit"
    assert "3 requests per visitor per day" in err.value.message
    assert "2026-01-02 00:00 UTC" in err.value.message
    assert rows(store) == 3  # the rejected request was not recorded


def test_limits_are_per_visitor() -> None:
    _, _, limiter = make(per_visitor=2)
    for _ in range(2):
        limiter.check_and_record("alice")
    limiter.check_and_record("bob")  # bob is unaffected
    with pytest.raises(StageError):
        limiter.check_and_record("alice")


def test_daily_limit_counts_all_visitors() -> None:
    store, _, limiter = make(per_visitor=5, per_day=3)
    for visitor in ("a", "b", "c"):
        limiter.check_and_record(visitor)
    with pytest.raises(StageError, match="Daily limit reached: this demo accepts 3 requests"):
        limiter.check_and_record("d")
    assert rows(store) == 3


def test_limits_reset_on_a_new_utc_day() -> None:
    _, clock, limiter = make(per_visitor=1)
    clock.now = datetime(2026, 1, 1, 23, 59, 59, tzinfo=timezone.utc)
    limiter.check_and_record("alice")
    with pytest.raises(StageError):
        limiter.check_and_record("alice")
    clock.now = datetime(2026, 1, 2, 0, 0, 0, tzinfo=timezone.utc)  # next UTC day starts
    limiter.check_and_record("alice")


def test_day_window_is_the_utc_day_not_the_local_day() -> None:
    _, clock, limiter = make(per_visitor=1)
    tz = timezone(timedelta(hours=7))
    clock.now = datetime(2026, 1, 2, 6, 30, tzinfo=tz)  # 2026-01-01 23:30 UTC
    limiter.check_and_record("alice")
    clock.now = datetime(2026, 1, 2, 7, 30, tzinfo=tz)  # 2026-01-02 00:30 UTC: new day
    limiter.check_and_record("alice")
    clock.now = datetime(2026, 1, 2, 20, 0, tzinfo=tz)  # 2026-01-02 13:00 UTC: same day
    with pytest.raises(StageError):
        limiter.check_and_record("alice")


def test_naive_clock_is_refused() -> None:
    _, clock, limiter = make()
    clock.now = datetime(2026, 1, 1, 10, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        limiter.check_and_record("alice")


@settings(max_examples=25, deadline=None)
@given(limit=st.integers(1, 6), attempts=st.integers(0, 12))
def test_accepted_requests_equal_min_of_attempts_and_limit(limit: int, attempts: int) -> None:
    store, _, limiter = make(per_visitor=limit)
    accepted = 0
    for _ in range(attempts):
        try:
            limiter.check_and_record("alice")
            accepted += 1
        except StageError as err:
            assert err.stage == "limit"
    assert accepted == min(attempts, limit) == rows(store)


def test_parallel_requests_cannot_both_pass_at_the_limit(tmp_path: Path) -> None:
    store = SqlAlchemyStore(f"sqlite:///{tmp_path / 'limits.db'}")
    limiter = RateLimiter(store, Limits(per_visitor=5, per_day=100), clock=FakeClock())
    threads_count, outcomes, barrier = 16, [], threading.Barrier(16)

    def hit() -> None:
        barrier.wait()
        try:
            limiter.check_and_record("alice")
            outcomes.append("ok")
        except StageError:
            outcomes.append("limit")

    threads = [threading.Thread(target=hit) for _ in range(threads_count)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(outcomes) == ["limit"] * 11 + ["ok"] * 5
    assert rows(store) == 5


def test_check_and_insert_run_in_one_transaction_with_a_write_lock() -> None:
    store, _, limiter = make()
    statements: list[str] = []

    @sa.event.listens_for(store.engine, "before_cursor_execute")
    def capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    @sa.event.listens_for(store.engine, "commit")
    def on_commit(conn):  # noqa: ANN001
        statements.append("COMMIT")

    limiter.check_and_record("alice")
    assert statements[0] == "BEGIN IMMEDIATE"
    assert statements.count("COMMIT") == 1 and statements[-1] == "COMMIT"
    assert any("count(*)" in s.lower() for s in statements)
    assert any(s.startswith("INSERT INTO request_log") for s in statements)


def test_failed_check_rolls_back_and_releases_the_lock(tmp_path: Path) -> None:
    store = SqlAlchemyStore(f"sqlite:///{tmp_path / 'l.db'}")
    limiter = RateLimiter(store, Limits(1, 100), clock=FakeClock())
    limiter.check_and_record("alice")
    with pytest.raises(StageError):
        limiter.check_and_record("alice")
    limiter.check_and_record("bob")  # would hang or fail if the lock were still held


def test_request_log_table_is_created_by_the_store() -> None:
    store = SqlAlchemyStore("sqlite://")
    assert "request_log" in sa.inspect(store.engine).get_table_names()


def test_limits_default_when_env_is_unset() -> None:
    limits = Limits.from_env({})
    assert (limits.per_visitor, limits.per_day) == (DEFAULT_PER_VISITOR, DEFAULT_PER_DAY) == (20, 200)


def test_limits_are_read_from_the_environment() -> None:
    env = {"RATE_LIMIT_PER_VISITOR": " 7 ", "RATE_LIMIT_PER_DAY": "50"}
    assert Limits.from_env(env) == Limits(7, 50)


def test_limits_read_os_environ_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_PER_VISITOR", "4")
    monkeypatch.delenv("RATE_LIMIT_PER_DAY", raising=False)
    assert Limits.from_env() == Limits(4, DEFAULT_PER_DAY)


@pytest.mark.parametrize("name", ["RATE_LIMIT_PER_VISITOR", "RATE_LIMIT_PER_DAY"])
@pytest.mark.parametrize("bad", ["abc", "0", "-1", "1.5", "", "  ", "1e3", "１２", "10 000"])
def test_invalid_env_values_fail_with_a_clear_message(name: str, bad: str) -> None:
    with pytest.raises(StageError) as err:
        Limits.from_env({name: bad})
    assert err.value.stage == "limit"
    assert name in err.value.message and "whole number of 1 or more" in err.value.message
    assert repr(bad) in err.value.message


@pytest.mark.parametrize("bad", [0, -3, True, 1.5])
def test_invalid_limits_object_is_refused(bad: object) -> None:
    with pytest.raises(StageError, match="whole number of 1 or more"):
        Limits(per_visitor=bad)  # type: ignore[arg-type]


@given(st.integers(1, 10**9))
def test_any_positive_integer_string_is_accepted(n: int) -> None:
    assert Limits.from_env({"RATE_LIMIT_PER_DAY": str(n)}).per_day == n


def test_limits_module_never_reads_real_time_itself() -> None:
    source = Path(core.limits.__file__).read_text(encoding="utf-8")
    assert not re.search(r"datetime\.(now|utcnow)\(|time\.time\(", source)


def test_old_request_log_rows_are_removed_and_never_count() -> None:
    store, clock, limiter = make(per_visitor=5)
    limiter.check_and_record("v")
    clock.now = T0 + timedelta(days=1)
    limiter.check_and_record("v")
    assert rows(store) == 2  # yesterday is kept
    clock.now = T0 + timedelta(days=3)
    limiter.check_and_record("v")
    assert rows(store) == 1  # older days are gone
