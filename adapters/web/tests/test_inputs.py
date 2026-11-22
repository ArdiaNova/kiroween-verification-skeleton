import base64
import subprocess
import sys
import types
from importlib.util import find_spec
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from starlette.requests import Request

import adapters.web as web_package
import core.pack as pack_module
from adapters.web import __main__ as web_main
from adapters.web.app import DEFAULT_PACKS, parse_enabled_packs, settings_from_env
from adapters.web.inputs import MAX_IMAGE_BYTES, MAX_VISITOR_ID_CHARS, WebError, decode_image, looks_like_image, visitor_id_from

ROOT = Path(web_package.__file__).parents[2]
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 16
WEBP = b"RIFF" + b"\x1a\x00\x00\x00" + b"WEBP" + b"VP8 " + b"\x00" * 8


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


@pytest.fixture(autouse=True)
def clean_registry():
    saved = dict(pack_module._registry)
    pack_module._registry.clear()
    yield
    pack_module._registry.clear()
    pack_module._registry.update(saved)


# ---- decode_image ---------------------------------------------------------------------------


@pytest.mark.parametrize("data", [PNG, JPEG, WEBP], ids=["png", "jpeg", "webp"])
def test_valid_images_decode_to_the_same_bytes(data: bytes) -> None:
    assert decode_image(b64(data)) == data and looks_like_image(data)


def test_the_size_limit_is_5_mb_decoded_and_the_boundary_is_exact() -> None:
    assert MAX_IMAGE_BYTES == 5 * 1024 * 1024
    at_limit = PNG + b"\x00" * (MAX_IMAGE_BYTES - len(PNG))
    assert len(decode_image(b64(at_limit))) == MAX_IMAGE_BYTES
    for too_big in (at_limit + b"\x00", at_limit + b"\x00" * 100_000):
        with pytest.raises(WebError, match="too large") as err:
            decode_image(b64(too_big))
        assert (err.value.status, err.value.stage) == (422, "start")


def test_a_huge_string_is_refused_before_it_is_decoded() -> None:
    with pytest.raises(WebError, match="too large"):
        decode_image("A" * 50_000_000)


@pytest.mark.parametrize("bad", ["not base64!!", "abc", "A", "AAAAA", "YWJj\n", " YWJj", "YW Jj", "YWJj=", "YWJj==", "YWJjZB==", "data:image/png;base64,AAAA",
                                 "\u00e9\u00e9\u00e9\u00e9", "\x00\x00\x00\x00", "iVBORw0K-_8=", "iVBO Rw0K"])
def test_strict_base64_refuses_anything_that_is_not_exactly_base64(bad: str) -> None:
    with pytest.raises(WebError, match="not valid base64") as err:
        decode_image(bad)
    assert (err.value.status, err.value.stage) == (422, "start")


@pytest.mark.parametrize(
    "data", [b"", b"GIF89a....", b"%PDF-1.7", b"hello", b"PK\x03\x04", b"<svg/>", b"RIFF\x00\x00\x00\x00WAVEfmt ", b"RIFF\x00\x00\x00\x00WEB",
             b"\x89PNG", b"\x89PNG\r\n\x1a", b"\xff\xd8", b"BM\x00\x00"],
)
def test_the_first_bytes_must_be_png_jpeg_or_webp(data: bytes) -> None:
    with pytest.raises(WebError, match="PNG, JPEG, or WebP") as err:
        decode_image(b64(data))
    assert err.value.status == 422 and not looks_like_image(data)


@settings(max_examples=150, deadline=None)
@given(st.one_of(st.text(max_size=120), st.binary(max_size=120).map(b64)))
def test_decode_image_either_returns_an_image_or_raises_a_422_web_error(value: str) -> None:
    try:
        data = decode_image(value)
    except WebError as exc:
        assert (exc.status, exc.stage) == (422, "start") and exc.message
    else:
        assert looks_like_image(data)


@settings(max_examples=100, deadline=None)
@given(st.sampled_from([b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"RIFF\x04\x00\x00\x00WEBP"]), st.binary(max_size=400))
def test_any_image_with_a_valid_start_survives_the_round_trip(prefix: bytes, tail: bytes) -> None:
    assert decode_image(b64(prefix + tail)) == prefix + tail


# ---- the visitor id ---------------------------------------------------------------------------


