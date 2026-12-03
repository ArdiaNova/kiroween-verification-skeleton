import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import adapters.web.pages as pages
import core.pack as pack_module
from adapters.web.app import create_app
from adapters.web.inputs import MAX_IMAGE_BYTES, MAX_TEXT_CHARS
from apps.receipt_checker.hints import CURRENCIES
from tests.fakes import FakeClock
from datetime import datetime, timezone

STATIC = Path(pages.__file__).parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "style.css").read_text(encoding="utf-8")
LEDGER_JS = (STATIC / "ledger.js").read_text(encoding="utf-8")
LEDGER_CSS = (STATIC / "ledger.css").read_text(encoding="utf-8")
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
VOID_TAGS = {"meta", "link", "input", "img", "br", "hr"}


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


class Page(HTMLParser):
    """Every element of the page: its tag, attributes, text, and the tags above it."""

    def __init__(self) -> None:
        super().__init__()
        self.elements: list[dict] = []
        self._open: list[dict] = []

    def handle_starttag(self, tag, attrs) -> None:
        element = {"tag": tag, "attrs": {k: (v or "") for k, v in attrs}, "text": "", "above": [e["tag"] for e in self._open]}
        self.elements.append(element)
        if tag not in VOID_TAGS:
            self._open.append(element)

    def handle_endtag(self, tag) -> None:
        while self._open and self._open[-1]["tag"] != tag:
            self._open.pop()
        if self._open:
            self._open.pop()

    def handle_data(self, data) -> None:
        for element in self._open:
            element["text"] += data

    def find(self, tag: str, **attrs: str) -> list[dict]:
        return [e for e in self.elements if e["tag"] == tag and all(e["attrs"].get(k) == v for k, v in attrs.items())]

    def by_id(self, element_id: str) -> dict:
        (found,) = [e for e in self.elements if e["attrs"].get("id") == element_id]
        return found


def parse() -> Page:
    page = Page()
    page.feed(HTML)
    return page


PAGE = parse()
IDS = [e["attrs"]["id"] for e in PAGE.elements if "id" in e["attrs"]]


# ---- the page is served --------------------------------------------------------------------------


def test_the_page_is_served_at_the_root_as_html(web: TestClient) -> None:
    response = web.get("/")
    assert response.status_code == 200 and response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.text == HTML and '<html lang="en" data-theme="halloween">' in response.text
    assert PAGE.find("meta", name="viewport")[0]["attrs"]["content"] == "width=device-width, initial-scale=1"
    assert PAGE.find("title")[0]["text"] == "Receipt Checker"


def test_the_script_and_the_style_sheet_are_served_with_the_right_types(web: TestClient) -> None:
    script, style = web.get("/static/app.js"), web.get("/static/style.css")
    assert (script.status_code, script.headers["content-type"]) == (200, "text/javascript; charset=utf-8")
    assert (style.status_code, style.headers["content-type"]) == (200, "text/css; charset=utf-8")
    assert script.text == JS and style.text == CSS


def test_the_ledger_script_and_style_sheet_are_served_with_the_right_types(web: TestClient) -> None:
    script, style = web.get("/static/ledger.js"), web.get("/static/ledger.css")
    assert (script.status_code, script.headers["content-type"]) == (200, "text/javascript; charset=utf-8")
    assert (style.status_code, style.headers["content-type"]) == (200, "text/css; charset=utf-8")
    assert script.text == LEDGER_JS and style.text == LEDGER_CSS


@pytest.mark.parametrize("path", ["/static/nope.js", "/static/app.py", "/static/../app.py", "/static/..%2Fapp.py", "/static/%2e%2e/app.js",
                                  "/static/", "/static", "/index.html", "/static/index.html", "/static/app.js/extra",
                                  "/static/ledger.py", "/static/ledger.js/extra", "/static/ledger.css.map", "/static/..%2Fledger.js"])
def test_nothing_else_is_served_from_the_static_folder(web: TestClient, path: str) -> None:
    assert web.get(path).status_code == 404


def test_the_page_routes_only_answer_get(web: TestClient) -> None:
    assert web.post("/").status_code == 405 and web.put("/static/app.js").status_code == 405 and web.delete("/static/style.css").status_code == 405


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/style.css", "/static/ledger.js", "/static/ledger.css"])
def test_every_page_file_has_the_security_headers(web: TestClient, path: str) -> None:
    headers = web.get(path).headers
    assert headers["x-content-type-options"] == "nosniff" and headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-cache" and "camera=()" in headers["permissions-policy"]
    assert headers["content-security-policy"] == pages.CONTENT_SECURITY_POLICY


