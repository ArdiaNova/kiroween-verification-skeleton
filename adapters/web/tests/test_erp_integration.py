"""End to end: approve receipts through the real pipeline routes, then read them on the dashboard."""
from __future__ import annotations

from decimal import Decimal

from adapters.web.tests.test_routes import ALICE_IP, BOB_IP, CLEAN_IDR, CLEAN_USD, browser, make_app
from apps.receipt_checker.schema import ReceiptClaims

EDITED_TOTAL = "101201"
LISTS = ["/api/erp/records", "/api/erp/products"]
EXPORTS = ["/api/erp/export/records.json", "/api/erp/export/records.csv",
           "/api/erp/export/products.json", "/api/erp/export/products.csv"]


def approve_sample(web, name: str, changes: dict | None = None) -> str:
    review = web.post(f"/receipt_checker/sample/{name}")
    assert review.status_code == 200
    review_id = review.json()["review_id"]
    if changes:
        assert web.post(f"/review/{review_id}/edit", json={"changes": changes}).status_code == 200
    approved = web.post(f"/review/{review_id}/approve")
    assert approved.status_code == 200
    return approved.json()["record_id"]


def test_approved_receipts_show_up_on_the_dashboard_and_nowhere_else() -> None:
    app = make_app(None)  # sample mode: the real pipeline routes with the bundled samples
    alice, bob = browser(app, ALICE_IP), browser(app, BOB_IP)
    idr_id = approve_sample(alice, "clean_idr", {"total": EDITED_TOTAL})
    usd_id = approve_sample(alice, "clean_usd")
    pending = alice.post("/receipt_checker/sample/clean_idr").json()["review_id"]  # never approved

    # records list matches what was approved
    body = alice.get("/api/erp/records").json()
    rows = {r["record_id"]: r for r in body["records"]}
    assert set(rows) == {idr_id, usd_id} and body["skipped"] == 0 and body["truncated"] is False
    idr = ReceiptClaims.model_validate_json(CLEAN_IDR)
    usd = ReceiptClaims.model_validate_json(CLEAN_USD)
    assert rows[idr_id]["total"] == EDITED_TOTAL and rows[idr_id]["currency"] == "IDR"
    assert rows[idr_id]["store"] == idr.store and rows[idr_id]["item_count"] == len(idr.items)
    assert rows[idr_id]["edits"] == 1 and rows[idr_id]["audit_entries"] == 2
    assert Decimal(rows[usd_id]["total"]) == usd.total and rows[usd_id]["edits"] == 0
    assert {t["currency"]: t["records"] for t in body["totals"]} == {"IDR": 1, "USD": 1}

    # audit view: extraction entry, then the edit with old and new values
    audit = alice.get(f"/api/erp/records/{idr_id}/audit")
    assert audit.status_code == 200
    entries = audit.json()["entries"]
    assert [e["kind"] for e in entries] == ["extraction", "edit"]
    edit = entries[1]
    assert edit["field_path"] == "total" and EDITED_TOTAL in edit["new_text"]
    assert str(idr.total) in edit["old_text"]

    # products match the approved items, per currency
    products = alice.get("/api/erp/products").json()["products"]
    assert len(products) == len(idr.items) + len(usd.items)
    assert {(p["currency"], p["purchases"]) for p in products} == {("IDR", 1), ("USD", 1)}
    assert {p["name"] for p in products} == {i.name for i in idr.items} | {i.name for i in usd.items}

    # the pending review is not on any route
    assert pending not in alice.get("/api/erp/records").text
    for path in LISTS + EXPORTS:
        assert pending not in alice.get(path).text

    # a second visitor sees nothing and cannot read Alice's audit
    for path in LISTS:
        other = bob.get(path).json()
        assert other["records" if path.endswith("records") else "products"] == []
    for path in EXPORTS:
        assert idr.store not in bob.get(path).text
    assert bob.get(f"/api/erp/records/{idr_id}/audit").status_code == 404
    assert bob.get(f"/api/erp/records/{usd_id}/audit").status_code == 404
