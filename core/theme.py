"""Load and check theme tokens, and pick the mascot state.

A theme file holds two modes (plain and halloween) and three mascot images (idle,
success, alert). The file is data for an adapter, so it is checked here once: colors
must be six-digit hex values, fonts must be plain font lists, and mascot paths must be
short relative .svg paths. An adapter can then use the values without escaping them.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from core.errors import PackError
from core.models import Finding, ThemeTokens

MascotState = Literal["idle", "success", "alert"]
MODES = ("plain", "halloween")
_COLOR = re.compile(r"#[0-9a-fA-F]{6}")
_FONT = re.compile(r"[A-Za-z0-9 ,'\"_-]{1,200}")
_MASCOT_PATH = re.compile(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\.svg")


def mascot_state(findings: Sequence[Finding] | None) -> MascotState:
    """idle before a result (None), alert with any Finding, success with none."""
    if findings is None:
        return "idle"
    return "alert" if len(findings) > 0 else "success"


def validate_theme(tokens: ThemeTokens) -> ThemeTokens:
    """Return the tokens if they are safe to use, else raise PackError."""
    plain, halloween = tokens.mode.plain, tokens.mode.halloween
    if set(plain.colors) != set(halloween.colors) or set(plain.fonts) != set(halloween.fonts):
        raise PackError("theme: both modes must define the same colors and fonts")
    for mode in MODES:
        theme = getattr(tokens.mode, mode)
        for name, value in theme.colors.items():
            if not _COLOR.fullmatch(value):
                raise PackError(f"theme: color {name!r} in {mode} must look like #rrggbb")
        for name, value in theme.fonts.items():
            if not _FONT.fullmatch(value):
                raise PackError(f"theme: font {name!r} in {mode} has characters that are not allowed")
    for state, path in tokens.mascot.model_dump().items():
        if not _MASCOT_PATH.fullmatch(path):
            raise PackError(f"theme: mascot {state!r} must be a relative .svg path, got {path!r}")
    return tokens


def parse_theme(text: str) -> ThemeTokens:
    """Parse theme JSON. A missing mascot state or a bad value raises PackError."""
    try:
        tokens = ThemeTokens.model_validate_json(text)
    except ValidationError as exc:
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in exc.errors())
        raise PackError(f"theme: invalid or missing: {fields}") from exc
    return validate_theme(tokens)


def load_theme(path: Path) -> ThemeTokens:
    return parse_theme(path.read_text(encoding="utf-8"))
