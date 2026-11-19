"""Pending reviews, stored in the `reviews` table with an expiry time.

The clock is injectable, so expiry never depends on the real time in tests.
"""

import secrets
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa

from core.models import Extraction, Finding, Review
from core.storage.sqlalchemy_store import SqlAlchemyStore, reviews

Clock = Callable[[], datetime]
DEFAULT_TTL = timedelta(minutes=30)


def utc_now() -> datetime:
    """Default clock. The only place in the session code that reads real time."""
    return datetime.now(timezone.utc)


class ReviewSessions:
    def __init__(
        self,
        store: SqlAlchemyStore,
        *,
        ttl: timedelta = DEFAULT_TTL,
        clock: Clock = utc_now,
    ) -> None:
        self._engine = store.engine
        self._ttl = ttl
        self._clock = clock

    def create(
        self,
        *,
        pack: str,
        owner: str,
        extraction: Extraction,
        claims: dict[str, Any],
        findings: Sequence[Finding] = (),
    ) -> Review:
        review = Review(
            id=secrets.token_urlsafe(16),
            pack=pack,
            owner=owner,
            extraction=extraction,
            claims=claims,
            findings=list(findings),
        )
        with self._engine.begin() as conn:
            conn.execute(
                sa.insert(reviews).values(
                    id=review.id,
                    pack=pack,
                    owner=owner,
                    status=review.status.value,
                    data=review.model_dump(mode="json"),
                    expires_at=self._clock() + self._ttl,
                )
            )
        return review

    def get(self, review_id: str) -> Review | None:
        """Return the pending review, or None if it is missing or expired."""
        query = sa.select(reviews.c.data).where(
            reviews.c.id == review_id, reviews.c.expires_at > self._clock()
        )
        with self._engine.connect() as conn:
            row = conn.execute(query).first()
        return None if row is None else Review.model_validate(row.data)

    def update(self, review: Review) -> bool:
        """Save changes to a live review. Keeps its expiry. False if missing or expired."""
        statement = (
            sa.update(reviews)
            .where(reviews.c.id == review.id, reviews.c.expires_at > self._clock())
            .values(status=review.status.value, data=review.model_dump(mode="json"))
        )
        with self._engine.begin() as conn:
            return conn.execute(statement).rowcount == 1

    def delete(self, review_id: str) -> bool:
        with self._engine.begin() as conn:
            return conn.execute(sa.delete(reviews).where(reviews.c.id == review_id)).rowcount == 1

    def expire(self) -> int:
        """Delete expired reviews. Returns how many were removed."""
        with self._engine.begin() as conn:
            result = conn.execute(sa.delete(reviews).where(reviews.c.expires_at <= self._clock()))
            return result.rowcount
