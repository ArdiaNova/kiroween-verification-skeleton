"""Route tests for the read-only ERP dashboard API."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import adapters.web.erp as erp_module
from adapters.web.app import create_app
from apps.receipt_checker.erp.rows import DEMO_PACK, REAL_PACK
from apps.receipt_checker.schema import ReceiptClaims
from apps.receipt_checker.tests.erp_strategies import records as record_strategy
from adapters.web.tests.test_routes import ALICE_IP, BOB_IP, CLEAN_IDR, CLEAN_USD, NOW, browser, build_ctx, count, make_app
from core.models import AuditEntry, Record
from core.storage.sqlalchemy_store import records as records_table, request_log, reviews

PBT = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
READ_ROUTES = ["/api/erp/records", "/api/erp/products", "/api/erp/export/records.json",
               "/api/erp/export/records.csv", "/api/erp/export/products.json", "/api/erp/export/products.csv"]


def claims_of(sample: str) -> dict:
    return ReceiptClaims.model_validate_json(sample).model_dump(mode="json")


def make_record(rid: str, owner: str, claims: dict, *, pack: str = REAL_PACK, days: int = 0,
                edits: int = 0) -> Record:
    at = NOW + timedelta(days=days)
    audit = [AuditEntry(at=at, kind="extraction", field_path="", old=None, new=claims)]
    audit += [AuditEntry(at=at + timedelta(minutes=i + 1), kind="edit", field_path="total", old="1", new="2")
              for i in range(edits)]
    return Record(id=rid, pack=pack, owner=owner, claims=claims, findings=[], model="fake-1",
                  prompt_version="v1", approved_at=at, audit=audit)


def fresh():
    ctx, client = build_ctx()
    return ctx, client, make_app(ctx)


def seeded():
    """An app where Alice has one IDR and one USD record (the IDR one has an edit)."""
    ctx, client, app = fresh()
    ctx.store.save(make_record("r-idr", ALICE_IP, claims_of(CLEAN_IDR), edits=1))
    ctx.store.save(make_record("r-usd", ALICE_IP, claims_of(CLEAN_USD), days=1))
    return ctx, client, app


def assert_private(response) -> None:
    assert response.headers["cache-control"] == "no-store"
    assert "default-src" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


# ---- records and products --------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/erp/records", "/api/erp/products"])
@pytest.mark.parametrize("source", ["real", "demo"])
def test_an_empty_source_answers_200_with_empty_lists(path: str, source: str) -> None:
    _, _, app = fresh()
    response = browser(app).get(path, params={"source": source})
    body = response.json()
    assert response.status_code == 200 and body["source"] == source
    assert body["skipped"] == 0 and body["truncated"] is False
    assert body["records" if path.endswith("records") else "products"] == []
    assert_private(response)


def test_the_records_list_has_the_fields_and_per_currency_totals() -> None:
    _, _, app = seeded()
    body = browser(app).get("/api/erp/records").json()
    assert [r["record_id"] for r in body["records"]] == ["r-usd", "r-idr"]  # newest approval first
    idr = next(r for r in body["records"] if r["record_id"] == "r-idr")
    assert idr["currency"] == "IDR" and idr["total"] == "101200" and idr["item_count"] == len(claims_of(CLEAN_IDR)["items"])
    assert idr["audit_entries"] == 2 and idr["edits"] == 1 and "store" in idr and "approved_at" in idr
    totals = {t["currency"]: t for t in body["totals"]}
    assert set(totals) == {"IDR", "USD"} and all(t["records"] == 1 for t in totals.values())
    assert totals["IDR"]["total"] == "101200"


def test_the_products_list_groups_per_currency() -> None:
    _, _, app = seeded()
    products = browser(app).get("/api/erp/products").json()["products"]
    assert {p["currency"] for p in products} == {"IDR", "USD"}
    assert all(p["purchases"] == 1 and Decimal(p["average_price"]) == Decimal(p["last_price"]) for p in products)


def test_unknown_source_is_422_and_private() -> None:
    _, _, app = fresh()
    response = browser(app).get("/api/erp/records", params={"source": "other"})
    assert response.status_code == 422 and response.json()["message"] == "Unknown source."
    assert_private(response)


def test_broken_claims_are_skipped_and_counted() -> None:
    ctx, _, app = seeded()
    ctx.store.save(make_record("r-bad", ALICE_IP, {"store": 1}))
    body = browser(app).get("/api/erp/records").json()
    assert body["skipped"] == 1 and len(body["records"]) == 2


def test_truncated_is_true_over_the_record_limit() -> None:
    ctx, _, app = fresh()
    for i in range(3):
        ctx.store.save(make_record(f"r{i}", ALICE_IP, claims_of(CLEAN_IDR), days=i))
    with patch.object(erp_module, "ERP_RECORD_LIMIT", 2):
        body = browser(app).get("/api/erp/records").json()
    assert body["truncated"] is True and [r["record_id"] for r in body["records"]] == ["r2", "r1"]


# ---- movement -------------------------------------------------------------------------


def test_movement_of_a_known_product_returns_points_and_a_chart() -> None:
    _, _, app = seeded()
    name = claims_of(CLEAN_IDR)["items"][0]["name"]
    response = browser(app).get("/api/erp/movement", params={"name": name.upper(), "currency": "IDR"})
    body = response.json()
    assert response.status_code == 200 and len(body["points"]) == 1 and body["chart"]["points"]
    assert {"when", "quantity", "unit_price", "store", "record_id"} <= set(body["points"][0])
    assert_private(response)


def test_movement_of_an_unknown_product_is_404() -> None:
    _, _, app = seeded()
    response = browser(app).get("/api/erp/movement", params={"name": "nothing here", "currency": "IDR"})
    assert response.status_code == 404 and response.json()["message"] == "Product not found."
    assert_private(response)


@pytest.mark.parametrize("params", [
    {"name": "x", "currency": "EUR"}, {"name": "x", "currency": ""}, {"name": "", "currency": "IDR"},
    {"name": "   ", "currency": "IDR"}, {"name": "x" * 201, "currency": "IDR"}, {},
])
def test_movement_validates_name_and_currency(params: dict) -> None:
    _, _, app = seeded()
    response = browser(app).get("/api/erp/movement", params=params)
    assert response.status_code == 422
    assert_private(response)


# ---- audit ----------------------------------------------------------------------------


def test_the_audit_of_an_own_record() -> None:
    _, _, app = seeded()
    response = browser(app).get("/api/erp/records/r-idr/audit")
    body = response.json()
    assert response.status_code == 200 and body["record_id"] == "r-idr"
    assert [e["kind"] for e in body["entries"]] == ["extraction", "edit"]
    assert body["model"] == "fake-1" and body["prompt_version"] == "v1" and body["final"]["total"] == "101200"
    assert_private(response)


def test_missing_foreign_and_other_source_ids_answer_the_same_404() -> None:
    _, _, app = seeded()
    answers = [
        browser(app).get("/api/erp/records/nope/audit"),
        browser(app, BOB_IP).get("/api/erp/records/r-idr/audit"),
        browser(app).get("/api/erp/records/r-idr/audit", params={"source": "demo"}),
    ]
    assert {(a.status_code, json.dumps(a.json())) for a in answers} == {
        (404, json.dumps({"stage": "erp", "message": "Record not found."}))}
    assert all(a.headers["cache-control"] == "no-store" for a in answers)


# ---- exports --------------------------------------------------------------------------


RECORDS_HEADER = ["source", "record_id", "store", "date", "currency", "total", "item_count",
                  "audit_entries", "edits", "approved_at"]
PRODUCTS_HEADER = ["source", "name", "currency", "average_price", "last_price", "total_quantity",
                   "purchases", "last_purchased"]


@pytest.mark.parametrize("kind", ["records", "products"])
@pytest.mark.parametrize("fmt", ["json", "csv"])
@pytest.mark.parametrize("source", ["real", "demo"])
def test_exports_have_filename_type_and_source(kind: str, fmt: str, source: str) -> None:
    ctx, _, app = seeded()
    ctx.store.save(make_record("d1", ALICE_IP, claims_of(CLEAN_USD), pack=DEMO_PACK))
    response = browser(app).get(f"/api/erp/export/{kind}.{fmt}", params={"source": source})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == f'attachment; filename="erp-{kind}-{source}.{fmt}"'
    assert response.headers["content-type"].startswith("application/json" if fmt == "json" else "text/csv")
    assert_private(response)
    if fmt == "json":
        assert json.loads(response.text)["source"] == source
    else:
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0] == (RECORDS_HEADER if kind == "records" else PRODUCTS_HEADER)
        assert len(rows) > 1 and all(r[0] == source for r in rows[1:])
        assert len(rows) - 1 == (2 if source == "real" else 1) or kind == "products"


@pytest.mark.parametrize("path", ["/api/erp/export/other.json", "/api/erp/export/records.xml",
                                  "/api/erp/export/records.", "/api/erp/nothing", "/api/erp/records/x/y/z"])
def test_unknown_export_or_path_is_404(path: str) -> None:
    _, _, app = seeded()
    response = browser(app).get(path)
    assert response.status_code == 404
    assert_private(response)


# ---- read-only behavior, headers, wiring ----------------------------------------------


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
@pytest.mark.parametrize("path", ["/api/erp/records", "/api/erp/records/r-idr/audit", "/api/erp/demo", "/api/erp/x"])
def test_write_methods_answer_405(method: str, path: str) -> None:
    ctx, _, app = seeded()
    before = count(ctx, records_table)
    response = getattr(browser(app), method)(path)
    assert response.status_code == 405
    assert_private(response)
    assert count(ctx, records_table) == before


def test_the_only_non_get_api_route_is_post_demo() -> None:
    _, _, app = fresh()
    writes = {(m, r.path) for r in app.routes if r.path.startswith("/api/erp") and r.path != "/api/erp/{rest:path}"
              for m in getattr(r, "methods", set()) if m not in ("GET", "HEAD")}
    assert writes == {("POST", "/api/erp/demo")}


def test_post_to_a_read_route_is_405() -> None:
    _, _, app = fresh()
    assert browser(app).post("/api/erp/records").status_code == 405


@pytest.mark.parametrize("path", ["/erp", "/static/erp.js", "/static/erp.css"] + READ_ROUTES)
def test_routes_are_absent_without_receipt_checker(path: str) -> None:
    app = create_app(None, enabled_packs=["repo_necromancer"], now=lambda: NOW)
    client = TestClient(app, client=(ALICE_IP, 50000))
    assert client.get(path).status_code == 404
    assert client.post("/api/erp/demo").status_code == 404


def test_the_page_routes_work_when_enabled() -> None:
    _, _, app = fresh()
    for path in ("/erp", "/static/erp.js", "/static/erp.css"):
        assert browser(app).get(path).status_code == 200
    assert browser(app).get("/receipt_checker/samples").status_code == 200


@pytest.mark.parametrize("path", READ_ROUTES)
def test_owner_and_visitor_query_values_change_nothing(path: str) -> None:
    _, _, app = seeded()
    plain = browser(app, BOB_IP).get(path)
    for extra in ({"owner": ALICE_IP}, {"visitor": ALICE_IP, "owner": ALICE_IP}):
        assert browser(app, BOB_IP).get(path, params=extra).text == plain.text
    assert browser(app, BOB_IP).get(path).status_code == 200
    assert "r-idr" not in plain.text and "101200" not in plain.text


def test_owner_values_in_the_body_are_ignored() -> None:
    ctx, _, app = fresh()
    response = browser(app, BOB_IP).post("/api/erp/demo", json={"owner": ALICE_IP, "visitor": ALICE_IP})
    assert response.status_code == 200
    assert ctx.store.list(DEMO_PACK, ALICE_IP, 100) == [] and len(ctx.store.list(DEMO_PACK, BOB_IP, 100)) == 10


# ---- demo seed ------------------------------------------------------------------------


def test_the_demo_seed_adds_ten_then_zero_and_leaves_real_empty() -> None:
    ctx, client, app = fresh()
    web = browser(app)
    first = web.post("/api/erp/demo")
    second = web.post("/api/erp/demo")
    assert first.json() == {"source": "demo", "added": 10, "total": 10}
    assert second.json() == {"source": "demo", "added": 0, "total": 10}
    assert_private(first)
    assert web.get("/api/erp/records", params={"source": "real"}).json()["records"] == []
    assert len(web.get("/api/erp/records", params={"source": "demo"}).json()["records"]) == 10
    assert browser(app, BOB_IP).get("/api/erp/records", params={"source": "demo"}).json()["records"] == []
    assert {r.pack for r in ctx.store.list(DEMO_PACK, ALICE_IP, 100)} == {DEMO_PACK}


def test_the_demo_seed_uses_no_model_limiter_or_review() -> None:
    ctx, client, app = fresh()
    browser(app).post("/api/erp/demo")
    assert client.calls == []
    assert (count(ctx, request_log), count(ctx, reviews)) == (0, 0)


# ---- properties -----------------------------------------------------------------------


def ids(response) -> set[str]:
    return {r["record_id"] for r in response.json()["records"]}


@PBT
@given(alice=st.lists(record_strategy(owner=ALICE_IP), max_size=4),
       bob=st.lists(record_strategy(owner=BOB_IP), max_size=4))
def test_property_1_owner_isolation_on_every_route(alice: list[Record], bob: list[Record]) -> None:
    """Feature: erp-dashboard, Property 1: Owner isolation on every route."""
    ctx, _, app = fresh()
    for record in [*alice, *bob]:
        ctx.store.save(record)
    mine = {ALICE_IP: alice, BOB_IP: bob}
    for ip, own in mine.items():
        other = mine[BOB_IP if ip == ALICE_IP else ALICE_IP]
        web = browser(app, ip)
        assert ids(web.get("/api/erp/records", params={"owner": "x", "visitor": "x"})) == {r.id for r in own}
        for path in READ_ROUTES:
            text = web.get(path, params={"owner": ip}).text
            assert not any(r.id in text for r in other)
        for record in own:
            assert web.get(f"/api/erp/records/{record.id}/audit").status_code == 200
        for record in other:
            assert web.get(f"/api/erp/records/{record.id}/audit").status_code == 404


@PBT
@given(real=st.lists(record_strategy(owner=ALICE_IP, pack=REAL_PACK), max_size=3),
       demo=st.lists(record_strategy(owner=ALICE_IP, pack=DEMO_PACK), max_size=3))
def test_property_2_source_separation(real: list[Record], demo: list[Record]) -> None:
    """Feature: erp-dashboard, Property 2: Source separation."""
    ctx, _, app = fresh()
    for record in [*real, *demo]:
        ctx.store.save(record)
    web = browser(app)
    assert ids(web.get("/api/erp/records", params={"source": "real"})) == {r.id for r in real}
    assert ids(web.get("/api/erp/records", params={"source": "demo"})) == {r.id for r in demo}
    web.post("/api/erp/demo")
    assert {r.id for r in ctx.store.list(REAL_PACK, ALICE_IP, 100)} == {r.id for r in real}


@PBT
@given(record=record_strategy(owner=ALICE_IP), missing=st.text(min_size=1, max_size=20,
       alphabet=st.characters(whitelist_categories=("Ll", "Nd"))))
def test_property_11_foreign_and_missing_audit_ids_look_the_same(record: Record, missing: str) -> None:
    """Feature: erp-dashboard, Property 11: Foreign and missing audit ids are indistinguishable."""
    ctx, _, app = fresh()
    ctx.store.save(record)
    answers = [
        browser(app).get(f"/api/erp/records/zz-{missing}/audit"),
        browser(app, BOB_IP).get(f"/api/erp/records/{record.id}/audit"),
        browser(app).get(f"/api/erp/records/{record.id}/audit", params={"source": "demo"}),
    ]
    assert {(a.status_code, a.text) for a in answers} == {(404, answers[0].text)}
    assert answers[0].json()["message"] == "Record not found."


@PBT
@given(last_octet=st.integers(1, 250), calls=st.integers(1, 3))
def test_property_17_demo_seed_is_idempotent(last_octet: int, calls: int) -> None:
    """Feature: erp-dashboard, Property 17: Demo seed is idempotent."""
    ctx, _, app = fresh()
    web = browser(app, f"10.1.0.{last_octet}")
    added = [web.post("/api/erp/demo").json()["added"] for _ in range(calls)]
    assert added == [10] + [0] * (calls - 1)
    stored = ctx.store.list(DEMO_PACK, f"10.1.0.{last_octet}", 100)
    assert len(stored) == 10 and count(ctx, records_table) == 10
