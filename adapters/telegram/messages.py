"""Text the bot sends and reads. Pure functions, no Telegram objects, no pipeline logic.

Messages are plain text (no parse mode), so model output can never inject markup.
"""
from __future__ import annotations

from typing import Any

from core.errors import StageError
from core.models import Review

MAX_MESSAGE_CHARS = 4000  # Telegram allows 4096
SYMBOLS = {"error": "\u2716 Error", "warning": "\u25B2 Warning", "info": "\u2139 Info"}
CHECKS_FAILED = "The checks could not run on this input."
NOT_CONFIGURED = "Reading your own input is not available: no model is configured on this server."
HELP = (
    "Send a photo, a voice message, or the text of a receipt. I read it, check the numbers, and show the result.\n"
    "Press Approve to save it, or Reject to discard it. Nothing is saved before you approve.\n"
    "To fix a value, reply to the result message with lines like:\n"
    "total = 42400\n"
    "items.0.name = Beras\n"
    "An empty value clears the field."
)


def flatten(value: Any, path: str = "") -> list[tuple[str, str]]:
    """Leaf values of the claims as (path, text). Paths match the edit paths: items.0.name."""
    if isinstance(value, dict):
        pairs = value.items()
    elif isinstance(value, list):
        pairs = enumerate(value)
    else:
        return [(path, "" if value is None else str(value))]
    rows: list[tuple[str, str]] = []
    for key, child in pairs:
        rows += flatten(child, f"{path}.{key}" if path else str(key))
    return rows


def format_review(review: Review) -> str:
    lines = ["Findings:" if review.findings else "\u2714 No problems found. Check the values, then approve."]
    for finding in review.findings:
        label = SYMBOLS.get(finding.severity.value, SYMBOLS["info"])
        lines.append(f"{label}: {finding.message}")
    lines += ["", "Values (reply with path = value to change one):"]
    lines += [f"{path} = {text}" for path, text in flatten(review.claims)]
    return "\n".join(lines)[:MAX_MESSAGE_CHARS]


def parse_edits(text: str) -> dict[str, str | None]:
    """'path = value' lines to a changes dict. An empty value becomes None. Raises ValueError."""
    changes: dict[str, str | None] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        path, sep, value = line.partition("=")
        if not sep or not path.strip():
            raise ValueError(f"Cannot read this line: {line.strip()[:80]!r}. Use path = value.")
        changes[path.strip()] = value.strip() or None
    if not changes:
        raise ValueError("No changes found. Use lines like total = 42400.")
    return changes


def error_text(error: StageError) -> str:
    if error.stage == "verify":  # the detail of a rule failure is internal
        return CHECKS_FAILED
    return error.message