def make_request(headers=(), client: tuple[str, int] | None = ("203.0.113.9", 4321)) -> Request:
    scope = {"type": "http", "method": "POST", "path": "/", "client": client,
             "headers": [(name.lower().encode(), value.encode("latin-1")) for name, value in headers]}
    return Request(scope)


def test_forwarding_headers_are_ignored_unless_one_is_trusted() -> None:
    request = make_request([("X-Forwarded-For", "1.1.1.1"), ("X-Real-IP", "2.2.2.2"), ("Forwarded", "for=3.3.3.3")])
    assert visitor_id_from(request, None) == "203.0.113.9"
    assert visitor_id_from(request, "") == "203.0.113.9"


def test_the_rightmost_entry_of_the_trusted_header_is_used() -> None:
    request = make_request([("X-Forwarded-For", "1.1.1.1, 2.2.2.2 ,3.3.3.3")])
    assert visitor_id_from(request, "X-Forwarded-For") == "3.3.3.3"
    assert visitor_id_from(request, "x-forwarded-for") == "3.3.3.3"
    assert visitor_id_from(request, "X-Real-IP") == "203.0.113.9"  # another header is not trusted


@pytest.mark.parametrize("value", ["", " ", ",", " , , ", ",,"])
def test_an_empty_trusted_header_falls_back_to_the_socket_address(value: str) -> None:
    assert visitor_id_from(make_request([("X-Forwarded-For", value)]), "X-Forwarded-For") == "203.0.113.9"
    assert visitor_id_from(make_request(), "X-Forwarded-For") == "203.0.113.9"


def test_trailing_commas_and_spaces_do_not_hide_the_rightmost_real_entry() -> None:
    assert visitor_id_from(make_request([("X-Forwarded-For", "1.1.1.1, 4.4.4.4, ,")]), "X-Forwarded-For") == "4.4.4.4"


def test_repeated_header_lines_count_as_one_list_in_order() -> None:
    request = make_request([("X-Forwarded-For", "1.1.1.1, 2.2.2.2"), ("X-Forwarded-For", "5.5.5.5")])
    assert visitor_id_from(request, "X-Forwarded-For") == "5.5.5.5"


def test_an_overlong_entry_is_not_used() -> None:
    request = make_request([("X-Forwarded-For", "1.1.1.1, " + "a" * (MAX_VISITOR_ID_CHARS + 1))])
    assert visitor_id_from(request, "X-Forwarded-For") == "203.0.113.9"
    ok = make_request([("X-Forwarded-For", "a" * MAX_VISITOR_ID_CHARS)])
    assert visitor_id_from(ok, "X-Forwarded-For") == "a" * MAX_VISITOR_ID_CHARS


def test_without_a_socket_address_the_visitor_is_unknown() -> None:
    assert visitor_id_from(make_request(client=None), None) == "unknown"


@settings(max_examples=120, deadline=None)
@given(st.lists(st.text(alphabet="0123456789abcdef.: ", max_size=20), max_size=6), st.sampled_from([", ", ",", " , "]))
def test_the_rightmost_non_empty_entry_wins_and_the_header_is_ignored_when_not_trusted(entries: list[str], separator: str) -> None:
    request = make_request([("X-Forwarded-For", separator.join(entries))])
    real = [entry.strip() for entry in entries if entry.strip()]
    assert visitor_id_from(request, "X-Forwarded-For") == (real[-1] if real else "203.0.113.9")
    assert visitor_id_from(request, None) == "203.0.113.9"


# ---- settings ------------------------------------------------------------------------------------


def test_the_default_allowlist_is_the_receipt_pack() -> None:
    assert DEFAULT_PACKS == "receipt_checker"
    assert parse_enabled_packs(None) == ("receipt_checker",)
    assert settings_from_env({}).enabled_packs == ("receipt_checker",) and settings_from_env({}).trusted_proxy_header is None


def test_the_allowlist_is_split_trimmed_and_deduplicated_in_order() -> None:
    assert parse_enabled_packs(" receipt_checker , repo_necromancer,receipt_checker,, ") == ("receipt_checker", "repo_necromancer")
    assert parse_enabled_packs("receipt_checker\n") == ("receipt_checker",)  # a trailing newline from an env file is trimmed