def test_the_content_security_policy_allows_only_this_server() -> None:
    policy = {part.split(" ", 1)[0]: part.split(" ", 1)[1] if " " in part else "" for part in pages.CONTENT_SECURITY_POLICY.split("; ")}
    assert policy["default-src"] == "'none'" and policy["script-src"] == "'self'" and policy["style-src"] == "'self'"
    assert policy["connect-src"] == "'self'" and policy["frame-ancestors"] == "'none'" and policy["form-action"] == "'none'"
    assert policy["base-uri"] == "'none'" and policy["img-src"] == "'self' data: blob:"
    assert not re.search(r"unsafe-|http:|https:|\*", pages.CONTENT_SECURITY_POLICY)


# ---- what the page contains --------------------------------------------------------------------------


def test_there_is_a_photo_input_that_takes_png_jpeg_and_webp_and_lets_the_visitor_choose_the_source() -> None:
    photo = PAGE.by_id("photo")
    assert photo["tag"] == "input" and photo["attrs"]["type"] == "file"
    assert photo["attrs"]["accept"] == "image/png,image/jpeg,image/webp"
    assert "capture" not in photo["attrs"]  # without it a phone offers both the camera and the library


def test_there_is_a_text_input_with_the_servers_length_limit() -> None:
    text = PAGE.by_id("text")
    assert text["tag"] == "textarea" and int(text["attrs"]["maxlength"]) == MAX_TEXT_CHARS


def test_the_currency_choice_sends_only_values_the_pack_accepts() -> None:
    radios = PAGE.find("input", type="radio", name="currency")
    assert [r["attrs"]["value"] for r in radios] == ["USD", "IDR"] and set(CURRENCIES) == {"USD", "IDR"}
    assert [("checked" in r["attrs"]) for r in radios] == [True, False]  # USD is first and the default


def test_the_buttons_are_there_with_their_labels() -> None:
    labels = {e["attrs"]["id"]: " ".join(e["text"].split()) for e in PAGE.find("button")}
    assert labels == {
        "read-button": "Read receipt",
        "sample-button": "Try with a sample receipt",
        "save-button": "Save changes",
        "approve-button": "Approve",
        "reject-button": "Reject",
        "restart-button": "Add another receipt",
        "theme-button": "Halloween theme: on",
        "camera-button": "Take a photo",
        "ledger-demo-button": "Load demo data",
        "ledger-source-button": "Show my receipts",
    }
    assert PAGE.by_id("read-button")["attrs"]["type"] == "submit"
    assert all(e["attrs"]["type"] == "button" for e in PAGE.find("button") if e["attrs"]["id"] != "read-button")


def test_the_review_controls_live_in_the_review_section_which_starts_hidden() -> None:
    for element_id in ("findings", "edit-form", "save-button", "approve-button", "reject-button"):
        assert "section" in PAGE.by_id(element_id)["above"]
    assert PAGE.by_id("edit-form")["tag"] == "form"
    assert "hidden" in PAGE.by_id("review-section")["attrs"] and "hidden" in PAGE.by_id("done-section")["attrs"]
    assert "hidden" not in PAGE.by_id("input-section")["attrs"] and "hidden" in PAGE.by_id("notice")["attrs"]


def test_the_sample_controls_are_in_the_first_section() -> None:
    for element_id in ("sample-select", "sample-preview", "sample-button", "read-button", "photo", "text"):
        assert "section" in PAGE.by_id(element_id)["above"]
    assert PAGE.by_id("sample-button")["text"] == "Try with a sample receipt"


def test_the_notice_is_announced_to_screen_readers() -> None:
    notice = PAGE.by_id("notice")
    assert notice["attrs"]["role"] == "status" and notice["attrs"]["aria-live"] == "polite"
    assert PAGE.by_id("review-heading")["attrs"]["tabindex"] == "-1"  # focus moves here after a review appears


def test_every_field_has_a_label_and_every_id_is_unique() -> None:
    assert len(IDS) == len(set(IDS))
    label_targets = {e["attrs"]["for"] for e in PAGE.find("label") if "for" in e["attrs"]}
    assert label_targets <= set(IDS)
    for field in PAGE.elements:
        if field["tag"] in {"input", "select", "textarea"} and field["attrs"].get("type") != "hidden":
            opened_by_a_button = "hidden" in field["attrs"] and field["attrs"].get("aria-label")  # the camera input
            assert field["attrs"].get("id") in label_targets or "label" in field["above"] or opened_by_a_button, field


