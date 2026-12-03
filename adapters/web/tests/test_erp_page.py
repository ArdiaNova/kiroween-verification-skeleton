"""Tests for the ERP dashboard page: static checks on erp.html, erp.js and erp.css, the way the
files are served, and a run of erp.js in Node against a tiny fake DOM (see erp_harness.js).

The answers the fake fetch gives are captured from the real API, so the page is tested against
the shapes the server really sends. The harness part is skipped when node is not installed.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import adapters.web.pages as pages
import core.pack as pack_module
from adapters.web.app import create_app
from adapters.web.tests.test_page import Page
from tests.fakes import FakeClock

HERE = Path(__file__).parent
STATIC = Path(pages.__file__).parent / "static"
HTML = (STATIC / "erp.html").read_text(encoding="utf-8")
JS = (STATIC / "erp.js").read_text(encoding="utf-8")
CSS = (STATIC / "erp.css").read_text(encoding="utf-8")
BASE_CSS = (STATIC / "style.css").read_text(encoding="utf-8")
INDEX_HTML = (STATIC / "index.html").read_text(encoding="utf-8")
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
NEEDS_NODE = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

PAGE = Page()
PAGE.feed(HTML)
IDS = [e["attrs"]["id"] for e in PAGE.elements if "id" in e["attrs"]]


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


@pytest.fixture
def web() -> TestClient:
    return TestClient(create_app(None, enabled_packs=["receipt_checker"], now=FakeClock(NOW)), raise_server_exceptions=False)


# ---- the files are served --------------------------------------------------------------------------


@pytest.mark.parametrize("path,content_type,text", [
    ("/erp", "text/html; charset=utf-8", HTML),
    ("/static/erp.js", "text/javascript; charset=utf-8", JS),
    ("/static/erp.css", "text/css; charset=utf-8", CSS),
])
def test_each_page_file_is_served_with_the_strict_headers(web: TestClient, path: str, content_type: str, text: str) -> None:
    response = web.get(path)
    assert (response.status_code, response.headers["content-type"], response.text) == (200, content_type, text)
    assert response.headers["content-security-policy"] == pages.CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["referrer-policy"] == "no-referrer"


def test_the_receipt_checker_page_links_to_the_dashboard() -> None:
    index = Page()
    index.feed(INDEX_HTML)
    links = [e for e in index.find("a") if e["attrs"].get("href") == "/erp"]
    assert links and "button" not in links[0]["above"] and "form" not in links[0]["above"]
    assert "See what your system receives" in links[0]["text"]


# ---- what the page contains --------------------------------------------------------------------------


def test_the_main_heading_is_what_your_system_receives_and_the_page_says_it_is_not_an_erp() -> None:
    (heading,) = PAGE.find("h1")
    assert heading["text"].strip() == "What your system receives"
    assert PAGE.find("title")[0]["text"] == "What your system receives"
    intro = " ".join(PAGE.by_id("page-intro")["text"].split())
    assert "read-only" in intro and "not a real ERP" in intro


def test_there_is_a_link_back_to_the_receipt_checker_and_a_viewport_meta_tag() -> None:
    assert PAGE.by_id("back-link")["attrs"]["href"] == "/"
    assert PAGE.find("meta", name="viewport")[0]["attrs"]["content"] == "width=device-width, initial-scale=1"
    assert '<html lang="en" data-theme="halloween">' in HTML


def test_the_page_loads_the_shared_style_sheet_before_its_own_and_one_deferred_script() -> None:
    hrefs = [e["attrs"]["href"] for e in PAGE.find("link") if e["attrs"].get("rel") == "stylesheet"]
    assert hrefs == ["/static/style.css", "/static/erp.css"]
    assert [e["attrs"]["href"] for e in PAGE.find("link") if e["attrs"].get("rel") == "icon"] == ["/static/mascot/idle.svg"]
    scripts = PAGE.find("script")
    assert [s["attrs"]["src"] for s in scripts] == ["/static/erp.js"] and "defer" in scripts[0]["attrs"]


def test_there_is_no_inline_script_no_inline_style_no_event_attribute_and_nothing_external() -> None:
    for script in PAGE.find("script"):
        assert script["text"].strip() == ""
    for element in PAGE.elements:
        assert "style" not in element["attrs"], element
        assert not [name for name in element["attrs"] if name.startswith("on")], element
        for name in ("src", "href", "action"):
            if name in element["attrs"]:
                assert element["attrs"][name].startswith("/") and not element["attrs"][name].startswith("//"), element
    assert not re.search(r"<style|https?://", re.sub(r'<meta property="og:image" content="https://kiroween-verification-skeleton-tau\.vercel\.app/static/og\.png">', "", HTML))  # the preview image tag is never loaded by the page
    assert PAGE.find("noscript")


def test_every_id_is_unique_and_every_id_the_script_looks_up_exists_on_the_page() -> None:
    assert len(IDS) == len(set(IDS))
    looked_up = set(re.findall(r'\$\("([\w-]+)"\)', JS)) | set(re.findall(r'"(export-[\w-]+)"', JS)) | set(re.findall(r'focusHeading\("([\w-]+)"\)', JS))
    assert looked_up and looked_up <= set(IDS), looked_up - set(IDS)


def test_every_control_on_the_page_is_wired_by_the_script() -> None:
    wired = set(re.findall(r'\$\("([\w-]+)"\)\.addEventListener', JS))
    assert {e["attrs"]["id"] for e in PAGE.find("button")} <= wired
    assert 'input[name="source"]' in JS and "addEventListener(\"change\"" in JS


def test_there_is_no_control_that_edits_saves_approves_or_deletes_a_record() -> None:
    assert not PAGE.find("form") and not PAGE.find("textarea") and not PAGE.find("select")
    assert {(e["attrs"]["type"], e["attrs"]["name"]) for e in PAGE.find("input")} == {("radio", "source")}
    for button in PAGE.find("button"):
        assert not re.search(r"edit|delete|remove|save|approve|reject|update", button["text"], re.I), button
    assert not re.search(r'method:\s*"(PUT|PATCH|DELETE)"', JS)
    assert re.findall(r'method:\s*"(\w+)"', JS) == ["POST"] and '"/api/erp/demo"' in JS


def test_every_table_has_a_caption_and_scoped_headers_and_sits_in_a_focusable_scroll_container() -> None:
    elements = PAGE.elements
    tables = [i for i, e in enumerate(elements) if e["tag"] == "table"]
    assert len(tables) == 4
    for i in tables:
        assert elements[i + 1]["tag"] == "caption" and elements[i + 1]["text"].strip()
        wrapper = elements[i - 1]
        assert wrapper["tag"] == "div" and wrapper["attrs"]["class"] == "table-scroll"
        assert wrapper["attrs"]["tabindex"] == "0" and wrapper["attrs"]["role"] == "region" and wrapper["attrs"]["aria-label"]
    headers = PAGE.find("th")
    assert headers and all(th["attrs"].get("scope") == "col" for th in headers)


def test_the_demo_banner_the_live_region_and_the_focusable_headings_are_there() -> None:
    assert PAGE.by_id("demo-banner")["attrs"]["role"] == "note" and "hidden" in PAGE.by_id("demo-banner")["attrs"]
    notice = PAGE.by_id("notice")
    assert notice["attrs"]["role"] == "status" and notice["attrs"]["aria-live"] == "polite" and "hidden" in notice["attrs"]
    for heading in ("movement-heading", "audit-heading", "records-heading", "products-heading"):
        assert PAGE.by_id(heading)["tag"] == "h2" and PAGE.by_id(heading)["attrs"]["tabindex"] == "-1"
    for section in ("movement-section", "audit-section"):
        assert "hidden" in PAGE.by_id(section)["attrs"]  # shown only after the visitor chooses a product or a receipt
    assert PAGE.by_id("theme-button")["attrs"]["aria-pressed"] == "true"  # Halloween is the default


def test_the_radio_choices_are_labelled_and_the_real_source_is_the_default() -> None:
    radios = PAGE.find("input", type="radio", name="source")
    assert [r["attrs"]["value"] for r in radios] == ["real", "demo"] and ["checked" in r["attrs"] for r in radios] == [True, False]
    assert PAGE.find("legend") and all("label" in r["above"] for r in radios)


def test_the_export_links_are_downloads_and_the_script_sets_all_four() -> None:
    links = [PAGE.by_id(i) for i in IDS if i.startswith(("export-records", "export-products"))]
    assert len(links) == 4 and all("download" in e["attrs"] for e in links)
    for name in ("records.json", "records.csv", "products.json", "products.csv"):
        assert f'"{name}"' in JS


# ---- the script, statically -------------------------------------------------------------------------


@pytest.mark.parametrize("danger", [r"\.innerHTML", r"\.outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\(", r"new Function",
                                    r"\.style\b", r"setAttribute\(\s*[\"']style", r"localStorage", r"sessionStorage", r"document\.cookie",
                                    r"https?://(?!www\.w3\.org/2000/svg)", r"createContextualFragment", r"DOMParser", r"\.srcdoc"])
def test_the_script_never_builds_html_runs_text_as_code_or_styles_by_attribute(danger: str) -> None:
    assert not re.search(danger, JS)


def test_the_chart_is_drawn_with_createelementns_classes_role_img_and_a_label() -> None:
    assert "createElementNS" in JS and 'role: "img"' in JS and '"aria-label"' in JS
    assert not re.search(r"\b(Chart|d3|plotly|canvas)\b\(", JS) and "<canvas" not in HTML
    for name in (".chart-line", ".chart-dot", ".chart-axis", ".chart-label", ".chart"):
        assert name in CSS


@NEEDS_NODE
def test_the_script_and_the_harness_are_valid_javascript() -> None:
    for path in (STATIC / "erp.js", HERE / "erp_harness.js"):
        result = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr


# ---- the style sheet ---------------------------------------------------------------------------------------

COLOR_PROPERTIES = {"color", "background", "background-color", "fill", "stroke", "border", "border-color", "border-left-color", "border-left",
                    "border-top", "border-bottom", "outline", "outline-color"}


def declarations() -> list[tuple[str, str]]:
    body = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    return [(name.strip(), value.strip()) for name, value in re.findall(r"([\w-]+)\s*:\s*([^;{}]+);", body)]


def test_the_style_sheet_uses_only_the_existing_color_variables() -> None:
    defined = set(re.findall(r"(--[\w-]+):", BASE_CSS))
    used = set(re.findall(r"var\((--[\w-]+)\)", CSS))
    assert used and used <= defined, used - defined
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", CSS)
    for name, value in declarations():
        if name in COLOR_PROPERTIES:
            assert "var(--" in value or value == "none", (name, value)


def test_the_style_sheet_loads_nothing_from_outside_and_defines_no_theme_variables() -> None:
    assert not re.search(r"@import|url\(|https?://|expression\(|behavior:", CSS)
    assert not re.search(r"^\s*--[\w-]+\s*:", CSS, re.M) and "data-theme" not in CSS


def test_tables_scroll_sideways_and_controls_meet_the_touch_target() -> None:
    assert re.search(r"\.table-scroll\s*\{[^}]*overflow-x:\s*auto", CSS) and re.search(r"\.table-scroll:focus-visible", CSS)
    assert re.search(r"button[^{]*\{[^}]*min-height:\s*var\(--touch-target\)", CSS)
    assert re.search(r"a\.button-link\s*\{[^}]*min-height:\s*var\(--touch-target\)", CSS)
    queries = re.findall(r"@media\s*([^{]+)\{", CSS)
    assert all(q.strip().startswith("(min-width:") for q in queries)  # mobile first


def test_long_audit_values_wrap_and_scroll_inside_a_value_box() -> None:
    rule = re.search(r"\.value-box\s*\{([^}]*)\}", CSS)
    assert rule, "erp.css has no .value-box rule"
    declarations = re.sub(r"\s+", "", rule.group(1))
    for expected in ("white-space:pre-wrap", "overflow-wrap:anywhere", "max-height:10rem", "overflow:auto", "max-width:"):
        assert expected in declarations, expected
    assert re.search(r"\.value-box[^{]*\{", CSS) and not re.search(r"\.value-box[^{]*\{[^}]*white-space:\s*nowrap", CSS)
    # time, kind and field cells keep the table-wide nowrap
    assert re.search(r"th,\s*td\s*\{[^}]*white-space:\s*nowrap", CSS)
    # the desktop rule must not let the box run past the page
    assert "overflow-x: visible" in CSS and "min(" in rule.group(1)


def test_the_script_puts_the_old_and_new_audit_values_in_a_value_box() -> None:
    assert re.search(r'el\(\s*"div"\s*,\s*text\s*,\s*"value-box"\s*\)', JS)
    body = JS[JS.index("function renderAuditEntries"):]
    body = body[:body.index("\n  }\n")]
    assert body.count("valueCell(row,") == 2 and body.count("cell(row,") == 3


def test_the_demo_banner_does_not_rely_on_color_alone() -> None:
    assert re.search(r"\.demo-banner\s*\{[^}]*border:\s*2px dashed", CSS)
    assert "Demo data" in PAGE.by_id("demo-banner")["text"]


# ---- the script, running ------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def captured():
    """Real answers from the real API, keyed the way the harness looks them up."""
    saved = dict(pack_module._registry)
    try:
        client = TestClient(create_app(None, enabled_packs=["receipt_checker"], now=FakeClock(NOW)))
        answers: dict[str, dict] = {}

        def get(path: str, source: str, **params: str) -> dict:
            response = client.get(path, params={"source": source, **params})
            assert response.status_code == 200, response.text
            answers[f"GET {path} {source}"] = {"status": 200, "body": response.json()}
            return response.json()

        get("/api/erp/records", "real")
        get("/api/erp/products", "real")
        seed = client.post("/api/erp/demo").json()
        answers["POST /api/erp/demo "] = {"status": 200, "body": seed}
        records = get("/api/erp/records", "demo")["records"]
        products = get("/api/erp/products", "demo")["products"]
        product = max((p for p in products if p["currency"] == "IDR"), key=lambda p: p["purchases"])
        get("/api/erp/movement", "demo", name=product["name"], currency=product["currency"])
        for record in records:
            get(f"/api/erp/records/{record['record_id']}/audit", "demo")
        edited = next(r for r in records if r["edits"] > 0)
        yield {"responses": answers, "product": product, "audit_record_id": edited["record_id"], "seed": seed}
    finally:
        pack_module._registry.clear()
        pack_module._registry.update(saved)


@pytest.fixture(scope="module")
def report(captured, tmp_path_factory):
    path = tmp_path_factory.mktemp("erp_harness") / "fixtures.json"
    path.write_text(json.dumps({k: captured[k] for k in ("responses", "product", "audit_record_id")}), encoding="utf-8")
    result = subprocess.run(["node", str(HERE / "erp_harness.js"), str(STATIC / "erp.html"), str(STATIC / "erp.js"), str(path)],
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def body(captured, key: str) -> dict:
    return captured["responses"][key]["body"]


@NEEDS_NODE
def test_no_scenario_crashed(report) -> None:
    crashed = {name: data["crashed"] for name, data in report.items() if "crashed" in data}
    assert not crashed, crashed
    assert len(report) >= 11


@NEEDS_NODE
def test_the_real_source_starts_empty_explains_how_records_arrive_and_offers_the_demo(report) -> None:
    data = report["real_source_is_empty"]
    assert data["requests"] == ["GET /api/erp/records?source=real", "GET /api/erp/products?source=real"]
    assert data["recordRows"] == [] and data["productRows"] == [] and data["totals"] == []
    assert (data["emptyHidden"], data["bannerHidden"], data["checked"]) == (False, True, ["real"])
    assert "Approving a receipt" in PAGE.by_id("empty-state")["text"]
    assert PAGE.by_id("empty-demo-button")["text"] == "View demo data" and PAGE.by_id("demo-button")["text"] == "Load demo data"
    assert data["notice"] == "Loaded 0 receipt(s) and 0 product(s)." and (data["noticeHidden"], data["noticeRole"]) == (False, "status")
    assert data["dataMessageHidden"] is True
    assert data["links"] == {f"export-{k}-{f}": f"/api/erp/export/{k}.{f}?source=real" for k in ("records", "products") for f in ("json", "csv")}


@NEEDS_NODE
def test_loading_the_demo_posts_once_switches_source_and_shows_the_banner_and_both_currencies(report, captured) -> None:
    data = report["the_demo_button_loads_and_shows_demo_data"]
    records, products = body(captured, "GET /api/erp/records demo"), body(captured, "GET /api/erp/products demo")
    assert data["posts"] == ["/api/erp/demo"] and data["checked"] == ["demo"]
    assert (data["bannerHidden"], data["emptyHidden"]) == (False, True)
    assert data["notice"] == f"Demo data ready: {captured['seed']['added']} added, {captured['seed']['total']} in total."
    assert len(data["recordRows"]) == len(records["records"]) == 10 and len(data["productRows"]) == len(products["products"])
    assert data["links"]["export-products-csv"] == "/api/erp/export/products.csv?source=demo"
    assert not {"img", "script", "iframe", "a", "style"} & set(data["tags"]["created"])


@NEEDS_NODE
def test_each_currency_has_its_own_heading_and_total_and_every_amount_shows_its_code(report, captured) -> None:
    data = report["the_demo_button_loads_and_shows_demo_data"]
    records = body(captured, "GET /api/erp/records demo")
    assert [t["heading"] for t in data["totals"]] == [t["currency"] for t in records["totals"]] == ["IDR", "USD"]
    for shown, total in zip(data["totals"], records["totals"]):
        assert shown["text"].startswith(f"Total: {total['currency']} {total['total']} across ")
    for row, record in zip(data["recordRows"], records["records"]):
        assert row[2] == f"{record['currency']} {record['total']}" and row[0] == record["store"]
    for row, product in zip(data["productRows"], body(captured, "GET /api/erp/products demo")["products"]):
        assert row[2].startswith(product["currency"] + " ") and row[3].startswith(product["currency"] + " ") and row[1] == product["currency"]


@NEEDS_NODE
def test_the_empty_state_button_switches_to_demo_without_posting(report) -> None:
    data = report["the_empty_state_button_switches_to_demo"]
    assert data["posts"] == 0 and data["checked"] == ["demo"] and data["bannerHidden"] is False


@NEEDS_NODE
def test_the_banner_is_visible_only_for_the_demo_source(report) -> None:
    data = report["the_source_switch_toggles_the_banner"]
    assert (data["onDemo"]["bannerHidden"], data["onDemo"]["checked"]) == (False, ["demo"])
    assert (data["onReal"]["bannerHidden"], data["onReal"]["checked"], data["onReal"]["emptyHidden"]) == (True, ["real"], False)


@NEEDS_NODE
def test_the_movement_view_draws_one_svg_with_a_dot_per_point_and_a_label_with_first_and_last_price(report, captured) -> None:
    data = report["the_movement_view_draws_one_chart_and_moves_focus"]
    movement = body(captured, "GET /api/erp/movement demo")
    product = captured["product"]
    points = movement["chart"]["points"]
    assert len(points) >= 2 and len(points) == len(movement["points"])
    assert data["request"]["params"] == {"source": "demo", "name": product["name"], "currency": product["currency"]}
    chart = data["chart"]
    assert (chart["svgs"], chart["polylines"], chart["circles"]) == (1, 1, len(points))
    assert chart["role"] == "img" and chart["namespace"] == "http://www.w3.org/2000/svg" and chart["everyNamespaced"] and not chart["styleAttr"]
    assert chart["viewBox"] == f"0 0 {movement['chart']['width']} {movement['chart']['height']}" and "chart" in chart["class"]
    assert chart["polyline"] == " ".join(f"{p['x']},{p['y']}" for p in points)
    first, last, code = points[0], points[-1], movement["currency"]
    assert f"First: {code} {first['price']} on {first['when'][:10]}" in chart["label"]
    assert f"Last: {code} {last['price']} on {last['when'][:10]}" in chart["label"] and product["name"] in chart["label"]
    assert code in chart["texts"][-3] or code in chart["texts"]  # the currency is written on the chart


@NEEDS_NODE
def test_the_movement_table_sits_beside_the_chart_and_focus_moves_to_its_heading(report, captured) -> None:
    data = report["the_movement_view_draws_one_chart_and_moves_focus"]
    movement = body(captured, "GET /api/erp/movement demo")
    assert (data["movementHidden"], data["focused"]) == (False, "movement-heading") and data["auditHidden"] is True
    assert len(data["movementRows"]) == len(movement["points"])
    for row, point in zip(data["movementRows"], movement["points"]):
        assert row[2] == f"{movement['currency']} {point['unit_price']}" and row[3] == point["store"] and row[1] == point["quantity"]
    assert data["summary"].startswith(f"{movement['name']} in {movement['currency']}:")
    assert data["buttonLabel"] == f"View movement: {captured['product']['name']} in {captured['product']['currency']}"
    assert not {"img", "script", "iframe", "a"} & set(data["tags"]["created"])
    assert set(data["tags"]["createdNS"]) <= {f"http://www.w3.org/2000/svg {t}" for t in ("svg", "title", "line", "polyline", "circle", "text")}


@NEEDS_NODE
def test_the_audit_view_lists_every_entry_the_model_reading_the_approval_and_moves_focus(report, captured) -> None:
    data = report["the_audit_view_shows_every_entry_and_moves_focus"]
    audit = body(captured, f"GET /api/erp/records/{captured['audit_record_id']}/audit demo")
    assert data["request"]["path"] == f"/api/erp/records/{captured['audit_record_id']}/audit?source=demo"
    assert (data["auditHidden"], data["focused"]) == (False, "audit-heading")
    shown = data["audit"]
    assert len(shown["entries"]) == len(audit["entries"]) >= 2
    assert [row[1] for row in shown["entries"]] == [e["kind"] for e in audit["entries"]] and "edit" in [row[1] for row in shown["entries"]]
    assert [row[2] for row in shown["entries"]] == [e["field_path"] for e in audit["entries"]]
    edit = next(row for row, e in zip(shown["entries"], audit["entries"]) if e["kind"] == "edit")
    assert edit[3] != "" and edit[4] != "" and edit[3] != edit[4]
    for cells in shown["valueBoxes"]:  # only the Old value and New value columns hold a value-box
        assert [[c for c in cell] for cell in cells] == [[], [], [], ["div.value-box"], ["div.value-box"]]
    assert shown["facts"] == ["Record", audit["record_id"], "Approved at", audit["approved_at"].replace("T", " ")[:19], "Model", audit["model"],
                              "Prompt version", audit["prompt_version"]]
    assert shown["read"].startswith(audit["model_read"]["store"]) and shown["final"].startswith(audit["final"]["store"])
    assert shown["read"] != shown["final"]  # the correction changed what was approved
    assert shown["findings"] == ["No findings were stored with this record."]


@NEEDS_NODE
def test_the_audit_opens_from_a_movement_row_and_reloading_hides_both_detail_sections(report) -> None:
    data = report["the_audit_opens_from_a_movement_row_and_closing_details_on_reload"]
    assert data["request"] == 1 and (data["opened"]["auditHidden"], data["opened"]["focused"]) == (False, "audit-heading")
    assert data["opened"]["movementHidden"] is False
    assert (data["afterReload"]["auditHidden"], data["afterReload"]["movementHidden"]) == (True, True)


@NEEDS_NODE
def test_hostile_text_is_shown_as_plain_text_and_never_becomes_an_element(report) -> None:
    data = report["hostile_text_is_shown_as_text"]
    img, script, formula = data["hostile"]
    assert data["recordCell"] == img and data["productCell"] == script and data["movementStore"] == img
    assert data["summary"].startswith(script + " in ") and script in data["chartLabel"]
    assert data["audit"]["entries"][0][2] == formula and data["audit"]["entries"][0][4] == img and data["audit"]["facts"][5] == script
    assert not {"img", "script", "iframe", "b", "a", "style"} & set(data["tags"]["created"])
    assert set(data["tags"]["createdNS"]) <= {f"http://www.w3.org/2000/svg {t}" for t in ("svg", "title", "line", "polyline", "circle", "text")}


@NEEDS_NODE
def test_a_finding_shows_its_severity_as_text_and_an_unknown_severity_cannot_pick_inherited_properties(report) -> None:
    findings = report["hostile_text_is_shown_as_text"]["audit"]["findings"]
    img, script, formula = report["hostile_text_is_shown_as_text"]["hostile"]
    assert findings[1] == f"\u25B2 Warning: {formula} (r2)"
    assert findings[0] == f"\u2022 constructor: {img} ({script})"  # not "undefined undefined"


@NEEDS_NODE
def test_skipped_and_truncated_records_are_reported_in_words(report) -> None:
    data = report["skipped_and_truncated_records_are_reported"]
    assert data["hidden"] is False
    assert data["text"] == "2 saved record(s) could not be read and are left out. Only the newest 500 records are shown."


@NEEDS_NODE
def test_errors_are_announced_in_the_live_region_as_alerts(report) -> None:
    data = report["a_server_error_is_announced_as_an_alert"]
    assert (data["first"]["notice"], data["first"]["noticeClass"], data["first"]["noticeRole"]) == ("Storage is down.", "notice error", "alert")
    assert data["network"]["notice"] == "The server could not be reached." and data["network"]["noticeRole"] == "alert"
    assert data["unreadable"]["notice"] == "Something went wrong (502)." and data["unreadable"]["noticeClass"] == "notice error"
    movement = report["a_movement_error_is_announced"]
    assert (movement["notice"], movement["noticeRole"], movement["movementHidden"]) == ("Product not found.", "alert", True)


@NEEDS_NODE
def test_the_theme_button_switches_to_halloween_and_back_without_a_request(report) -> None:
    data = report["the_theme_button_toggles_without_a_request"]
    assert data["on"] == {"theme": "plain", "label": "Halloween theme: off", "pressed": "false"}  # starts on, first press turns it off
    assert data["off"] == {"theme": "halloween", "label": "Halloween theme: on", "pressed": "true"} and data["extraRequests"] == 0


@NEEDS_NODE
def test_a_hash_with_demo_and_a_record_selects_demo_and_opens_that_audit(report, captured) -> None:
    data = report["a_hash_with_demo_and_a_record_opens_that_audit"]
    rid = captured["audit_record_id"]
    assert data["checked"] == ["demo"] and data["bannerHidden"] is False
    assert data["auditPaths"] == [f"/api/erp/records/{rid}/audit?source=demo"]
    assert (data["auditHidden"], data["focused"], data["factsHaveId"]) == (False, "audit-heading", True)


@NEEDS_NODE
def test_a_hash_with_only_a_source_selects_it_and_opens_no_audit(report) -> None:
    data = report["a_hash_with_only_a_source_selects_it"]
    assert data["checked"] == ["demo"] and data["auditPaths"] == [] and data["auditHidden"] is True


@NEEDS_NODE
def test_an_unknown_source_an_empty_hash_or_a_broken_hash_is_ignored(report) -> None:
    data = report["an_unknown_source_or_an_empty_hash_is_ignored"]
    for name in ("unknown", "empty", "bad"):
        assert data[name]["checked"] == ["real"] and data[name]["auditHidden"] is True, name
        assert data[name]["requests"] == ["GET /api/erp/records?source=real", "GET /api/erp/products?source=real"], name
    assert data["unknownAudits"] == []
