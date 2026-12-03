"""Static checks on the ledger sheet: its markup in index.html, ledger.js and ledger.css, and the
way the two new files are served. The browser behavior is tested in test_ledger_script.py."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import adapters.web.pages as pages
from adapters.web.tests.test_page import Page, clean_registry, web  # noqa: F401  (fixtures)

STATIC = Path(pages.__file__).parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "ledger.js").read_text(encoding="utf-8")
CSS = (STATIC / "ledger.css").read_text(encoding="utf-8")
BASE_CSS = (STATIC / "style.css").read_text(encoding="utf-8")

PAGE = Page()
PAGE.feed(HTML)
IDS = [e["attrs"]["id"] for e in PAGE.elements if "id" in e["attrs"]]
MADE_BY_SCRIPT = {"ledger-error", "ledger-notes"}  # created on demand, always looked up before use


# ---- the section -----------------------------------------------------------------------------------


def test_the_ledger_section_comes_after_the_done_section_and_starts_hidden() -> None:
    sections = [e["attrs"].get("id") for e in PAGE.find("section")]
    assert sections.index("ledger-section") == sections.index("done-section") + 1
    assert "hidden" in PAGE.by_id("ledger-section")["attrs"]
    assert PAGE.by_id("ledger-section")["attrs"]["aria-labelledby"] == "ledger-heading"
    assert PAGE.by_id("ledger-heading")["tag"] == "h2" and PAGE.by_id("ledger-heading")["attrs"]["tabindex"] == "-1"


def test_the_section_says_rows_appear_only_after_approve_and_links_to_the_dashboard() -> None:
    assert "Nothing is saved until you press Approve." in " ".join(PAGE.by_id("ledger-section")["text"].split())
    actions = PAGE.elements.index(PAGE.by_id("ledger-export"))
    assert PAGE.elements[actions + 1]["attrs"]["href"] == "/erp"


def test_the_table_has_a_caption_scoped_headers_and_a_focusable_scroll_container() -> None:
    (table,) = PAGE.find("table")
    index = PAGE.elements.index(table)
    assert PAGE.elements[index + 1]["tag"] == "caption" and PAGE.elements[index + 1]["text"].strip()
    scroll = PAGE.by_id("ledger-scroll")
    assert scroll["tag"] == "div" and scroll["attrs"]["tabindex"] == "0" and scroll["attrs"]["role"] == "region"
    assert scroll["attrs"]["aria-labelledby"] == "ledger-heading" and "div" in table["above"]
    headers = PAGE.find("th")
    assert len(headers) == 9 and all(th["attrs"].get("scope") == "col" for th in headers)
    assert [PAGE.by_id("ledger-body")["tag"]] == ["tbody"]


def test_the_live_region_announces_politely() -> None:
    live = PAGE.by_id("ledger-live")
    assert live["attrs"]["role"] == "status" and live["attrs"]["aria-live"] == "polite"
    assert "visually-hidden" in live["attrs"]["class"]


def test_the_export_link_points_to_the_ledger_csv_and_is_a_download() -> None:
    link = PAGE.by_id("ledger-export")
    assert link["tag"] == "a" and link["attrs"]["href"] == "/api/erp/export/ledger.csv" and "download" in link["attrs"]


def test_the_demo_banner_and_the_source_button_start_hidden() -> None:
    assert "hidden" in PAGE.by_id("ledger-demo-banner")["attrs"] and "hidden" in PAGE.by_id("ledger-source-button")["attrs"]
    assert "Demo data" in PAGE.by_id("ledger-demo-banner")["text"]
    assert PAGE.by_id("ledger-empty")["text"] == "No approved receipts yet."


def test_the_page_loads_the_ledger_style_sheet_and_one_deferred_ledger_script() -> None:
    assert [e["attrs"]["href"] for e in PAGE.find("link") if e["attrs"].get("rel") == "stylesheet"] == ["/static/style.css", "/static/ledger.css"]
    assert [e["attrs"]["src"] for e in PAGE.find("script")] == ["/static/app.js", "/static/ledger.js"]
    assert all("defer" in e["attrs"] for e in PAGE.find("script"))


def test_every_id_is_unique_and_every_id_the_ledger_script_looks_up_exists() -> None:
    assert len(IDS) == len(set(IDS))
    looked_up = set(re.findall(r'\$\("([\w-]+)"\)', JS)) - MADE_BY_SCRIPT
    assert looked_up and looked_up <= set(IDS), looked_up - set(IDS)


def test_every_ledger_button_is_wired_by_the_ledger_script() -> None:
    wired = set(re.findall(r'\$\("([\w-]+)"\)\.addEventListener', JS))
    buttons = {e["attrs"]["id"] for e in PAGE.find("button") if e["attrs"]["id"].startswith("ledger-")}
    assert buttons == {"ledger-demo-button", "ledger-source-button"} and buttons <= wired
    assert 'addEventListener("receipt-approved"' in JS and 'addEventListener("pack-selected"' in JS


def test_the_page_still_has_no_inline_script_style_event_attribute_or_external_address() -> None:
    for element in PAGE.elements:
        assert "style" not in element["attrs"], element
        assert not [n for n in element["attrs"] if n.startswith("on")], element
    assert not re.search(r"<style|https?://", re.sub(r'<meta property="og:image" content="https://kiroween-verification-skeleton-tau\.vercel\.app/static/og\.png">', "", HTML))  # the preview image tag is never loaded by the page


# ---- ledger.js ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("danger", [r"\.innerHTML", r"\.outerHTML", r"insertAdjacentHTML", r"document\.write", r"\beval\(", r"new Function",
                                    r"localStorage", r"sessionStorage", r"document\.cookie", r"https?://", r"\.srcdoc",
                                    r"createContextualFragment", r"DOMParser", r"setAttribute\(\s*[\"'](on|style)"])
def test_the_ledger_script_never_builds_html_or_runs_text_as_code(danger: str) -> None:
    assert not re.search(danger, JS)


def test_the_ledger_script_shows_server_text_with_textcontent_and_encodes_the_audit_link() -> None:
    assert "textContent" in JS and "encodeURIComponent(line.record_id)" in JS
    assert '"/api/erp/ledger?source="' in JS and '"/api/erp/demo"' in JS and "ledger.csv?source=" in JS


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_ledger_script_is_valid_javascript() -> None:
    result = subprocess.run(["node", "--check", str(STATIC / "ledger.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


# ---- ledger.css --------------------------------------------------------------------------------------


def test_the_ledger_style_sheet_defines_no_theme_variable_and_uses_only_existing_ones() -> None:
    assert not re.search(r"^\s*--[\w-]+\s*:", CSS, re.M) and "data-theme" not in CSS
    defined = set(re.findall(r"(--[\w-]+):", BASE_CSS))
    used = set(re.findall(r"var\((--[\w-]+)\)", CSS))
    assert used and used <= defined, used - defined
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", CSS)


def test_the_ledger_style_sheet_loads_nothing_from_outside() -> None:
    assert not re.search(r"@import|url\(|https?://|expression\(|behavior:", CSS)


def test_the_header_is_sticky_rows_are_zebra_striped_and_numbers_are_right_aligned() -> None:
    assert re.search(r"table\.ledger thead th\s*\{[^}]*position:\s*sticky;[^}]*top:\s*0", CSS)
    assert re.search(r"nth-child\(even\)\s*\{[^}]*var\(--color-surface\)[^}]*var\(--color-on-surface\)", CSS)
    assert re.search(r"\.num\s*\{[^}]*text-align:\s*right", CSS) and "tabular-nums" in CSS


def test_the_scroll_container_scrolls_shows_focus_and_new_rows_have_a_non_color_cue() -> None:
    assert re.search(r"\.ledger-scroll\s*\{[^}]*max-height:[^}]*overflow:\s*auto", CSS)
    assert re.search(r"\.ledger-scroll:focus-visible\s*\{[^}]*outline:\s*3px solid", CSS)
    assert ".ledger-new" in CSS and "ledger-new-badge" in CSS and '"New"' in JS


def test_buttons_and_links_meet_the_touch_target() -> None:
    assert re.search(r"\.ledger-actions button,\s*\.ledger-actions a\s*\{[^}]*min-height:\s*var\(--touch-target\)", CSS)
    assert re.search(r"table\.ledger a\s*\{[^}]*min-height:\s*var\(--touch-target\)", CSS)


def test_the_visually_hidden_class_keeps_the_live_region_available_to_screen_readers() -> None:
    block = re.search(r"\.visually-hidden\s*\{(.*?)\}", CSS, re.S).group(1)
    assert "position: absolute" in block and "display: none" not in block and "visibility: hidden" not in block


# ---- serving -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("path,content_type,text", [
    ("/static/ledger.js", "text/javascript; charset=utf-8", JS),
    ("/static/ledger.css", "text/css; charset=utf-8", CSS),
])
def test_the_ledger_files_are_served_with_the_strict_headers(web: TestClient, path: str, content_type: str, text: str) -> None:  # noqa: F811
    response = web.get(path)
    assert (response.status_code, response.headers["content-type"], response.text) == (200, content_type, text)
    assert response.headers["content-security-policy"] == pages.CONTENT_SECURITY_POLICY
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["cache-control"] == "no-cache"


def test_the_fixed_file_table_lists_exactly_the_ledger_files_among_the_statics() -> None:
    assert {"/static/ledger.js", "/static/ledger.css"} <= set(pages.FILES)
    assert not [p for p in pages.FILES if "ledger" in p and p not in {"/static/ledger.js", "/static/ledger.css"}]


def test_every_link_to_the_erp_page_opens_in_a_new_window() -> None:
    page = (STATIC / "index.html").read_text()
    links = re.findall(r'<a [^>]*href="/erp"[^>]*>', page)
    assert len(links) == 1 and all('target="_blank"' in l and 'rel="noopener"' in l for l in links)
    script = (STATIC / "ledger.js").read_text()
    assert 'link.setAttribute("target", "_blank")' in script and 'link.setAttribute("rel", "noopener")' in script
