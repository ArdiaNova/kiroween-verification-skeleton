"""Rate limiting, counted in the database (table `request_log`).

Two limits apply to the same window:

- RATE_LIMIT_PER_VISITOR: most requests one visitor may make in the window.
- RATE_LIMIT_PER_DAY: most requests all visitors together may make in the window.

The window is the UTC calendar day: from 00:00:00 UTC (inclusive) to the next
00:00:00 UTC (exclusive). Both limits reset at that moment, whatever time zone
the visitor is in.

The check and the insert happen in one transaction that holds a write lock
(BEGIN IMMEDIATE on SQLite, an advisory lock on PostgreSQL), so two parallel
requests cannot both pass at the limit. Rejected requests are not recorded.
The clock is injectable, and this module never reads real time itself.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

from core.errors import StageError
from core.session import Clock, utc_now
from core.storage.sqlalchemy_store import SqlAlchemyStore, request_log

DEFAULT_PER_VISITOR = 20
DEFAULT_PER_DAY = 200
_ADVISORY_LOCK_KEY = 7_283_001  # arbitrary constant, PostgreSQL only
KEEP_LOG = timedelta(days=1)  # request_log rows older than the day before the window are removed


def _read_limit(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None:
        return default
    if not re.fullmatch(r"[0-9]+", raw.strip()) or int(raw) < 1:
        raise StageError("limit", f"{name} must be a whole number of 1 or more, got {raw!r}.")
    return int(raw)


@dataclass(frozen=True)
class Limits:
    per_visitor: int = DEFAULT_PER_VISITOR
    per_day: int = DEFAULT_PER_DAY

    def __post_init__(self) -> None:
        for name, value in (("per_visitor", self.per_visitor), ("per_day", self.per_day)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise StageError("limit", f"{name} limit must be a whole number of 1 or more, got {value!r}.")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Limits:
        env = os.environ if environ is None else environ
        return cls(
            per_visitor=_read_limit(env, "RATE_LIMIT_PER_VISITOR", DEFAULT_PER_VISITOR),
            per_day=_read_limit(env, "RATE_LIMIT_PER_DAY", DEFAULT_PER_DAY),
        )


def _take_write_lock(conn: sa.Connection) -> None:
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("BEGIN IMMEDIATE")
    elif conn.dialect.name == "postgresql":
        conn.execute(sa.text("SELECT pg_advisory_xact_lock(:key)"), {"key": _ADVISORY_LOCK_KEY})


def _count(conn: sa.Connection, start: datetime, end: datetime, visitor_id: str | None) -> int:
    query = (
        sa.select(sa.func.count())
        .select_from(request_log)
        .where(request_log.c.at >= start, request_log.c.at < end)
    )
    if visitor_id is not None:
        query = query.where(request_log.c.visitor_id == visitor_id)
    return conn.execute(query).scalar_one()


class RateLimiter:
    def __init__(
        self, store: SqlAlchemyStore, limits: Limits | None = None, *, clock: Clock = utc_now
    ) -> None:
        self._engine = store.engine
        self._limits = limits or Limits.from_env()
        self._clock = clock

    def check_and_record(self, visitor_id: str) -> None:
        """Record one request, or raise StageError("limit", ...) if a limit is reached."""
        now = self._now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        with self._engine.begin() as conn:
            _take_write_lock(conn)
            if _count(conn, start, end, visitor_id) >= self._limits.per_visitor:
                raise StageError(
                    "limit",
                    f"Request limit reached: at most {self._limits.per_visitor} requests per "
                    f"visitor per day. Try again after {end:%Y-%m-%d %H:%M} UTC.",
                )
            if _count(conn, start, end, None) >= self._limits.per_day:
                raise StageError(
                    "limit",
                    f"Daily limit reached: this demo accepts {self._limits.per_day} requests "
                    f"per day. Try again after {end:%Y-%m-%d %H:%M} UTC.",
                )
            conn.execute(sa.insert(request_log).values(visitor_id=visitor_id, at=now))
            conn.execute(sa.delete(request_log).where(request_log.c.at < start - KEEP_LOG))  # old days count for nothing

    def _now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return now.astimezone(timezone.utc)
