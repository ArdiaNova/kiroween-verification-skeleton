"""Ownership by browser cookie, rate limits by client IP."""
from __future__ import annotations

from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from starlette.requests import Request

from adapters.web.inputs import VISITOR_COOKIE, owner_id
from adapters.web.tests.test_routes import ALICE_IP, CLEAN_IDR, browser, build_ctx, make_app
from core.limits import Limits


def opened(app, ip: str = ALICE_IP) -> TestClient:
    """A browser that loaded the page, so it has its cookie."""
    client = browser(app, ip)
    assert client.get("/").status_code == 200
    return client


def approve_sample(client: TestClient) -> str:
    review = client.post("/receipt_checker/sample/clean_usd").json()
    return client.post(f"/review/{review['review_id']}/approve").json()["record_id"]


def test_the_page_sets_an_http_only_lax_cookie_once() -> None:
    client = browser(make_app(None))
    first = client.get("/")
    header = first.headers["set-cookie"]
    assert header.startswith(VISITOR_COOKIE + "=") and "HttpOnly" in header and "SameSite=lax" in header
    assert "Secure" not in header  # plain http: a Secure cookie would be dropped on a LAN address
    assert "set-cookie" not in client.get("/").headers and "set-cookie" not in client.get("/erp").headers


def test_the_cookie_is_secure_behind_https() -> None:
    header = browser(make_app(None)).get("/", headers={"X-Forwarded-Proto": "https"}).headers["set-cookie"]
    assert "Secure" in header


def test_two_browsers_behind_the_same_ip_have_their_own_ledgers() -> None:
    app = make_app(None)
    first, second = opened(app), opened(app)
    record = approve_sample(first)
    assert [l["record_id"] for l in first.get("/api/erp/ledger").json()["lines"]][:1] == [record]
    assert second.get("/api/erp/ledger").json()["lines"] == []
    assert second.get(f"/api/erp/records/{record}/audit").status_code == 404


def test_a_browser_keeps_its_ledger_when_its_ip_changes() -> None:
    app = make_app(None)
    home = opened(app, ALICE_IP)
    record = approve_sample(home)
    mobile = browser(app, "10.9.9.9")
    mobile.cookies.set(VISITOR_COOKIE, home.cookies[VISITOR_COOKIE])
    assert [l["record_id"] for l in mobile.get("/api/erp/ledger").json()["lines"]][:1] == [record]


def test_the_rate_limit_counts_the_ip_so_clearing_cookies_does_not_reset_it() -> None:
    ctx, _ = build_ctx([CLEAN_IDR, CLEAN_IDR], limits=Limits(1, 100))
    app = make_app(ctx)
    assert opened(app).post("/receipt_checker/start", json={"text": "x"}).status_code == 200
    assert opened(app).post("/receipt_checker/start", json={"text": "x"}).status_code == 429  # a new cookie, the same IP


def test_a_client_without_cookies_is_still_told_apart_by_ip() -> None:
    app = make_app(None)
    script = browser(app)  # never loads the page
    review = script.post("/receipt_checker/sample/clean_usd").json()
    assert script.post(f"/review/{review['review_id']}/approve").status_code == 200


def test_a_bad_cookie_is_ignored_and_replaced() -> None:
    client = browser(make_app(None))
    client.cookies.set(VISITOR_COOKIE, "not a token")
    assert client.get("/").headers["set-cookie"].startswith(VISITOR_COOKIE + "=")


def _request(cookie: str | None) -> Request:
    headers = [(b"cookie", f"{VISITOR_COOKIE}={cookie}".encode())] if cookie is not None else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": ("1.2.3.4", 1), "query_string": b""})


@given(st.text(alphabet=st.characters(min_codepoint=33, max_codepoint=126, exclude_characters=";,\"\\"), max_size=40))
def test_owner_is_the_cookie_only_for_a_well_formed_token(cookie: str) -> None:
    owner = owner_id(_request(cookie), None)
    well_formed = len(cookie) == 22 and all(c.isalnum() or c in "-_" for c in cookie) and cookie.isascii()
    assert owner == (f"browser:{cookie}" if well_formed else "1.2.3.4")