def test_there_is_no_inline_script_no_inline_style_no_event_attributes_and_nothing_external() -> None:
    for script in PAGE.find("script"):
        assert script["attrs"]["src"].startswith("/static/") and script["text"].strip() == "" and "defer" in script["attrs"]
    for element in PAGE.elements:
        assert "style" not in element["attrs"], element
        assert not [name for name in element["attrs"] if name.startswith("on")], element
        for name in ("src", "href", "action"):
            if name in element["attrs"]:
                assert element["attrs"][name].startswith("/") and not element["attrs"][name].startswith("//"), element
    assert not re.search(r"https?://", re.sub(r'<meta property="og:image" content="https://kiroween-verification-skeleton-tau\.vercel\.app/static/og\.png">', "", HTML))  # the preview image tag is never loaded by the page
    assert PAGE.find("noscript")  # a visitor without JavaScript is told why nothing works


# ---- the script ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("danger", [r"\.innerHTML", r"\.outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\(", r"new Function",
                                    r"setTimeout\(\s*[\"']", r"setInterval\(\s*[\"']", r"localStorage", r"sessionStorage", r"document\.cookie",
                                    r"https?://", r"\.srcdoc", r"createContextualFragment", r"DOMParser"])
def test_the_script_never_builds_html_runs_text_as_code_or_stores_anything(danger: str) -> None:
    assert not re.search(danger, JS)


def test_the_script_shows_server_text_with_textcontent_or_values() -> None:
    assert "textContent" in JS and ".value =" in JS


def test_every_element_the_script_looks_up_exists_on_the_page() -> None:
    looked_up = set(re.findall(r'\$\("([\w-]+)"\)', JS)) | set(re.findall(r'"([a-z]+-button)"', JS))
    assert looked_up and looked_up <= set(IDS), looked_up - set(IDS)
    assert set(re.findall(r'getElementsByName\("(\w+)"\)', JS)) == {"currency"}


def test_every_button_and_form_on_the_page_is_wired_by_the_script() -> None:
    wired = set(re.findall(r'\$\("([\w-]+)"\)\.addEventListener', JS + LEDGER_JS))
    expected = {e["attrs"]["id"] for e in PAGE.find("button") if e["attrs"]["id"] != "read-button"} | {"receipt-form", "edit-form", "photo", "sample-select"}
    assert expected <= wired, expected - wired


def test_the_script_uses_the_servers_limits_and_image_types() -> None:
    assert f"{MAX_IMAGE_BYTES // (1024 * 1024)} * 1024 * 1024" in JS and "5 MB" in JS
    sent = re.search(r"const IMAGE_TYPES = \[([^\]]*)\]", JS).group(1)
    assert set(re.findall(r'"(image/[a-z]+)"', sent)) == {"image/png", "image/jpeg", "image/webp"}
    converted = re.search(r"const CAMERA_TYPES = \[([^\]]*)\]", JS).group(1)  # turned into JPEG, never sent
    assert set(re.findall(r'"(image/[a-z]+)"', converted)) == {"image/heic", "image/heif"}
    assert '"image/jpeg", 0.85' in JS  # the shrunk photo is a JPEG
    assert PAGE.by_id("photo")["attrs"]["accept"].split(",") == ["image/png", "image/jpeg", "image/webp"]


def test_the_script_calls_the_routes_and_reads_the_fields_the_server_really_has(web: TestClient) -> None:
    for fragment in ('"/health"', '"/samples"', '"/sample/"', '"/start"', '"/review/"',
                     'reviewPath("edit")', 'reviewPath("approve")', 'reviewPath("reject")'):
        assert fragment in JS, fragment
    health = web.get("/health").json()
    listing = web.get("/receipt_checker/samples").json()["samples"][0]
    review = web.post("/receipt_checker/sample/planted_line_sum_matches_subtotal_usd").json()
    edited = web.post(f"/review/{review['review_id']}/edit", json={"changes": {"total": "1.00"}}).json()
    record = web.post(f"/review/{review['review_id']}/approve").json()
    error = web.post("/receipt_checker/sample/nope").json()
    used = {
        "health": (health, ["live_extraction", "packs"]),
        "samples": (listing, ["name", "text", "expected_rejection"]),
        "review": (review, ["review_id", "claims", "findings"]),
        "edited review": (edited, ["review_id", "claims", "findings"]),
        "finding": (review["findings"][0], ["severity", "message", "evidence"]),
        "record": (record, ["record_id", "audit"]),
        "error": (error, ["message"]),
    }
    for name, (payload, keys) in used.items():
        for key in keys:
            assert key in payload, (name, key)
            assert re.search(rf"\b{key}\b", JS), (name, key)
    for key in ("text", "image_base64", "currency", "changes"):  # what the page sends
        assert re.search(rf"\b{key}\b", JS), key
    assert set(web.post("/receipt_checker/sample/clean_usd").json()["claims"]) == {
        "store", "currency", "date", "items", "subtotal", "tax", "other_charges", "total"}


