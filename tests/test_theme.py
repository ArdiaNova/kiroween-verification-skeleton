"""core.theme: both modes load, a bad theme is rejected, the mascot state follows the Findings."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

from core.errors import PackError
from core.models import Finding
from core.theme import load_theme, mascot_state, parse_theme

ROOT = Path(__file__).parent.parent
THEME_FILES = [ROOT / "apps" / "receipt_checker" / "theme.json", ROOT / "packs" / "_template" / "theme.json"]


def good() -> dict:
    colors = {"background": "#ffffff", "text": "#000000", "accent": "#2563eb"}
    fonts = {"body": "system-ui, sans-serif"}
    return {
        "mode": {"plain": {"colors": dict(colors), "fonts": dict(fonts)},
                 "halloween": {"colors": dict(colors), "fonts": dict(fonts)}},
        "mascot": {"idle": "mascot/idle.svg", "success": "mascot/success.svg", "alert": "mascot/alert.svg"},
    }


def finding(severity: str = "error") -> Finding:
    return Finding(rule_id="r", severity=severity, message="m", evidence={})


@pytest.mark.parametrize("path", THEME_FILES, ids=lambda p: p.parent.name)
def test_both_modes_load_from_the_shipped_theme_files(path: Path) -> None:
    tokens = load_theme(path)
    assert tokens.mode.plain.colors["background"] != tokens.mode.halloween.colors["background"]
    assert set(tokens.mascot.model_dump()) == {"idle", "success", "alert"}


@pytest.mark.parametrize("missing", ["idle", "success", "alert"])
def test_a_theme_missing_a_mascot_state_is_rejected(missing: str) -> None:
    data = good()
    del data["mascot"][missing]
    with pytest.raises(PackError, match=missing):
        parse_theme(json.dumps(data))


def test_a_theme_missing_a_mode_is_rejected() -> None:
    data = good()
    del data["mode"]["halloween"]
    with pytest.raises(PackError, match="halloween"):
        parse_theme(json.dumps(data))


def test_modes_with_different_colors_are_rejected() -> None:
    data = good()
    del data["mode"]["halloween"]["colors"]["accent"]
    with pytest.raises(PackError, match="same colors"):
        parse_theme(json.dumps(data))


@pytest.mark.parametrize("color", ["red", "#fff", "#12345g", "#ffffff; x", "url(x)"])
def test_a_color_that_is_not_hex_is_rejected(color: str) -> None:
    data = good()
    data["mode"]["plain"]["colors"]["text"] = color
    data["mode"]["halloween"]["colors"]["text"] = color
    with pytest.raises(PackError, match="#rrggbb"):
        parse_theme(json.dumps(data))


@pytest.mark.parametrize("path", ["../x.svg", "/etc/x.svg", "mascot/idle.png", "http://x/y.svg", "a b.svg", ""])
def test_an_unsafe_mascot_path_is_rejected(path: str) -> None:
    data = good()
    data["mascot"]["idle"] = path
    with pytest.raises(PackError, match="idle"):
        parse_theme(json.dumps(data))


def test_a_font_that_could_break_out_of_css_is_rejected() -> None:
    data = good()
    data["mode"]["plain"]["fonts"]["body"] = "x; } body { display: none"
    with pytest.raises(PackError, match="font"):
        parse_theme(json.dumps(data))


def test_the_mascot_is_idle_before_a_result() -> None:
    assert mascot_state(None) == "idle"


def test_the_mascot_succeeds_with_no_finding() -> None:
    assert mascot_state([]) == "success"


@pytest.mark.parametrize("severity", ["error", "warning", "info"])
def test_the_mascot_alerts_with_a_finding_of_any_severity(severity: str) -> None:
    assert mascot_state([finding(severity)]) == "alert"


@given(st.lists(st.sampled_from(["error", "warning", "info"]), max_size=6))
def test_the_mascot_state_depends_only_on_whether_there_are_findings(severities: list[str]) -> None:
    state = mascot_state([finding(s) for s in severities])
    assert state == ("alert" if severities else "success")
