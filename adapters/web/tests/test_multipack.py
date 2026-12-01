"""The web app with both packs enabled: RepoNecromancer samples run through the same routes."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import core.pack as pack_module
from adapters.web.app import create_app
from apps.repo_necromancer.sandbox import TestResult, docker_available
from apps.repo_necromancer.samples import generate
from tests.fakes import FakeClock

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
PACKS = ["receipt_checker", "repo_necromancer"]
NAMES = sorted(generate.SAMPLES)
FAILED = [TestResult("test_claim_1", "failed", 200, "x=0", "AssertionError")]


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


def web() -> TestClient:
    return TestClient(create_app(None, enabled_packs=PACKS, now=FakeClock(NOW)))


def test_the_app_starts_with_both_packs_and_health_lists_them() -> None:
    assert web().get("/health").json() == {"status": "ok", "live_extraction": False, "packs": PACKS}


def test_the_listing_has_the_three_samples_with_their_text() -> None:
    listing = web().get("/repo_necromancer/samples").json()["samples"]
    assert [s["name"] for s in listing] == NAMES and len(NAMES) == 3
    for item in listing:
        assert item["text"].startswith(generate.SAMPLES[item["name"]][0])
        assert item["expected_rejection"] is False


@pytest.mark.parametrize("name", NAMES)
def test_each_sample_runs_through_its_route_and_gives_the_expected_findings(name) -> None:
    with patch("apps.repo_necromancer.sandbox.run_tests", return_value=FAILED) as run:
        response = web().post(f"/repo_necromancer/sample/{name}")
    assert response.status_code == 200
    body = response.json()
    assert body["pack"] == "repo_necromancer" and body["claims"]["claims"][0]["id"] == "c1"
    (finding,) = body["findings"]
    assert finding["rule_id"] == "claim_test" and finding["severity"] == "error"
    assert finding["evidence"]["counterexample"] == "x=0"
    assert run.call_args.args[0] == body["claims"]["source"]


@pytest.mark.skipif(not docker_available(), reason="Docker or the sandbox image is not available")
@pytest.mark.parametrize("name, counterexample", [("planted_rounding", "x=-1.0"), ("planted_timezone", "x=0"),
                                                  ("planted_empty_input", "x=''")])
def test_each_sample_finds_its_planted_bug_in_the_real_sandbox(name, counterexample) -> None:
    body = web().post(f"/repo_necromancer/sample/{name}").json()
    assert [f["evidence"]["counterexample"] for f in body["findings"]] == [counterexample]


def test_a_sandbox_problem_is_reported_as_a_failed_check_not_a_crash() -> None:
    with patch("apps.repo_necromancer.sandbox.docker_available", return_value=False), \
         patch("apps.repo_necromancer.sandbox.recorded_results", return_value=None):
        response = web().post("/repo_necromancer/sample/planted_timezone")
    assert response.status_code == 422 and response.json()["stage"] == "verify"


def test_without_docker_a_sample_shows_its_recorded_run_and_says_so() -> None:
    with patch("apps.repo_necromancer.sandbox.docker_available", return_value=False):
        response = web().post("/repo_necromancer/sample/planted_timezone")
    (finding,) = response.json()["findings"]
    assert response.status_code == 200 and finding["evidence"]["recorded_run"] is True and "x=0" in finding["message"]


def test_the_receipt_samples_still_work_next_to_the_second_pack() -> None:
    app = web()
    assert app.post("/receipt_checker/sample/clean_usd").json()["findings"] == []
    assert app.get("/receipt_checker/samples").status_code == 200


def test_the_second_pack_is_off_without_a_model_and_an_unlisted_pack_is_not_found() -> None:
    app = web()
    assert app.post("/repo_necromancer/start", json={"text": "def f(): pass"}).status_code == 503
    assert app.post("/other_pack/sample/x").status_code == 404
