"""Route tests for GET /api/erp/ledger and the ledger export."""
from __future__ import annotations

import csv
import io
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import adapters.web.erp as erp_module
from adapters.web.app import create_app
from adapters.web.tests.test_erp_routes import assert_private, claims_of, fresh, make_record, seeded
from adapters.web.tests.test_routes import ALICE_IP, BOB_IP, CLEAN_IDR, CLEAN_USD, NOW, browser
from apps.receipt_checker.erp.rows import DEMO_PACK, REAL_PACK
from apps.receipt_checker.tests.erp_strategies import records as record_strategy
from core.models import Record

PBT = settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
LEDGER = "/api/erp/ledger"


def test_an_empty_source_answers_200_with_empty_lists() -> None:
    _, _, app = fresh()
    for source in ("real", "demo"):
        response = browser(app).get(LEDGER, params={"source": source})
        assert response.status_code == 200
        assert response.json() == {"source": source, "lines": [], "totals": [], "products": [],
                                   "skipped": 0, "truncated": False}
        assert_private(response)


def test_the_default_source_is_real() -> None:
    _, _, app = seeded()
    assert browser(app).get(LEDGER).json()["source"] == "real"


def test_lines_are_numbered_ordered_and_totalled_per_currency() -> None:
    _, _, app = seeded()
    body = browser(app).get(LEDGER).json()
    items_idr = len(claims_of(CLEAN_IDR)["items"])
    items_usd = len(claims_of(CLEAN_USD)["items"])
    assert [line["row"] for line in body["lines"]] == list(range(1, items_idr + items_usd + 1))
    assert {line["record_id"] for line in body["lines"][:items_idr]} == {"r-idr"}
    assert {line["record_id"] for line in body["lines"][items_idr:]} == {"r-usd"}
    assert [line["first_of_receipt"] for line in body["lines"]].count(True) == 2
    assert [t["currency"] for t in body["totals"]] == ["IDR", "USD"]
    assert {t["currency"]: t["items"] for t in body["totals"]} == {"IDR": items_idr, "USD": items_usd}
    assert body["products"] and body["skipped"] == 0 and body["truncated"] is False


def test_the_ledger_products_equal_the_products_route() -> None:
    _, _, app = seeded()
    web = browser(app)
    assert web.get(LEDGER).json()["products"] == web.get("/api/erp/products").json()["products"]


def test_unknown_source_is_422_and_private() -> None:
    _, _, app = fresh()
    response = browser(app).get(LEDGER, params={"source": "other"})
    assert response.status_code == 422 and response.json()["message"] == "Unknown source."
    assert_private(response)


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_write_methods_answer_405(method: str) -> None:
    _, _, app = seeded()
    response = getattr(browser(app), method)(LEDGER)
    assert response.status_code == 405
    assert_private(response)


def test_broken_claims_are_skipped_and_counted() -> None:
    ctx, _, app = seeded()
    ctx.store.save(make_record("r-bad", ALICE_IP, {"store": 1}))
    body = browser(app).get(LEDGER).json()
    assert body["skipped"] == 1 and {line["record_id"] for line in body["lines"]} == {"r-idr", "r-usd"}


def test_truncated_is_true_over_the_record_limit() -> None:
    ctx, _, app = fresh()
    for i in range(3):
        ctx.store.save(make_record(f"r{i}", ALICE_IP, claims_of(CLEAN_IDR), days=i))
    with patch.object(erp_module, "ERP_RECORD_LIMIT", 2):
        body = browser(app).get(LEDGER).json()
    assert body["truncated"] is True and {line["record_id"] for line in body["lines"]} == {"r1", "r2"}


def test_the_ledger_is_absent_without_receipt_checker() -> None:
    app = create_app(None, enabled_packs=["repo_necromancer"], now=lambda: NOW)
    client = TestClient(app, client=(ALICE_IP, 50000))
    assert client.get(LEDGER).status_code == 404
    assert client.get("/api/erp/export/ledger.csv").status_code == 404


def test_owner_query_values_change_nothing() -> None:
    _, _, app = seeded()
    plain = browser(app, BOB_IP).get(LEDGER)
    other = browser(app, BOB_IP).get(LEDGER, params={"owner": ALICE_IP, "visitor": ALICE_IP})
    assert other.text == plain.text and "r-idr" not in plain.text


# ---- export ---------------------------------------------------------------------------

LEDGER_HEADER = ["source", "row", "record_id", "date", "date_estimated", "store", "item",
                 "quantity", "unit_price", "line_total", "currency"]


@pytest.mark.parametrize("fmt", ["csv", "json"])
@pytest.mark.parametrize("source", ["real", "demo"])
def test_the_ledger_export_has_a_fixed_filename_and_the_source(fmt: str, source: str) -> None:
    ctx, _, app = seeded()
    ctx.store.save(make_record("d1", ALICE_IP, claims_of(CLEAN_USD), pack=DEMO_PACK))
    response = browser(app).get(f"/api/erp/export/ledger.{fmt}", params={"source": source})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == f'attachment; filename="erp-ledger-{source}.{fmt}"'
    assert_private(response)
    if fmt == "csv":
        rows = list(csv.reader(io.StringIO(response.text)))
        assert rows[0] == LEDGER_HEADER and len(rows) > 1 and all(r[0] == source for r in rows[1:])
    else:
        assert json.loads(response.text)["source"] == source


def test_an_unknown_export_kind_is_still_404() -> None:
    _, _, app = seeded()
    for path in ("/api/erp/export/ledgers.csv", "/api/erp/export/ledger.xml"):
        response = browser(app).get(path)
        assert response.status_code == 404
        assert_private(response)


# ---- property -------------------------------------------------------------------------


def line_ids(response) -> set[str]:
    return {line["record_id"] for line in response.json()["lines"]}


@PBT
@given(
    mine=st.lists(record_strategy(owner=ALICE_IP, pack=REAL_PACK), max_size=3),
    mine_demo=st.lists(record_strategy(owner=ALICE_IP, pack=DEMO_PACK), max_size=3),
    theirs=st.lists(record_strategy(owner=BOB_IP, pack=REAL_PACK), max_size=3),
    theirs_demo=st.lists(record_strategy(owner=BOB_IP, pack=DEMO_PACK), max_size=3),
)
def test_property_7_the_ledger_shows_only_own_records_of_the_chosen_source(
    mine: list[Record], mine_demo: list[Record], theirs: list[Record], theirs_demo: list[Record]
) -> None:
    """Feature: ledger-sheet, Property 7: The ledger route shows only the visitor's own records of the chosen source."""
    ctx, _, app = fresh()
    saved = [*mine, *mine_demo, *theirs, *theirs_demo]
    for record in saved:
        ctx.store.save(record)
    expected = {
        (ALICE_IP, "real"): mine, (ALICE_IP, "demo"): mine_demo,
        (BOB_IP, "real"): theirs, (BOB_IP, "demo"): theirs_demo,
    }
    for (ip, source), own in expected.items():
        web = browser(app, ip)
        response = web.get(LEDGER, params={"source": source, "owner": "x"})
        assert line_ids(response) == {r.id for r in own}
        assert response.json()["skipped"] == 0
