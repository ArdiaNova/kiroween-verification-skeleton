"""Runs static/app.js for real (in Node, against a tiny fake DOM) and checks what the page does.

The answers the fake fetch gives are captured from the real API, so the page is tested against
the shapes the server really sends. See page_harness.js. Skipped when node is not installed.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch

import adapters.web.pages as pages
import core.pack as pack_module
from adapters.web.app import create_app
from apps.repo_necromancer.sandbox import TestResult
from tests.fakes import FakeClock

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

HERE = Path(__file__).parent
STATIC = Path(pages.__file__).parent / "static"
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
LINE, CLEAN = "planted_line_sum_matches_subtotal_usd", "clean_usd"
REPO = "planted_timezone"
FAILED = [TestResult("test_claim_1", "failed", 200, "x=0", "AssertionError")]
HEALTH_GETS = ["GET /health", "GET /receipt_checker/samples"]
UNREACHABLE = "Could not reach the server. Check your connection and try again."
NO_BUTTON_DISABLED = {"read-button": True, "sample-button": False, "save-button": False, "approve-button": False,
                      "reject-button": False, "restart-button": False}  # reading is off on a server with no model


def prettify(key) -> str:
    words = str(key).replace("_", " ")
    return words[:1].upper() + words[1:]


def expected_fields(value, group=()) -> list[dict]:
    """The input fields the page should show for these claims, worked out independently of the script."""
    rows = []
    entries = value.items() if isinstance(value, dict) else [(str(i), v) for i, v in enumerate(value)]
    for key, child in entries:
        label = prettify(key) if isinstance(value, dict) else f"Item {int(key) + 1}"
        if isinstance(child, (dict, list)):
            rows += expected_fields(child, group + (label,))
        else:
            rows.append({"group": " > ".join(group), "label": label, "value": "" if child is None else str(child),
                         "placeholder": "(none)" if child is None else None})
    return rows


@pytest.fixture(scope="module")
def captured():
    """Real answers from the real API, for the page to replay."""
    saved = dict(pack_module._registry)
    try:
        web = TestClient(create_app(None, enabled_packs=["receipt_checker"], now=FakeClock(NOW)))
        health = web.get("/health").json()
        listing = web.get("/receipt_checker/samples").json()
        line = web.post(f"/receipt_checker/sample/{LINE}").json()
        clean = web.post(f"/receipt_checker/sample/{CLEAN}").json()
        rid = line["review_id"]
        edited = web.post(f"/review/{rid}/edit", json={"changes": {"total": "99.99"}}).json()
        record = web.post(f"/review/{rid}/approve").json()
        rejected = web.post(f"/review/{clean['review_id']}/reject").json()
        with patch("apps.repo_necromancer.sandbox.run_tests", return_value=FAILED):
            both = TestClient(create_app(None, enabled_packs=["receipt_checker", "repo_necromancer"], now=FakeClock(NOW)))
            two_health = both.get("/health").json()
            repo_listing = both.get("/repo_necromancer/samples").json()
            repo_review = both.post(f"/repo_necromancer/sample/{REPO}").json()
        yield {
            "two_health": two_health, "repo_listing": repo_listing, "repo_review": repo_review,
            "health": health, "listing": listing, "line": line, "clean": clean, "edited": edited, "record": record, "rejected": rejected,
            "review_id": rid,
        }
    finally:
        pack_module._registry.clear()
        pack_module._registry.update(saved)


@pytest.fixture(scope="module")
def report(captured, tmp_path_factory):
    rid = captured["review_id"]
    fixtures = {
        "names": {"line": LINE, "clean": CLEAN, "repo": REPO},
        "two_health": captured["two_health"],
        "review_id": rid,
        "responses": {
            "GET /health": {"status": 200, "body": captured["health"]},
            "GET /receipt_checker/samples": {"status": 200, "body": captured["listing"]},
            f"POST /receipt_checker/sample/{LINE}": {"status": 200, "body": captured["line"]},
            f"POST /receipt_checker/sample/{CLEAN}": {"status": 200, "body": captured["clean"]},
            "POST /receipt_checker/start": {"status": 200, "body": captured["clean"]},
            "GET /repo_necromancer/samples": {"status": 200, "body": captured["repo_listing"]},
            f"POST /repo_necromancer/sample/{REPO}": {"status": 200, "body": captured["repo_review"]},
            "POST /repo_necromancer/start": {"status": 200, "body": captured["repo_review"]},
            f"POST /review/{rid}/edit": {"status": 200, "body": captured["edited"]},
            f"POST /review/{rid}/approve": {"status": 200, "body": captured["record"]},
            f"POST /review/{rid}/reject": {"status": 200, "body": {"review_id": rid, "status": "rejected"}},
        },
    }
    path = tmp_path_factory.mktemp("harness") / "fixtures.json"
    path.write_text(json.dumps(fixtures), encoding="utf-8")
    result = subprocess.run(
        ["node", str(HERE / "page_harness.js"), str(STATIC / "index.html"), str(STATIC / "app.js"), str(path)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_no_scenario_crashed(report) -> None:
    crashed = {name: data["crashed"] for name, data in report.items() if "crashed" in data}
    assert not crashed, crashed
    assert len(report) >= 20


def test_the_real_reject_answer_has_the_shape_the_harness_replays(captured) -> None:
    assert captured["rejected"] == {"review_id": captured["clean"]["review_id"], "status": "rejected"}


# ---- start of the page -----------------------------------------------------------------------------


def test_a_server_without_a_model_offers_the_samples_and_turns_reading_off(report, captured) -> None:
    data = report["public_demo"]
    listing = captured["listing"]["samples"]
    assert data["requests"] == HEALTH_GETS
    usd = [s["name"] for s in listing if "idr" not in s["name"].split("_")]  # USD is the default choice
    assert len(listing) == 16 and data["optionCount"] == len(usd) + 1 == 9 and data["optionValues"] == ["", *usd]
    assert data["optionLabels"][0] == "Choose a sample"  # nothing is chosen at first
    assert data["selected"] == "" and data["preview"] == ""
    assert data["disabled"] == NO_BUTTON_DISABLED
    assert data["notice"] == "Reading your own receipts is not available on this server. Try a sample receipt below."
    assert (data["noticeClass"], data["noticeRole"], data["noticeHidden"]) == ("notice info", "status", False)
    assert (data["inputHidden"], data["reviewHidden"], data["doneHidden"]) == (False, True, True)


def test_the_sample_list_is_readable_and_marks_the_one_that_is_rejected_on_purpose(report, captured) -> None:
    labels = report["public_demo"]["optionLabels"]
    names = report["public_demo"]["optionValues"]
    assert labels[names.index(CLEAN)] == "Clean usd" and labels[names.index(LINE)] == "Planted line sum matches subtotal usd"
    assert [label for label in labels if label.endswith("(is rejected on purpose)")] == ["Unsupported currency eur (is rejected on purpose)"]


def test_choosing_a_sample_shows_its_printed_text(report, captured) -> None:
    text = next(s["text"] for s in captured["listing"]["samples"] if s["name"] == LINE)
    assert report["choosing_a_sample_shows_its_text"]["preview"] == text and "PANDREL MARKET" in text


def test_a_server_that_cannot_be_reached_at_start_shows_an_error(report) -> None:
    data = report["server_unreachable_at_start"]
    assert data["requests"] == ["GET /health"] and data["notice"] == UNREACHABLE
    assert (data["noticeClass"], data["noticeRole"]) == ("notice error", "alert")


def test_a_server_with_no_pack_enabled_says_so(report) -> None:
    data = report["no_packs"]
    assert data["notice"] == "No receipt type is enabled on this server." and data["noticeClass"] == "notice error"


def test_without_samples_the_sample_button_is_off(report) -> None:
    data = report["no_samples"]
    assert data["optionCount"] == 0 and data["disabled"]["sample-button"] is True


# ---- a review ------------------------------------------------------------------------------------------------


def test_a_sample_review_shows_the_finding_and_one_editable_field_per_value(report, captured) -> None:
    data, review = report["sample_review"], captured["line"]
    assert data["requests"] == [*HEALTH_GETS, f"POST /receipt_checker/sample/{LINE}"]
    assert (data["inputHidden"], data["reviewHidden"], data["focused"]) == (True, False, "review-heading")
    finding = review["findings"][0]
    assert (data["heading"], data["itemCount"], data["itemClass"], data["badge"]) == ("1 thing to check", 1, "finding severity-error", "\u2716 Error")
    assert finding["message"] in data["findingsText"] and "Evidence" in data["findingsText"] and '"line_total_sum": "19.99"' in data["findingsText"]
    assert data["fields"] == expected_fields(review["claims"])
    assert data["labelsMatch"] and data["uniqueIds"]


def test_the_fields_include_the_empty_ones_and_the_items(report) -> None:
    fields = {(f["group"], f["label"]): f for f in report["sample_review"]["fields"]}
    assert fields[("", "Other charges")] == {"group": "", "label": "Other charges", "value": "", "placeholder": "(none)"}
    assert fields[("", "Currency")]["value"] == "USD" and fields[("", "Total")]["value"] == "23.75"
    assert fields[("Items > Item 3", "Name")]["value"] == "Tape" and fields[("Items > Item 1", "Unit price")]["value"] == "2.50"


def test_a_review_without_findings_says_so_and_empty_lists_and_numbers_are_handled(report) -> None:
    data = report["a_review_with_an_empty_list_and_numbers"]
    assert data["findingsText"].startswith("\u2714 No problems found.")
    assert data["fields"] == [
        {"group": "", "label": "Store", "value": "S", "placeholder": None},
        {"group": "", "label": "Count", "value": "3", "placeholder": None},
        {"group": "Nested", "label": "Deep", "value": "", "placeholder": "(none)"},
    ]
    assert any("Items" in text and "(none)" in text for text in data["itemsGroupText"])


# ---- editing ----------------------------------------------------------------------------------------------------


def test_saving_sends_only_the_changed_values_trimmed_and_shows_the_rechecked_review(report, captured) -> None:
    data = report["edit_and_save"]
    assert data["edits"] == [{"changes": {"total": "99.99"}}]
    assert data["notice"] == "Changes saved. The checks ran again." and (data["noticeClass"], data["noticeRole"]) == ("notice success", "status")
    assert data["total"] == "99.99" and data["reviewHidden"] is False
    assert all(finding["message"] in data["findingsText"] for finding in captured["edited"]["findings"])


def test_clearing_a_value_sends_null_and_values_that_were_not_changed_are_not_sent(report) -> None:
    data = report["clearing_a_field_sends_null_and_untouched_fields_are_not_sent"]
    assert data["edits"] == [{"changes": {"tax": None}}]  # not the store (typed again, same), not the empty other_charges
    assert data["otherChargesShown"] == "" and data["placeholder"] == "(none)"


def test_saving_with_no_changes_says_so_and_sends_nothing(report) -> None:
    data = report["nothing_to_save"]
    assert data["requests"] == [*HEALTH_GETS, f"POST /receipt_checker/sample/{LINE}"] and data["notice"] == "There are no changes to save."


def test_approving_with_unsaved_changes_saves_and_rechecks_first_and_approves_only_on_the_next_press(report, captured) -> None:
    rid, data = captured["review_id"], report["approve_with_unsaved_changes_saves_them_first"]
    first, second = data["afterFirst"], data["afterSecond"]
    assert f"POST /review/{rid}/edit" in first["requests"] and f"POST /review/{rid}/approve" not in first["requests"]
    assert first["notice"] == "Your changes were saved and checked again. Look at the result, then press Approve." and first["reviewHidden"] is False
    assert second["requests"][-1] == f"POST /review/{rid}/approve" and (second["doneHidden"], second["reviewHidden"]) == (False, True)
    assert second["message"] == f"Saved as record {captured['record']['record_id']}. The audit trail has {len(captured['record']['audit'])} entries."


def test_approving_an_unchanged_review_goes_straight_to_done(report, captured) -> None:
    data = report["approve"]
    assert data["requests"][-1] == f"POST /review/{captured['review_id']}/approve" and "edit" not in " ".join(data["requests"])
    assert data["focused"] == "done-heading" and data["inputHidden"] is True and data["message"].startswith("Saved as record ")


# ---- rejecting, restarting ------------------------------------------------------------------------------------------


def test_rejecting_asks_first_then_discards(report, captured) -> None:
    data = report["reject_after_confirming"]
    assert data["requests"][-1] == f"POST /review/{captured['review_id']}/reject"
    assert data["message"] == "Discarded. Nothing was saved." and (data["doneHidden"], data["reviewHidden"]) == (False, True)


def test_saying_no_to_the_question_keeps_the_review_and_sends_nothing(report, captured) -> None:
    data = report["reject_is_cancelled_when_the_visitor_says_no"]
    assert not any(r.endswith("/reject") for r in data["requests"]) and (data["reviewHidden"], data["doneHidden"]) == (False, True)


def test_adding_another_receipt_goes_back_to_the_start_and_clears_the_form(report) -> None:
    data = report["restart"]
    assert (data["inputHidden"], data["reviewHidden"], data["doneHidden"], data["noticeHidden"]) == (False, True, True, True)
    assert data["text"] == ""


# ---- errors and busy -----------------------------------------------------------------------------------------------------


def test_an_error_from_the_server_is_shown_as_an_alert_and_the_page_stays_usable(report) -> None:
    data = report["server_error"]
    assert data["notice"] == "The model output did not match the schema." and (data["noticeClass"], data["noticeRole"]) == ("notice error", "alert")
    assert data["reviewHidden"] is True and data["inputHidden"] is False and data["disabled"] == NO_BUTTON_DISABLED


def test_a_lost_connection_during_an_action_shows_an_error_and_re_enables_the_buttons(report) -> None:
    data = report["server_unreachable_after_start"]
    assert data["notice"] == UNREACHABLE and data["noticeRole"] == "alert" and data["disabled"] == NO_BUTTON_DISABLED


def test_a_failed_live_read_shows_a_plain_message_and_a_try_again_button_that_sends_the_same_read(report) -> None:
    data = report["a_failed_live_read_offers_try_again"]
    failed = data["failed"]
    assert failed["notice"] == "The receipt could not be read this time. Nothing was saved.Try again"
    assert "schema" not in failed["notice"] and failed["noticeRole"] == "alert"
    assert failed["buttons"] == [{"label": "Try again", "type": "button"}]
    assert len(data["bodies"]) == 2 and data["bodies"][0] == data["bodies"][1]
    assert data["after"]["reviewHidden"] is False and data["after"]["noticeHidden"] is True


def test_an_input_error_from_the_server_has_no_try_again_button(report) -> None:
    assert report["a_rejected_input_does_not_offer_try_again"] == {"notice": "Pick a currency.", "buttons": 0}


def test_the_try_again_button_is_built_without_inline_handlers() -> None:
    source = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "Try again" in source and not re.search(r"onclick\s*=|setAttribute\(\s*[\"']on", source)


def test_a_double_click_sends_one_request(report) -> None:
    assert report["a_double_click_sends_one_request"]["sampleRequests"] == 1


# ---- reading a receipt (a server with a model) ----------------------------------------------------------------------------------


def test_text_and_the_chosen_currency_are_sent_trimmed(report) -> None:
    data = report["live_reading_with_text_and_a_currency"]
    assert data["before"]["noticeHidden"] is True and data["before"]["disabled"]["read-button"] is False
    assert data["bodies"] == [{"text": "Warung Selira  total 38.000", "currency": "IDR"}]
    assert data["after"]["reviewHidden"] is False


def test_usd_is_the_default_currency_and_is_sent(report) -> None:
    assert report["live_reading_with_the_default_currency"]["bodies"] == [{"text": "some receipt", "currency": "USD"}]


def test_nothing_or_both_is_refused_before_any_request(report) -> None:
    data = report["live_reading_needs_input"]
    assert data["neither"] == {"notice": "Add a photo or paste the receipt text.", "role": "alert"}
    assert data["both"]["notice"] == "Use either a photo or text, not both." and data["startRequests"] == 0


def test_a_photo_is_previewed_and_sent_as_base64_without_the_data_prefix(report) -> None:
    data = report["live_reading_a_photo"]
    assert data["preview"] == {"hidden": False, "src": "blob:test"}
    assert data["bodies"] == [{"image_base64": "QUJD", "currency": "USD"}]


def test_a_photo_of_the_wrong_type_or_size_is_refused_at_once_and_cleared(report) -> None:
    data = report["a_wrong_photo_is_refused_at_once"]
    assert [r["notice"] for r in data["results"]] == ["Use a PNG, JPEG or WebP photo.", "Use a PNG, JPEG or WebP photo."]
    assert all(r["filesLeft"] == 0 and r["previewHidden"] is True for r in data["results"])
    assert data["requests"] == ["GET /health", "GET /receipt_checker/samples"]


def test_a_photo_of_exactly_5_mb_is_accepted(report) -> None:
    assert report["a_photo_at_the_limit_is_accepted"] == {"noticeHidden": True, "previewHidden": False}


# ---- hostile content ----------------------------------------------------------------------------------------------------------------


def test_model_output_that_looks_like_html_is_shown_as_plain_text(report) -> None:
    data = report["hostile_model_output_is_shown_as_text"]
    assert data["store"] == "<img src=x onerror=alert(1)>" and data["firstItem"] == "<script>alert(2)</script>"
    assert "<b>bold</b> <img src=x onerror=alert(1)>" in data["findingsText"] and '"note": "<img src=x onerror=alert(1)>"' in data["findingsText"]
    assert set(data["createdTags"]) <= {"p", "h3", "ul", "li", "span", "details", "summary", "pre", "fieldset", "legend", "div", "label", "input", "option", "button"}
    assert not {"img", "script", "iframe", "b", "a", "style"} & set(data["createdTags"])


def test_an_unknown_severity_name_falls_back_to_info_and_cannot_pick_inherited_properties(report) -> None:
    data = report["hostile_model_output_is_shown_as_text"]  # the severity there is "constructor"
    assert data["itemClass"] == "finding severity-info" and data["badge"] == "\u2139 Info"


# ---- mascot and theme -----------------------------------------------------------------------------------
def test_the_mascot_is_idle_before_a_result(report) -> None:
    assert report["mascot_is_idle_before_a_result"]["mascot"]["src"] == "/static/mascot/idle.svg"


def test_the_mascot_alerts_with_any_finding(report, captured) -> None:
    data = report["mascot_alerts_when_there_are_findings"]
    assert captured["line"]["findings"] and data["findingCount"] == len(captured["line"]["findings"])
    assert data["mascot"]["src"] == "/static/mascot/alert.svg"


def test_the_mascot_succeeds_with_no_finding_and_is_idle_again_after_a_restart(report, captured) -> None:
    data = report["mascot_succeeds_when_there_are_no_findings"]
    assert captured["clean"]["findings"] == [] and data["noProblems"].startswith("\u2714 No problems found")
    assert data["mascot"]["src"] == "/static/mascot/success.svg"
    assert data["afterRestart"]["src"] == "/static/mascot/idle.svg"


def test_the_mascot_follows_the_findings_after_an_edit(report, captured) -> None:
    data = report["mascot_follows_the_findings_after_an_edit"]
    expected = "alert" if captured["edited"]["findings"] else "success"
    assert data["before"]["src"] == "/static/mascot/alert.svg"
    assert data["after"]["src"] == f"/static/mascot/{expected}.svg"


def test_the_theme_button_switches_to_halloween_and_back_without_a_request(report) -> None:
    data = report["the_theme_button_switches_modes_and_back"]
    assert [s["theme"] for s in data["states"]] == ["halloween", "plain", "halloween"]
    assert [s["pressed"] for s in data["states"]] == ["true", "false", "true"]
    assert [s["label"] for s in data["states"]][1:] == ["Halloween theme: off", "Halloween theme: on"]
    assert data["requests"] == HEALTH_GETS and data["disabled"] is False


# ---- more than one pack ---------------------------------------------------------------------------------
def test_one_pack_shows_no_chooser(report) -> None:
    data = report["one_pack_has_no_chooser"]
    assert data["chooserHidden"] is True and data["options"] == ["receipt_checker"]


def test_two_packs_show_a_chooser_that_starts_on_the_first_pack(report, captured) -> None:
    data = report["two_packs_show_a_chooser_that_starts_on_the_first"]
    assert captured["two_health"]["packs"] == ["receipt_checker", "repo_necromancer"]
    assert data["chooserHidden"] is False and data["selected"] == "receipt_checker"
    assert data["values"] == ["receipt_checker", "repo_necromancer"]
    assert data["labels"] == ["Receipt Checker", "RepoNecromancer"]
    assert data["requests"] == ["GET /health", "GET /receipt_checker/samples"]
    assert data["words"]["title"] == "Receipt Checker" and data["words"]["photoHidden"] is False
    assert data["words"]["currencyHidden"] is False


def test_choosing_the_second_pack_changes_the_words_inputs_and_samples(report, captured) -> None:
    data = report["choosing_the_second_pack_changes_the_words_inputs_and_samples"]
    assert data["requests"] == ["GET /health", "GET /receipt_checker/samples", "GET /repo_necromancer/samples"]
    words = data["words"]
    assert words["title"] == words["documentTitle"] == "RepoNecromancer"
    assert words["readButton"] == "Check function" and words["sampleButton"] == "Try with a sample function"
    assert words["restartButton"] == "Add another function" and words["samplesHeading"] == "No function at hand?"
    assert "receipt" not in " ".join(str(v).lower() for v in words.values())
    assert words["photoHidden"] is True and words["currencyHidden"] is True
    names = [s["name"] for s in captured["repo_listing"]["samples"]]
    assert data["sampleValues"] == ["", *names] and len(names) == 3
    assert data["preview"] == ""  # nothing is shown until a sample is chosen
    assert "Try a sample function" in data["notice"] and data["disabled"]["sample-button"] is False


def test_a_sample_of_the_second_pack_runs_through_its_own_route(report, captured) -> None:
    data = report["a_sample_of_the_second_pack_runs_through_its_own_route"]
    assert data["requests"][-1] == f"POST /repo_necromancer/sample/{REPO}"
    assert "/receipt_checker/sample/" not in " ".join(data["requests"])
    assert data["reviewHidden"] is False and data["inputHidden"] is True
    assert "Smallest counterexample: x=0" in data["findingsText"] and data["itemClass"] == "finding severity-error"
    labels = [field["label"] for field in data["fields"]]
    assert "Source" in labels and "Description" in labels and "Statement" in labels
    assert data["mascotSrc"] == "/static/mascot/alert.svg"
    assert captured["repo_review"]["pack"] == "repo_necromancer"


def test_reading_with_the_second_pack_sends_only_the_text(report) -> None:
    data = report["reading_with_the_second_pack_sends_only_text"]
    assert data["paths"] == ["/repo_necromancer/start"]
    assert data["bodies"] == [{"text": "def f(x): return x"}]  # no currency, no photo, no error about both
    assert data["reviewHidden"] is False


def test_the_second_pack_asks_for_its_own_input_and_confirms_in_its_own_words(report) -> None:
    data = report["the_second_pack_asks_for_its_own_input_and_confirms_in_its_own_words"]
    assert data["message"] == "Paste the description and the function." and data["startRequests"] == 0
    assert data["asked"] == "Discard this function? Nothing will be saved."


def test_switching_back_restores_the_first_pack_and_clears_the_input(report) -> None:
    data = report["switching_back_restores_the_first_pack_and_clears_the_input"]
    assert data["again"] == data["first"] and data["text"] == ""
    assert data["requests"][-1] == "GET /receipt_checker/samples"


# ---- events for the ledger sheet -------------------------------------------------------------------------
def test_approving_dispatches_one_receipt_approved_event_with_the_record_id_pack_and_store(report, captured) -> None:
    data = report["approve_dispatches_one_receipt_approved_event"]
    record = captured["record"]
    assert [e["type"] for e in data["beforeApprove"]] == ["pack-selected"]
    approved = [e for e in data["events"] if e["type"] == "receipt-approved"]
    assert approved == [{"type": "receipt-approved", "detail": {"recordId": record["record_id"], "pack": "receipt_checker",
                                                              "store": record["claims"]["store"]}}]
    assert record["pack"] == "receipt_checker" and record["claims"]["store"]


def test_the_page_makes_no_ledger_request_itself(report) -> None:
    for name in ("approve_dispatches_one_receipt_approved_event", "approve", "public_demo"):
        assert not any("/api/erp" in request for request in report[name]["requests"])


def test_unsaved_changes_dispatch_no_approval_until_the_approve_goes_through(report) -> None:
    data = report["approve_with_unsaved_changes_dispatches_no_event_until_it_is_approved"]
    assert (data["afterFirst"], data["afterSecond"]) == (0, 1)


def test_a_failed_approve_dispatches_no_approval(report) -> None:
    assert report["a_failed_approve_dispatches_nothing"]["approvedEvents"] == 0


def test_loading_a_pack_dispatches_pack_selected(report) -> None:
    assert report["start_dispatches_pack_selected_for_the_first_pack"]["events"] == [{"type": "pack-selected", "detail": {"pack": "receipt_checker"}}]
    events = report["choosing_a_pack_dispatches_pack_selected"]["events"]
    assert [e["detail"]["pack"] for e in events] == ["receipt_checker", "repo_necromancer"] and {e["type"] for e in events} == {"pack-selected"}


def test_saving_rejecting_and_restarting_dispatch_nothing(report) -> None:
    data = report["review_actions_other_than_approve_dispatch_nothing"]
    assert (data["afterSave"], data["extra"]) == (0, 0)
    assert any(r.endswith("/reject") for r in data["requests"])


def test_the_camera_button_shows_only_on_a_touch_screen(report) -> None:
    assert report["the_camera_button_shows_only_on_a_touch_screen"] == {"laptop": True, "phone": False, "unknown": True}


def test_a_large_camera_photo_is_shrunk_to_a_jpeg_and_sent(report) -> None:
    data = report["taking_a_photo_is_shrunk_and_sent"]
    assert data["shot"] == {"opened": 1, "noticeHidden": True, "previewHidden": False, "shrunk": [{"width": 2000, "height": 1500}]}
    assert data["bodies"] == [{"image_base64": "U01BTEw=", "currency": "USD"}]


def test_a_heic_camera_photo_is_sent_as_jpeg(report) -> None:
    data = report["a_heic_camera_photo_becomes_jpeg"]
    assert data["shrunk"] == 1 and data["bodies"] == [{"image_base64": "U01BTEw=", "currency": "USD"}]


def test_a_photo_that_cannot_be_decoded_is_refused_and_cleared(report) -> None:
    data = report["a_photo_that_cannot_be_decoded_is_refused"]
    assert data == {"notice": "The photo could not be read.", "previewHidden": True, "cameraValue": ""}


def test_a_small_photo_is_sent_unchanged(report) -> None:
    data = report["a_small_photo_is_sent_unchanged"]
    assert data["shrunk"] == 0 and data["bodies"] == [{"image_base64": "QUJD", "currency": "USD"}]


def test_the_sample_list_shows_only_the_chosen_currency(report, captured) -> None:
    data = report["switching_the_currency_switches_the_samples"]
    names = [s["name"] for s in captured["listing"]["samples"]]
    assert data["idr"]["values"] == ["", *[n for n in names if "usd" not in n.split("_")]]  # IDR samples and the EUR one
    assert not any("usd" in n.split("_") for n in data["idr"]["values"]) and "unsupported_currency_eur" in data["idr"]["values"]
    assert data["idr"]["selected"] == "" and data["idr"]["preview"] == ""  # switching clears the choice
    assert data["usd"] == ["", *[n for n in names if "idr" not in n.split("_")]]
    assert "clean_idr_service_charge" in data["idr"]["values"] and "clean_idr_service_charge" not in data["usd"]
    assert "clean_usd_discount" in data["usd"] and "clean_usd_discount" not in data["idr"]["values"]
    assert data["requests"] == HEALTH_GETS  # switching asks the server for nothing


def test_nothing_is_shown_or_sent_until_a_sample_is_chosen(report) -> None:
    data = report["trying_a_sample_before_choosing_one"]
    assert data["before"] == {"previewHidden": True, "selected": ""}
    assert (data["notice"], data["role"], data["sampleRequests"]) == ("Choose a sample first.", "alert", 0)


def test_a_photo_over_3_mb_is_shrunk_so_it_fits_a_hosts_request_limit(report) -> None:
    data = report["a_photo_just_over_3_mb_is_shrunk"]
    assert data["shrunk"] == 1 and data["bodies"] == [{"image_base64": "U01BTEw=", "currency": "USD"}]


def test_answers_from_the_host_get_plain_messages(report) -> None:
    assert report["host_errors_get_plain_messages"]["notices"] == [
        "Reading took too long. Try again, or try a sample receipt.Try again",  # the button's label follows the text
        "The photo is too large to send. Use a smaller photo.",  # not retryable: no button
        "The server is busy. Try again in a minute.Try again",
        "The server could not handle the request (500).Try again",
    ]


def test_the_review_says_which_model_read_it_and_that_rules_checked_it(report) -> None:
    data = report["the_review_says_who_read_it"]
    assert data["seenWhileReading"].startswith("Reading your receipt\u2026 ")
    assert data["after"]["hidden"] is False and data["after"]["noticeHidden"] is True
    assert data["after"]["readBy"].startswith("Read by gemini-test in ") and data["after"]["readBy"].endswith(
        "The numbers were checked by rules, not by the model.")
    assert data["sampleLine"] == "Sample: a recorded model answer, checked by the rules just now."


def test_clearing_text_numbers_and_dates_and_changing_the_item_list(report) -> None:
    data = report["editing_values_and_the_item_list"]
    save, remove, add = data["edits"]
    assert save == {"store": "", "tax": None, "date": "2026-06-02T00:00:00Z"}  # text stays text, a day gets midnight UTC
    b2 = {"name": "B2", "quantity": "2", "unit_price": "1.00", "line_total": "2.00"}
    assert remove == {"items": [b2]}  # the pending name edit is kept inside the new list
    assert add["items"][-1] == {"name": "", "quantity": "0", "unit_price": "0", "line_total": "0"} and len(add["items"]) == 3
    assert data["inputmode"] == "decimal"


def test_the_review_shows_what_was_read_flags_the_field_and_offers_the_rules_fix(report, captured) -> None:
    data = report["the_review_shows_its_work"]
    text = next(s["text"] for s in captured["listing"]["samples"] if s["name"] == LINE)
    assert data["shown"] == {"sourceHidden": False, "text": text, "photoHidden": True}
    assert data["flagged"] == ["Subtotal"] and "Look at: Subtotal" in data["findingsText"]
    assert data["label"] == "Use Subtotal 19.99"
    assert data["edits"] == [{"subtotal": "19.99"}]
