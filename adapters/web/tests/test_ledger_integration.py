"""End to end: approve receipts through the real pipeline routes, then read the ledger sheet."""
from __future__ import annotations

import csv
import io
from decimal import Decimal

from adapters.web.tests.test_erp_integration import approve_sample
from adapters.web.tests.test_routes import ALICE_IP, BOB_IP, CLEAN_IDR, CLEAN_USD, browser, make_app
from apps.receipt_checker.schema import ReceiptClaims

LEDGER = "/api/erp/ledger"


def ledger(web) -> dict:
    response = web.get(LEDGER)
    assert response.status_code == 200
    return response.json()


def test_pending_and_rejected_reviews_add_no_row() -> None:
    web = browser(make_app(None), ALICE_IP)
    assert ledger(web)["lines"] == []
    pending = web.post("/receipt_checker/sample/clean_usd").json()["review_id"]
    assert ledger(web)["lines"] == []
    assert web.post(f"/review/{pending}/edit", json={"changes": {"total": "1"}}).status_code == 200
    assert ledger(web)["lines"] == [] and ledger(web)["totals"] == []
    rejected = web.post("/receipt_checker/sample/clean_idr").json()["review_id"]
    assert web.post(f"/review/{rejected}/reject").status_code == 200
    body = ledger(web)
    assert body["lines"] == [] and body["totals"] == [] and body["products"] == []


def test_approved_receipts_become_rows_with_totals_and_an_edit_shows() -> None:
    web = browser(make_app(None), ALICE_IP)
    usd = ReceiptClaims.model_validate_json(CLEAN_USD)
    idr = ReceiptClaims.model_validate_json(CLEAN_IDR)
    new_name, new_line_total = "Edited Latte", "13.00"
    usd_id = approve_sample(web, "clean_usd", {"items.0.name": new_name, "items.0.line_total": new_line_total})
    idr_id = approve_sample(web, "clean_idr")

    body = ledger(web)
    lines = body["lines"]
    assert [l["row"] for l in lines] == list(range(1, len(usd.items) + len(idr.items) + 1))
    by_record = {rid: [l for l in lines if l["record_id"] == rid] for rid in (usd_id, idr_id)}
    assert len(by_record[usd_id]) == len(usd.items) and len(by_record[idr_id]) == len(idr.items)
    for rid, claims in ((usd_id, usd), (idr_id, idr)):
        rows = by_record[rid]
        assert {l["store"] for l in rows} == {claims.store} and {l["currency"] for l in rows} == {claims.currency}
        assert [l["first_of_receipt"] for l in rows] == [True] + [False] * (len(rows) - 1)
    assert by_record[usd_id][0]["name"] == new_name and by_record[usd_id][0]["line_total"] == new_line_total
    assert [l["name"] for l in by_record[idr_id]] == [i.name for i in idr.items]

    expected_usd = Decimal(new_line_total) + sum((i.line_total for i in usd.items[1:]), Decimal(0))
    expected_idr = sum((i.line_total for i in idr.items), Decimal(0))
    totals = {t["currency"]: t for t in body["totals"]}
    assert list(totals) == sorted(totals) == ["IDR", "USD"]
    assert Decimal(totals["USD"]["line_total"]) == expected_usd
    assert Decimal(totals["IDR"]["line_total"]) == expected_idr
    assert (totals["USD"]["receipts"], totals["USD"]["items"]) == (1, len(usd.items))
    assert (totals["IDR"]["receipts"], totals["IDR"]["items"]) == (1, len(idr.items))
    assert body["skipped"] == 0 and body["truncated"] is False


def test_a_second_visitor_sees_an_empty_ledger() -> None:
    app = make_app(None)
    alice, bob = browser(app, ALICE_IP), browser(app, BOB_IP)
    approve_sample(alice, "clean_usd")
    assert ledger(alice)["lines"]
    other = ledger(bob)
    assert other["lines"] == [] and other["totals"] == [] and other["products"] == []
    assert ReceiptClaims.model_validate_json(CLEAN_USD).store not in bob.get("/api/erp/export/ledger.csv").text


def test_csv_export_matches_json_and_other_routes_are_unchanged() -> None:
    web = browser(make_app(None), ALICE_IP)
    approve_sample(web, "clean_idr")
    before = {p: web.get(p).json() for p in ("/api/erp/records", "/api/erp/products")}
    body = ledger(web)

    assert web.get("/api/erp/records").json() == before["/api/erp/records"]
    assert web.get("/api/erp/products").json() == before["/api/erp/products"]
    assert body["products"] == before["/api/erp/products"]["products"]

    exported = web.get("/api/erp/export/ledger.csv")
    assert exported.status_code == 200
    table = list(csv.reader(io.StringIO(exported.text)))
    header, data = table[0], table[1:]
    assert len(data) == len(body["lines"])
    for cells, line in zip(data, body["lines"], strict=True):
        got = dict(zip(header, cells, strict=True))
        assert got["source"] == "real" and got["row"] == str(line["row"])
        assert got["record_id"] == line["record_id"] and got["store"] == line["store"]
        assert got["item"] == line["name"] and got["currency"] == line["currency"]
        for field in ("quantity", "unit_price", "line_total"):
            assert Decimal(got[field]) == Decimal(line[field])

    as_json = web.get("/api/erp/export/ledger.json")
    assert as_json.status_code == 200
    exported_lines = as_json.json()["lines"]
    assert [l["record_id"] for l in exported_lines] == [l["record_id"] for l in body["lines"]]
    assert [l["line_total"] for l in exported_lines] == [l["line_total"] for l in body["lines"]]