def test_the_severity_names_in_the_script_are_the_ones_the_checks_use() -> None:
    from core.models import Severity

    assert set(re.findall(r"^\s{4}(error|warning|info): \{", JS, re.M)) == {s.value for s in Severity}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_script_is_valid_javascript() -> None:
    result = subprocess.run(["node", "--check", str(STATIC / "app.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# ---- the style sheet ---------------------------------------------------------------------------------------


def test_the_style_sheet_defines_the_plain_theme_tokens_as_css_variables() -> None:
    root = re.search(r":root\s*\{(.*?)\n\}", CSS, re.S).group(1)
    for token in ("--color-bg", "--color-text", "--color-accent", "--font-body"):
        assert re.search(rf"{token}:\s*[^;]+;", root), token
    assert "var(--color-bg)" in CSS and "var(--color-text)" in CSS and "var(--color-accent)" in CSS and "var(--font-body)" in CSS


def test_the_plain_theme_tokens_match_the_packs_plain_theme() -> None:
    import json

    theme = json.loads((Path(pages.__file__).parents[2] / "apps" / "receipt_checker" / "theme.json").read_text(encoding="utf-8"))
    plain = theme["mode"]["plain"]
    root = re.search(r":root\s*\{(.*?)\n\}", CSS, re.S).group(1)
    assert f"--color-bg: {plain['colors']['background']};" in root and f"--color-text: {plain['colors']['text']};" in root
    assert f"--color-accent: {plain['colors']['accent']};" in root


def test_problem_colors_are_fixed_values_that_no_theme_variable_can_change() -> None:
    root = re.search(r":root\s*\{(.*?)\n\}", CSS, re.S).group(1)
    for name in ("--severity-error", "--severity-warning", "--severity-info", "--severity-ok"):
        assert re.search(rf"{name}:\s*#[0-9a-f]{{6}};", root), name


def test_the_layout_is_mobile_first() -> None:
    queries = [q.strip() for q in re.findall(r"@media\s*([^{]+)\{", CSS)]
    layout = [q for q in queries if q != "(prefers-reduced-motion: reduce)"]  # motion, not layout
    assert layout and all(q.startswith("(min-width:") for q in layout)  # only min-width: small screens are the base
    assert "max-width: 40rem;" in CSS and "box-sizing: border-box" in CSS


def test_touch_targets_and_inputs_are_big_enough_for_a_phone() -> None:
    assert re.search(r"--touch-target:\s*2\.75rem;", CSS)  # 44px
    for selector in ("button", ".choice", "summary"):
        assert re.search(rf"(^|\n){re.escape(selector)}\s*\{{[^}}]*min-height:\s*var\(--touch-target\)", CSS), selector
    assert re.search(r"textarea\s*\{[^}]*\}", CSS)
    fields = re.search(r'input\[type="text"\].*?\{(.*?)\}', CSS, re.S).group(1)
    assert "font-size: 1rem" in fields and "min-height: var(--touch-target)" in fields and "width: 100%" in fields


def test_hidden_elements_stay_hidden_and_focus_is_visible() -> None:
    assert re.search(r"\[hidden\]\s*\{\s*display:\s*none\s*!important;", CSS)
    assert "focus-visible" in CSS and "outline: 3px solid" in CSS


def test_the_style_sheet_loads_nothing_from_outside() -> None:
    assert not re.search(r"@import|url\(|https?://|expression\(|behavior:", CSS)


def test_each_severity_has_a_class_the_script_can_use() -> None:
    for severity in ("error", "warning", "info"):
        assert f".severity-{severity}" in CSS
    assert ".notice.error" in CSS and ".notice.success" in CSS and ".no-findings" in CSS


# ---- theme and mascot ------------------------------------------------------------------------------------
import json  # noqa: E402

from core.theme import load_theme  # noqa: E402

THEME_FILE = Path(pages.__file__).parents[2] / "apps" / "receipt_checker" / "theme.json"
CSS_NAMES = {"background": "--color-bg", "text": "--color-text", "accent": "--color-accent", "on_accent": "--color-on-accent",
             "muted": "--color-muted", "border": "--color-border", "link": "--color-link"}


def css_block(selector: str) -> str:
    return re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.S).group(1)


def test_the_theme_file_loads_through_the_core() -> None:
    tokens = load_theme(THEME_FILE)
    assert set(tokens.mode.plain.colors) == set(CSS_NAMES)


@pytest.mark.parametrize("mode,block", [("plain", ":root"), ("halloween", ':root[data-theme="halloween"]')])
def test_each_mode_in_the_style_sheet_matches_the_theme_file(mode: str, block: str) -> None:
    colors = getattr(load_theme(THEME_FILE).mode, mode).colors
    body = css_block(block)
    for name, value in colors.items():
        assert f"{CSS_NAMES[name]}: {value};" in body, (mode, name)


def test_the_halloween_block_sets_only_theme_tokens() -> None:
    names = set(re.findall(r"(--[a-z-]+):", css_block(':root[data-theme="halloween"]')))
    assert names == set(CSS_NAMES.values()) | {"--font-body"}


def test_the_mascot_paths_in_the_theme_are_served_and_the_script_uses_the_same_ones(web: TestClient) -> None:
    mascot = load_theme(THEME_FILE).mascot.model_dump()
    assert set(mascot) == {"idle", "success", "alert"}
    for state, path in mascot.items():
        assert f'"/static/{path}"' in JS, state
        response = web.get(f"/static/{path}")
        assert response.status_code == 200 and response.headers["content-type"].startswith("image/svg+xml")
        assert response.headers["content-security-policy"] == pages.CONTENT_SECURITY_POLICY
        assert "<svg" in response.text and "<script" not in response.text and "href" not in response.text


@pytest.mark.parametrize("path", ["/static/mascot/nope.svg", "/static/mascot/..%2Fapp.js", "/static/mascot/idle.png", "/static/mascot/"])
def test_no_other_mascot_file_is_served(web: TestClient, path: str) -> None:
    assert web.get(path).status_code == 404


def test_the_page_has_a_mascot_in_its_idle_state_and_a_theme_toggle() -> None:
    mascot = PAGE.by_id("mascot")
    assert mascot["attrs"]["src"] == "/static/mascot/idle.svg" and mascot["attrs"]["alt"]
    assert PAGE.by_id("theme-button")["attrs"]["aria-pressed"] == "true"  # Halloween is the default


def test_the_error_icon_and_red_do_not_depend_on_the_theme() -> None:
    assert '{ symbol: "\\u2716", label: "Error" }' in JS
    assert "--severity-error: #b00020;" in css_block(":root")
    assert "--severity" not in css_block(':root[data-theme="halloween"]')  # the theme block cannot touch it
    assert "data-theme" not in re.sub(r':root\[data-theme="halloween"\]\s*\{.*?\n\}', "", CSS, flags=re.S)


def test_there_is_a_pack_chooser_in_the_first_section_that_starts_hidden() -> None:
    assert "section" in PAGE.by_id("pack-select")["above"] and PAGE.by_id("pack-select")["tag"] == "select"
    assert "hidden" in PAGE.by_id("pack-field")["attrs"]  # shown by the script only when there is more than one pack
    for element_id in ("photo-field", "currency-field", "page-title", "page-intro", "text-label", "samples-heading", "sample-label"):
        assert element_id in IDS  # the script swaps the words and inputs of each pack through these


def test_take_a_photo_opens_the_back_camera_and_accepts_the_same_types() -> None:
    camera = PAGE.by_id("camera")["attrs"]
    assert camera["type"] == "file" and camera["capture"] == "environment" and "hidden" in camera
    assert camera["accept"] == "image/*"  # the page turns HEIC and large photos into a JPEG
    assert PAGE.by_id("photo")["attrs"]["accept"] == "image/png,image/jpeg,image/webp"
    assert "hidden" in PAGE.by_id("camera-button")["attrs"]  # shown by the script on touch screens only
