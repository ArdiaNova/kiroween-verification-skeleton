"""SQLAlchemy storage: SQLite by default, PostgreSQL when DATABASE_URL says so.

Every value is passed through model_dump(mode="json") before it reaches a JSON
column, so Decimal values are stored as exact strings and never as floats.
"""

from __future__ import annotations  # `list` is also a method name in the store class

import os
from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from core.models import AuditEntry, Finding, Record

DEFAULT_DATABASE_URL = "sqlite:///data.db"


def resolve_database_url(environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    return env.get("DATABASE_URL") or DEFAULT_DATABASE_URL


class UTCDateTime(sa.types.TypeDecorator):
    """Stores aware datetimes as naive UTC and returns aware UTC datetimes."""

    impl = sa.DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime is not allowed")
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return None if value is None else value.replace(tzinfo=timezone.utc)


metadata = sa.MetaData()

records = sa.Table(
    "records",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("pack", sa.String, nullable=False),
    sa.Column("owner", sa.String, nullable=False),
    sa.Column("claims", sa.JSON, nullable=False),
    sa.Column("findings", sa.JSON, nullable=False),
    sa.Column("model", sa.String, nullable=False),
    sa.Column("prompt_version", sa.String, nullable=False),
    sa.Column("approved_at", UTCDateTime, nullable=False),
    sa.Index("ix_records_pack_owner", "pack", "owner"),
)

audit_entries = sa.Table(
    "audit_entries",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("record_id", sa.String, sa.ForeignKey("records.id"), nullable=False, index=True),
    sa.Column("at", UTCDateTime, nullable=False),
    sa.Column("kind", sa.String, nullable=False),
    sa.Column("field_path", sa.String, nullable=False),
    sa.Column("old", sa.JSON),
    sa.Column("new", sa.JSON),
)

reviews = sa.Table(
    "reviews",
    metadata,
    sa.Column("id", sa.String, primary_key=True),
    sa.Column("pack", sa.String, nullable=False),
    sa.Column("owner", sa.String, nullable=False),
    sa.Column("status", sa.String, nullable=False),
    sa.Column("data", sa.JSON, nullable=False),  # full Review, dumped in json mode
    sa.Column("expires_at", UTCDateTime, nullable=False, index=True),
)

request_log = sa.Table(
    "request_log",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("visitor_id", sa.String, nullable=False),
    sa.Column("at", UTCDateTime, nullable=False),
    sa.Index("ix_request_log_visitor_at", "visitor_id", "at"),
    sa.Index("ix_request_log_at", "at"),
)


def driver_url(url: str) -> str:
    """Use the psycopg 3 driver for a plain postgres:// or postgresql:// URL.

    Hosts such as Neon hand out plain URLs, which SQLAlchemy would give to psycopg2.
    A URL that already names a driver ("postgresql+..."), or any other database, is kept.
    """
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def _make_engine(url: str) -> Engine:
    if not url.startswith("sqlite"):
        # pool_pre_ping: a hosted database may close idle connections between requests
        return sa.create_engine(driver_url(url), pool_pre_ping=True)
    kwargs: dict[str, Any] = {"connect_args": {"check_same_thread": False}}
    if url in ("sqlite://", "sqlite:///:memory:"):
        kwargs["poolclass"] = StaticPool  # one shared in-memory database
    engine = sa.create_engine(url, **kwargs)

    @sa.event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return engine


class SqlAlchemyStore:
    def __init__(self, url: str | None = None) -> None:
        self.url = url or resolve_database_url()
        self.engine = _make_engine(self.url)
        metadata.create_all(self.engine)

    def save(self, record: Record) -> str:
        data = record.model_dump(mode="json")
        with self.engine.begin() as conn:
            conn.execute(
                sa.insert(records).values(
                    id=record.id,
                    pack=record.pack,
                    owner=record.owner,
                    claims=data["claims"],
                    findings=data["findings"],
                    model=record.model,
                    prompt_version=record.prompt_version,
                    approved_at=record.approved_at,
                )
            )
            if record.audit:
                conn.execute(
                    sa.insert(audit_entries),
                    [
                        {
                            "record_id": record.id,
                            "at": entry.at,
                            "kind": entry.kind,
                            "field_path": entry.field_path,
                            "old": dumped["old"],
                            "new": dumped["new"],
                        }
                        for entry, dumped in zip(record.audit, data["audit"], strict=True)
                    ],
                )
        return record.id

    def get(self, record_id: str) -> Record:
        with self.engine.connect() as conn:
            row = conn.execute(sa.select(records).where(records.c.id == record_id)).first()
            if row is None:
                raise KeyError(record_id)
            return self._load(conn, [row])[0]

    def list(self, pack: str, owner: str, limit: int) -> list[Record]:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        query = (
            sa.select(records)
            .where(records.c.pack == pack, records.c.owner == owner)  # owner filter in SQL
            .order_by(records.c.approved_at.desc(), records.c.id.desc())
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return self._load(conn, conn.execute(query).all())

    @staticmethod
    def _load(conn: sa.Connection, rows: list[Any]) -> list[Record]:
        ids = [row.id for row in rows]
        audit: dict[str, list[AuditEntry]] = {i: [] for i in ids}
        if ids:
            query = (
                sa.select(audit_entries)
                .where(audit_entries.c.record_id.in_(ids))
                .order_by(audit_entries.c.id)
            )
            for a in conn.execute(query):
                audit[a.record_id].append(
                    AuditEntry(at=a.at, kind=a.kind, field_path=a.field_path, old=a.old, new=a.new)
                )
        return [
            Record(
                id=row.id,
                pack=row.pack,
                owner=row.owner,
                claims=row.claims,
                findings=[Finding.model_validate(f) for f in row.findings],
                model=row.model,
                prompt_version=row.prompt_version,
                approved_at=row.approved_at,
                audit=audit[row.id],
            )
            for row in rows
        ]
