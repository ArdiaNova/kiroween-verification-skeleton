import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from hypothesis import given, settings
from hypothesis import strategies as st

from core.models import AuditEntry, Finding, Record
from core.storage.base import Storage
from core.storage.sqlalchemy_store import (
    DEFAULT_DATABASE_URL,
    SqlAlchemyStore,
    audit_entries,
    records,
    driver_url,
    resolve_database_url,
)

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_record(
    id: str = "r1", owner: str = "alice", pack: str = "p", at: datetime = T0, **kw
) -> Record:
    fields = dict(
        id=id, pack=pack, owner=owner, claims={"total": "1"}, findings=[],
        model="m", prompt_version="v1", approved_at=at,
    )
    fields.update(kw)
    return Record(**fields)


@pytest.fixture
def store() -> SqlAlchemyStore:
    return SqlAlchemyStore("sqlite://")


def test_store_satisfies_protocol(store: SqlAlchemyStore) -> None:
    s: Storage = store
    assert s.save(make_record()) == "r1"


def test_saved_record_keeps_its_audit_entries_in_order(store: SqlAlchemyStore) -> None:
    audit = [
        AuditEntry(at=T0, kind="extraction", field_path="total", old=None, new="10"),
        AuditEntry(at=T0 + timedelta(seconds=5), kind="edit", field_path="total", old="10", new="12"),
        AuditEntry(at=T0 + timedelta(seconds=9), kind="edit", field_path="store", old="a", new="b"),
    ]
    finding = Finding(rule_id="r", severity="warning", message="m", evidence={"k": 1})
    store.save(make_record(audit=audit, findings=[finding]))
    loaded = store.get("r1")
    assert loaded.audit == audit
    assert loaded.findings == [finding]
    assert loaded.model == "m" and loaded.prompt_version == "v1"
    assert loaded.approved_at == T0 and loaded.approved_at.tzinfo is not None


def test_get_missing_raises_key_error(store: SqlAlchemyStore) -> None:
    with pytest.raises(KeyError):
        store.get("nope")


def test_failed_save_rolls_back_everything(store: SqlAlchemyStore) -> None:
    store.save(make_record())
    dup = make_record(audit=[AuditEntry(at=T0, kind="edit", field_path="x", new="1")])
    with pytest.raises(sa.exc.IntegrityError):
        store.save(dup)
    with store.engine.connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(audit_entries)).scalar() == 0


def test_list_never_returns_another_owners_records(store: SqlAlchemyStore) -> None:
    store.save(make_record("a1", owner="alice"))
    store.save(make_record("b1", owner="bob"))
    store.save(make_record("a2", owner="alice", pack="other"))
    assert [r.id for r in store.list("p", "alice", 10)] == ["a1"]
    assert [r.id for r in store.list("p", "bob", 10)] == ["b1"]
    assert store.list("p", "carol", 10) == []


def test_list_filters_owner_in_sql_before_limit(store: SqlAlchemyStore) -> None:
    store.save(make_record("mine", owner="alice", at=T0))
    for i in range(5):  # newer records of another owner
        store.save(make_record(f"b{i}", owner="bob", at=T0 + timedelta(hours=i + 1)))
    statements: list[str] = []

    @sa.event.listens_for(store.engine, "before_cursor_execute")
    def capture(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        statements.append(statement)

    # A Python-side filter after LIMIT 1 would return [] here.
    assert [r.id for r in store.list("p", "alice", 1)] == ["mine"]
    select = next(s for s in statements if "FROM records" in s)
    assert "records.owner = ?" in select and "LIMIT" in select


def test_list_is_newest_first_and_respects_limit(store: SqlAlchemyStore) -> None:
    for i in range(4):
        store.save(make_record(f"r{i}", at=T0 + timedelta(hours=i)))
    assert [r.id for r in store.list("p", "alice", 3)] == ["r3", "r2", "r1"]
    with pytest.raises(ValueError):
        store.list("p", "alice", 0)


def test_finding_decimal_evidence_survives_save_and_load(store: SqlAlchemyStore) -> None:
    original = Decimal("10.50")
    finding = Finding(rule_id="r", severity="error", message="m", evidence={"total": original})
    store.save(make_record(findings=[finding]))
    loaded = store.get("r1").findings[0].evidence["total"]
    assert Decimal(loaded) == original
    assert loaded == "10.50"  # exact string, trailing zero kept
    with store.engine.connect() as conn:  # and the column holds a string, not a number
        raw = conn.execute(sa.select(records.c.findings)).scalar_one()
    assert raw[0]["evidence"]["total"] == "10.50"


@settings(max_examples=30, deadline=None)
@given(st.decimals(allow_nan=False, allow_infinity=False, places=None, min_value=-10**15, max_value=10**15))
def test_decimal_round_trips_exactly_in_claims_evidence_and_audit(d: Decimal) -> None:
    store = SqlAlchemyStore("sqlite://")
    record = make_record(
        claims={"total": d, "items": [{"price": d}]},
        findings=[Finding(rule_id="r", severity="info", message="m", evidence={"v": d})],
        audit=[AuditEntry(at=T0, kind="edit", field_path="total", old=d, new=d)],
    )
    store.save(record)
    loaded = store.get("r1")
    assert Decimal(loaded.claims["total"]) == d and loaded.claims["total"] == str(d)
    assert Decimal(loaded.claims["items"][0]["price"]) == d
    assert Decimal(loaded.findings[0].evidence["v"]) == d
    assert Decimal(loaded.audit[0].old) == d and Decimal(loaded.audit[0].new) == d


def test_high_precision_decimal_is_not_rounded(store: SqlAlchemyStore) -> None:
    d = Decimal("0.1000000000000000055511151231257827")
    store.save(make_record(claims={"x": d}))
    assert Decimal(store.get("r1").claims["x"]) == d


def test_default_url_and_database_url_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert resolve_database_url({}) == DEFAULT_DATABASE_URL == "sqlite:///data.db"
    pg = "postgresql://user:pw@host:5432/db"
    assert resolve_database_url({"DATABASE_URL": pg}) == pg  # PostgreSQL is selected by URL

    url = f"sqlite:///{tmp_path / 'env.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    first = SqlAlchemyStore()
    assert first.url == url
    first.save(make_record())
    assert SqlAlchemyStore().get("r1").id == "r1"  # a second instance sees the same file


def test_sqlite_enforces_foreign_keys(store: SqlAlchemyStore) -> None:
    with pytest.raises(sa.exc.IntegrityError), store.engine.begin() as conn:
        conn.execute(
            sa.insert(audit_entries).values(
                record_id="missing", at=T0, kind="edit", field_path="x", old=None, new=None
            )
        )


def test_json_columns_hold_plain_json(store: SqlAlchemyStore) -> None:
    store.save(make_record(claims={"total": Decimal("5.00")}))
    with store.engine.connect() as conn:
        raw = conn.execute(sa.text("select claims from records")).scalar_one()
    assert json.loads(raw) == {"total": "5.00"}


@pytest.mark.parametrize("url,expected", [
    ("postgresql://u:p@host/db?sslmode=require", "postgresql+psycopg://u:p@host/db?sslmode=require"),
    ("postgres://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
    ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
    ("postgresql+psycopg2://u:p@host/db", "postgresql+psycopg2://u:p@host/db"),
    ("sqlite:///data.db", "sqlite:///data.db"),
])
def test_a_plain_postgres_url_uses_the_psycopg_3_driver(url: str, expected: str) -> None:
    assert driver_url(url) == expected