@pytest.mark.parametrize("raw", ["", " , ", "../x", "os.path", "Os", "a b", "9pack", "a-b", "x/y", "receipt_checker;os", "\u00e9", "a" * 65])
def test_an_invalid_allowlist_stops_startup(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_enabled_packs(raw)


def test_settings_read_the_environment() -> None:
    env = {"ENABLED_PACKS": "receipt_checker", "TRUSTED_PROXY_HEADER": "X-Forwarded-For"}
    assert settings_from_env(env).trusted_proxy_header == "X-Forwarded-For"
    assert settings_from_env({"TRUSTED_PROXY_HEADER": ""}).trusted_proxy_header is None


@pytest.mark.parametrize("header", ["bad header", "x:y", "x\ny", "a" * 65, "x_y", "\u00e9"])
def test_an_invalid_trusted_header_name_stops_startup(header: str) -> None:
    with pytest.raises(ValueError, match="TRUSTED_PROXY_HEADER"):
        settings_from_env({"TRUSTED_PROXY_HEADER": header})


# ---- python -m adapters.web ----------------------------------------------------------------------


def test_main_says_so_when_uvicorn_is_not_installed(monkeypatch, capsys) -> None:
    monkeypatch.setitem(sys.modules, "uvicorn", None)
    assert web_main.main({}) == 1
    assert "uvicorn is not installed" in capsys.readouterr().err


def test_main_runs_the_app_with_uvicorn_when_it_is_installed(monkeypatch, capsys) -> None:
    runs = []
    fake = types.ModuleType("uvicorn")
    fake.run = lambda app, host, port: runs.append((app, host, port))
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    assert web_main.main({"WEB_PORT": "9001", "TRUSTED_PROXY_HEADER": "X-Forwarded-For"}) == 0
    (app, host, port), = runs
    assert (host, port) == ("127.0.0.1", 9001)
    body = TestClient(app).get("/health").json()
    assert body == {"status": "ok", "live_extraction": False, "packs": ["receipt_checker"]}
    assert "LLM_API_KEY is not set" in capsys.readouterr().out


def test_main_uses_gemini_when_an_api_key_is_set(monkeypatch, tmp_path, capsys) -> None:
    runs = []
    fake = types.ModuleType("uvicorn")
    fake.run = lambda app, host, port: runs.append(app)
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    env = {"LLM_API_KEY": "k", "LLM_MODEL": "m1", "DATABASE_URL": f"sqlite:///{tmp_path}/t.db"}
    assert web_main.main(env) == 0
    assert TestClient(runs[0]).get("/health").json()["live_extraction"] is True
    assert "Gemini model m1" in capsys.readouterr().out


def test_main_listens_on_localhost_port_8000_by_default(monkeypatch) -> None:
    runs = []
    fake = types.ModuleType("uvicorn")
    fake.run = lambda app, host, port: runs.append((host, port))
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    assert web_main.main({}) == 0 and runs == [("127.0.0.1", 8000)]


@pytest.mark.parametrize("env", [{"WEB_PORT": "0"}, {"WEB_PORT": "70000"}, {"WEB_PORT": "abc"}, {"WEB_PORT": "-1"},
                                 {"ENABLED_PACKS": "../x"}, {"ENABLED_PACKS": "nonexistent_pack"}, {"TRUSTED_PROXY_HEADER": "bad header"}])
def test_main_reports_a_bad_setting_and_does_not_start(monkeypatch, capsys, env: dict) -> None:
    runs = []
    fake = types.ModuleType("uvicorn")
    fake.run = lambda *args, **kwargs: runs.append(args)
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    assert web_main.main(env) == 2 and runs == []
    assert "Configuration error" in capsys.readouterr().err


@pytest.mark.skipif(find_spec("uvicorn") is not None, reason="uvicorn is installed, so the server would start")
def test_python_dash_m_adapters_web_exits_with_a_clear_message_without_uvicorn() -> None:
    result = subprocess.run([sys.executable, "-m", "adapters.web"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1 and "uvicorn is not installed" in result.stderr and "Traceback" not in result.stderr


@pytest.mark.parametrize("value", ["0", "abc", "-1"])
def test_main_reports_a_bad_rate_limit_and_does_not_start(monkeypatch, capsys, value) -> None:
    runs = []
    fake = types.ModuleType("uvicorn")
    fake.run = lambda app, host, port: runs.append(app)
    monkeypatch.setitem(sys.modules, "uvicorn", fake)
    assert web_main.main({"LLM_API_KEY": "k", "DATABASE_URL": "sqlite://", "RATE_LIMIT_PER_VISITOR": value}) == 2
    assert "Configuration error" in capsys.readouterr().err and runs == []
