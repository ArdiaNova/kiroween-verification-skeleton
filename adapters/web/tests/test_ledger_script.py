"""Run static/ledger.js in Node against a tiny fake DOM (see ledger_harness.js).

The answers the fake fetch gives are captured from the real GET /api/erp/ledger, so the script is
tested against the shapes the server really sends. Skipped when node is not installed.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import adapters.web.pages as pages
import core.pack as pack_module
from adapters.web.app import create_app
from adapters.web.tests.test_erp_page import NOW
from adapters.web.tests.test_erp_routes import claims_of, fresh, make_record, seeded
from adapters.web.tests.test_routes import ALICE_IP, CLEAN_USD, browser
from tests.fakes import FakeClock

HERE = Path(__file__).parent
STATIC = Path(pages.__file__).parent / "static"
NEEDS_NODE = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
NEW_ID = "r-new"
NEW_STORE = "Velmora Cafe"
LEDGER_ARGS = {"source": "real"}


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def new_claims(items: int | None) -> dict:
    claims = copy.deepcopy(claims_of(CLEAN_USD))
    claims["store"] = NEW_STORE
    if items is not None:
        claims["items"] = claims["items"][:items]
    return claims


def ledger_of(app) -> dict:
    response = browser(app).get("/api/erp/ledger", params=LEDGER_ARGS)
    assert response.status_code == 200, response.text
    return response.json()


def real_with_new(items: int | None) -> dict:
    ctx, _, app = seeded()
    ctx.store.save(make_record(NEW_ID, ALICE_IP, new_claims(items), days=2))
    return ledger_of(app)


@pytest.fixture(scope="module")
def fixtures():
    saved = dict(pack_module._registry)
    try:
        pack_module._registry.clear()
        _, _, empty_app = fresh()
        real_empty = ledger_of(empty_app)
        pack_module._registry.clear()
        _, _, app = seeded()
        real_two = ledger_of(app)
        three = real_with_new(None)
        one = real_with_new(1)
        client = TestClient(create_app(None, enabled_packs=["receipt_checker"], now=FakeClock(NOW)))
        seed = client.post("/api/erp/demo").json()
        demo = client.get("/api/erp/ledger", params={"source": "demo"}).json()
        yield {"real_empty": real_empty, "real_two": real_two, "real_three": three, "real_one_new": one,
               "demo": demo, "seed": seed, "new_id": NEW_ID, "new_store": NEW_STORE}
    finally:
        pack_module._registry.clear()
        pack_module._registry.update(saved)


@pytest.fixture(scope="module")
def report(fixtures, tmp_path_factory):
    path = tmp_path_factory.mktemp("ledger_harness") / "fixtures.json"
    path.write_text(json.dumps(fixtures), encoding="utf-8")
    result = subprocess.run(["node", str(HERE / "ledger_harness.js"), str(STATIC / "index.html"), str(STATIC / "ledger.js"), str(path)],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_the_harness_is_valid_javascript() -> None:
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    result = subprocess.run(["node", "--check", str(HERE / "ledger_harness.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@NEEDS_NODE
def test_no_scenario_crashed(report) -> None:
    crashed = {name: data["crashed"] for name, data in report.items() if isinstance(data, dict) and "crashed" in data}
    assert not crashed, crashed
    assert len(report) >= 11


@NEEDS_NODE
def test_the_first_load_draws_rows_totals_and_product_tables(report, fixtures) -> None:
    data = report["first_load_draws_rows_totals_and_products"]
    view = fixtures["real_two"]
    assert data["requests"] == ["GET /api/erp/ledger?source=real"]
    assert (data["sectionHidden"], data["emptyHidden"], data["scrollHidden"], data["bannerHidden"]) == (False, True, False, True)
    assert (data["demoButtonHidden"], data["sourceButtonHidden"]) == (True, True)
    assert data["exportHref"] == "/api/erp/export/ledger.csv?source=real"
    assert len(data["rows"]) == len(view["lines"])
    for shown, line in zip(data["rows"], view["lines"]):
        assert shown == [str(line["row"]), line["date"][:10], line["store"], line["name"], line["quantity"], line["unit_price"],
                         line["line_total"], line["currency"], "Audit" if line["first_of_receipt"] else ""]
    (totals,) = data["totals"]
    assert totals["headers"] == ["Currency", "Line total", "Receipts", "Items"]
    assert totals["rows"] == [[t["currency"], t["line_total"], str(t["receipts"]), str(t["items"])] for t in view["totals"]]
    assert [t["caption"] for t in data["products"]] == [f"Products in {c}" for c in sorted({p["currency"] for p in view["products"]})]
    shown_products = [row for table in data["products"] for row in table["rows"]]
    assert len(shown_products) == len(view["products"])
    assert not {"img", "script", "iframe", "style"} & set(data["tags"])


@NEEDS_NODE
def test_an_estimated_date_is_marked_est() -> None:
    assert 'line.date_estimated ? text + " est."' in (STATIC / "ledger.js").read_text(encoding="utf-8")


@NEEDS_NODE
def test_the_audit_link_is_only_on_first_rows(report, fixtures) -> None:
    links = report["first_load_draws_rows_totals_and_products"]["links"]
    lines = fixtures["real_two"]["lines"]
    for link, line in zip(links, lines):
        if line["first_of_receipt"]:
            assert link == {"text": "Audit", "href": f"/erp#source=real&record={line['record_id']}"}
        else:
            assert link is None
    assert sum(link is not None for link in links) == 2


@NEEDS_NODE
def test_an_empty_real_source_shows_the_empty_text_and_the_demo_button(report) -> None:
    data = report["an_empty_real_source_shows_the_empty_text_and_the_demo_button"]
    assert (data["emptyHidden"], data["scrollHidden"], data["demoButtonHidden"], data["sourceButtonHidden"]) == (False, True, False, True)
    assert data["rows"] == [] and data["totals"] == [] and data["products"] == [] and data["sectionHidden"] is False


@NEEDS_NODE
def test_load_demo_data_posts_once_switches_to_demo_and_show_my_receipts_switches_back(report, fixtures) -> None:
    data = report["load_demo_data_posts_once_and_switches_to_demo"]
    demo = data["demo"]
    assert demo["posts"] == ["POST /api/erp/demo"]
    assert demo["requests"] == ["GET /api/erp/ledger?source=real", "POST /api/erp/demo", "GET /api/erp/ledger?source=demo"]
    assert demo["rows"] == len(fixtures["demo"]["lines"]) > 0
    assert (demo["bannerHidden"], demo["sourceButtonHidden"], demo["demoButtonHidden"], demo["demoButtonDisabled"]) == (False, False, True, False)
    assert demo["exportHref"] == "/api/erp/export/ledger.csv?source=demo"
    back = data["back"]
    assert back["requests"][-1] == "GET /api/erp/ledger?source=real" and back["bannerHidden"] is True
    assert back["emptyHidden"] is False and back["exportHref"].endswith("source=real") and data["backRows"] == 0


@NEEDS_NODE
def test_an_approval_fetches_once_highlights_only_the_new_rows_scrolls_and_announces(report, fixtures) -> None:
    data = report["an_approval_fetches_once_highlights_scrolls_and_announces"]["first"]
    lines = fixtures["real_three"]["lines"]
    new_rows = [i for i, line in enumerate(lines) if line["record_id"] == NEW_ID]
    assert len(new_rows) > 1 and data["fetches"] == 1 and data["rows"] == len(lines)
    assert [m["index"] for m in data["marked"]] == new_rows
    assert all(m["cell"].endswith("New") for m in data["marked"])
    assert data["live"] == f"Added {len(new_rows)} rows from {NEW_STORE}"
    assert [s["row"] for s in data["scrolls"]] == [new_rows[0]] and data["scrolls"][0]["options"] == {"block": "nearest"}


@NEEDS_NODE
def test_the_next_redraw_clears_the_old_highlight(report) -> None:
    assert report["an_approval_fetches_once_highlights_scrolls_and_announces"]["afterNextRedraw"] == []


@NEEDS_NODE
def test_one_new_row_is_announced_in_the_singular(report) -> None:
    data = report["an_approval_of_one_item_says_row_in_the_singular"]
    assert data["live"] == f"Added 1 row from {NEW_STORE}" and data["marked"] == 1


@NEEDS_NODE
def test_events_for_other_packs_and_empty_events_cause_no_request_and_only_two_events_are_heard(report) -> None:
    data = report["events_for_other_packs_cause_no_request"]
    assert data["extra"] == 0 and data["live"] == ""
    assert data["listening"] == ["pack-selected", "receipt-approved"]


@NEEDS_NODE
def test_selecting_another_pack_hides_the_section_and_receipt_checker_shows_it_again(report) -> None:
    data = report["selecting_another_pack_hides_the_section_and_receipt_checker_shows_it"]
    assert data["away"] == {"hidden": True, "requests": 1}
    assert data["back"] == {"hidden": False, "requests": 2}


@NEEDS_NODE
def test_a_404_on_load_keeps_the_section_hidden_without_a_message(report) -> None:
    data = report["a_404_on_load_keeps_the_section_hidden"]
    assert data["sectionHidden"] is True and data["error"] is None and data["rows"] == [] and data["live"] == ""


@NEEDS_NODE
def test_a_failed_fetch_keeps_the_rows_and_shows_an_alert_that_the_next_load_clears(report, fixtures) -> None:
    data = report["a_failed_fetch_keeps_the_rows_and_shows_an_alert"]
    expected = {"text": "The ledger could not be refreshed.", "hidden": False, "role": "alert"}
    for name in ("network", "server"):
        assert data[name]["error"] == expected and data[name]["rows"] == data["rowsBefore"] == len(fixtures["real_two"]["lines"])
        assert data[name]["sectionHidden"] is False
    assert data["network"]["live"] == ""
    assert data["recovered"]["error"]["hidden"] is True and data["recovered"]["rows"] == len(fixtures["real_three"]["lines"])


@NEEDS_NODE
def test_skipped_and_truncated_are_reported_in_words(report) -> None:
    data = report["skipped_and_truncated_are_reported_in_words"]
    assert data["notes"] == ["2 records could not be read.", "Only the newest 500 receipts are shown."]
    assert data["single"] == ["1 record could not be read."]


@NEEDS_NODE
def test_hostile_text_stays_text_and_the_audit_link_encodes_the_id(report) -> None:
    data = report["hostile_text_stays_text_and_the_audit_link_uses_an_encoded_id"]
    assert data["rows"][2] == data["hostile"] and data["rows"][3] == "<script>alert(2)</script>"
    assert data["live"].endswith("from " + data["hostile"])
    assert data["product"] == data["hostile"] and data["currency"] == "<b>"
    assert data["links"][0] == {"text": "Audit", "href": "/erp#source=real&record=a%20b%26c%2F%23%3Cx%3E"}
    assert not {"img", "script", "iframe", "b", "style"} & set(data["tags"])
