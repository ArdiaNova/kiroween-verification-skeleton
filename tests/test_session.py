import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa

from core.models import Extraction, Finding, ReviewStatus
from core.session import DEFAULT_TTL, ReviewSessions, utc_now
from core.storage.sqlalchemy_store import SqlAlchemyStore, reviews

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
TTL = timedelta(minutes=10)


class FakeClock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now += delta


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store() -> SqlAlchemyStore:
    return SqlAlchemyStore("sqlite://")


@pytest.fixture
def sessions(store: SqlAlchemyStore, clock: FakeClock) -> ReviewSessions:
    return ReviewSessions(store, ttl=TTL, clock=clock)


def extraction() -> Extraction:
    return Extraction(
        id="x1", pack="p", claims={"total": Decimal("1.50")},
        model="m", prompt_version="v1", created_at=T0,
    )


def create(sessions: ReviewSessions, owner: str = "alice"):
    return sessions.create(
        pack="p", owner=owner, extraction=extraction(), claims={"total": Decimal("1.50")}
    )


def count(store: SqlAlchemyStore) -> int:
    with store.engine.connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(reviews)).scalar_one()


def test_create_then_get(sessions: ReviewSessions) -> None:
    review = create(sessions)
    loaded = sessions.get(review.id)
    assert loaded is not None
    assert (loaded.id, loaded.pack, loaded.owner) == (review.id, "p", "alice")
    assert loaded.status is ReviewStatus.pending
    assert loaded.extraction.model == "m"


def test_review_ids_are_random_urlsafe_tokens(sessions: ReviewSessions) -> None:
    ids = {create(sessions).id for _ in range(20)}
    assert len(ids) == 20
    assert all(len(i) == 22 and re.fullmatch(r"[A-Za-z0-9_-]+", i) for i in ids)


def test_decimal_in_review_claims_is_stored_as_exact_string(
    sessions: ReviewSessions, store: SqlAlchemyStore
) -> None:
    review = create(sessions)
    assert sessions.get(review.id).claims == {"total": "1.50"}
    with store.engine.connect() as conn:
        raw = conn.execute(sa.text("select data from reviews")).scalar_one()
    assert '"1.50"' in raw


def test_expiry_is_a_column_set_from_the_injected_clock(
    sessions: ReviewSessions, store: SqlAlchemyStore
) -> None:
    review = create(sessions)
    with store.engine.connect() as conn:
        expires = conn.execute(sa.select(reviews.c.expires_at).where(reviews.c.id == review.id)).scalar_one()
    assert expires == T0 + TTL and expires.tzinfo is not None


def test_expired_review_is_not_returned(sessions: ReviewSessions, clock: FakeClock) -> None:
    review = create(sessions)
    clock.advance(TTL - timedelta(seconds=1))
    assert sessions.get(review.id) is not None
    clock.advance(timedelta(seconds=1))  # exactly at expiry
    assert sessions.get(review.id) is None


def test_get_unknown_returns_none(sessions: ReviewSessions) -> None:
    assert sessions.get("nope") is None


def test_update_persists_changes_and_keeps_expiry(
    sessions: ReviewSessions, store: SqlAlchemyStore, clock: FakeClock
) -> None:
    review = create(sessions)
    clock.advance(timedelta(minutes=5))
    review.claims = {"total": Decimal("2.00")}
    review.findings = [Finding(rule_id="r", severity="error", message="m", evidence={"v": Decimal("2.00")})]
    assert sessions.update(review) is True
    loaded = sessions.get(review.id)
    assert loaded.claims == {"total": "2.00"} and loaded.findings[0].evidence == {"v": "2.00"}
    with store.engine.connect() as conn:
        expires = conn.execute(sa.select(reviews.c.expires_at)).scalar_one()
    assert expires == T0 + TTL  # update does not extend the expiry


def test_update_expired_or_missing_returns_false(sessions: ReviewSessions, clock: FakeClock) -> None:
    review = create(sessions)
    clock.advance(TTL)
    assert sessions.update(review) is False
    assert sessions.get(review.id) is None


def test_delete(sessions: ReviewSessions) -> None:
    review = create(sessions)
    assert sessions.delete(review.id) is True
    assert sessions.get(review.id) is None
    assert sessions.delete(review.id) is False


def test_expire_removes_only_expired_reviews(
    sessions: ReviewSessions, store: SqlAlchemyStore, clock: FakeClock
) -> None:
    old = [create(sessions) for _ in range(2)]
    clock.advance(timedelta(minutes=6))
    fresh = create(sessions)
    clock.advance(timedelta(minutes=5))  # old ones expired, fresh one has 5 minutes left
    assert sessions.expire() == 2
    assert count(store) == 1
    assert sessions.get(fresh.id) is not None
    assert all(sessions.get(r.id) is None for r in old)
    assert sessions.expire() == 0


def test_default_clock_is_utc_aware_and_ttl_is_set() -> None:
    assert utc_now().tzinfo is not None
    assert DEFAULT_TTL > timedelta(0)


def test_an_owner_keeps_at_most_the_newest_pending_reviews(sessions: ReviewSessions, store: SqlAlchemyStore, clock: FakeClock) -> None:
    from core.session import MAX_PENDING_PER_OWNER
    made = []
    for _ in range(MAX_PENDING_PER_OWNER + 5):
        made.append(create(sessions).id)
        clock.advance(timedelta(seconds=1))
    other = create(sessions, owner="bob").id
    assert count(store) == MAX_PENDING_PER_OWNER + 1
    assert sessions.get(made[0]) is None and sessions.get(made[-1]) is not None and sessions.get(other) is not None
