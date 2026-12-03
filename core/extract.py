"""Extract stage: turn text or an image into validated claims.

The JSON schema comes from the pack's Pydantic model. Model output is validated
with that same model. Bad output is never repaired: it is retried (at most
`retries` times) and then reported as StageError("extract"). Nothing is saved
here, so a failure leaves no trace. Each retry prompt carries the field errors. A client
that has an `answer_rejected()` method is told when its answer failed validation, so a
fallback chain can send the retry to its first model again instead of the backup again.
No new attempt starts once RETRY_START_LIMIT seconds have passed, so the retries stay
inside the host's time limit (worst case: limit plus one full pass over the model chain).

An optional hint is one short line of text that the caller states as fact. It is
added to the end of the prompt, on every attempt. The caller must write it, never
copy raw user input into it. A blank hint counts as no hint.
"""

from __future__ import annotations

import logging
import secrets
import time
import unicodedata
from collections.abc import Callable

from pydantic import ValidationError

from core.clock import Clock, utc_now
from core.errors import StageError
from core.llm import LLMClient
from core.models import Extraction
from core.pack import DomainPack

log = logging.getLogger(__name__)

DEFAULT_RETRIES = 2  # extra attempts after the first
MAX_RETRIES_LIMIT = 3
RETRY_START_LIMIT = 120.0  # seconds: later than this, no new attempt starts
MAX_HINT_CHARS = 200
HINT_LABEL = "Information given by the user (trust it over guessing):"
_MAX_ERROR_CHARS = 1000


def extract(
    pack: DomainPack,
    client: LLMClient,
    *,
    text: str | None = None,
    image: bytes | None = None,
    clock: Clock = utc_now,
    hint: str | None = None,
    retries: int = DEFAULT_RETRIES,
    monotonic: Callable[[], float] = time.monotonic,
) -> Extraction:
    _check_retries(retries)
    _check_input(text, image)
    base_prompt = _with_hint(pack.prompt, _check_hint(hint))
    json_schema = pack.schema.model_json_schema()
    prompt, error, started, attempts = base_prompt, "", monotonic(), 0
    for attempt in range(1, retries + 2):
        if attempt > 1 and monotonic() - started >= RETRY_START_LIMIT:
            break
        attempts = attempt
        raw = _ask(client, prompt, text, image, json_schema)
        try:
            claims = pack.schema.model_validate_json(raw)
        except ValidationError as exc:
            error = describe_errors(exc)
            log.warning("Attempt %d of %d was rejected by the %s schema: %s", attempt, retries + 1, pack.name, error)
            _tell_rejected(client)
            prompt = _retry_prompt(base_prompt, error)
            continue
        return Extraction(
            id=secrets.token_urlsafe(16),
            pack=pack.name,
            claims=claims.model_dump(mode="json"),
            model=client.model,
            prompt_version=pack.prompt_version,
            created_at=clock(),
        )
    raise StageError(
        "extract",
        f"The model output did not match the {pack.name} schema after "
        f"{attempts} attempts. Last error: {error}",
    )


def _check_retries(retries: int) -> None:
    if isinstance(retries, bool) or not isinstance(retries, int) or not 0 <= retries <= MAX_RETRIES_LIMIT:
        raise StageError("extract", f"The retry count must be a whole number from 0 to {MAX_RETRIES_LIMIT}.")


def _tell_rejected(client: LLMClient) -> None:
    notify = getattr(client, "answer_rejected", None)
    if callable(notify):
        notify()


def _check_input(text: str | None, image: bytes | None) -> None:
    has_text = text is not None and bool(text.strip())
    has_image = bool(image)
    if has_text and has_image:
        raise StageError("extract", "Give either text or an image, not both.")
    if not has_text and not has_image:
        raise StageError("extract", "No input: give either text or an image.")


def _is_control(char: str) -> bool:
    """Control, format, and line-separator characters (newline, tab, zero-width, and so on)."""
    category = unicodedata.category(char)
    return category.startswith("C") or category in {"Zl", "Zp"}


def _check_hint(hint: str | None) -> str | None:
    """None for a missing or blank hint, else the stripped hint if it is one short plain line."""
    if hint is None or not hint.strip():
        return None
    if len(hint) > MAX_HINT_CHARS:
        raise StageError("extract", f"The hint is too long. Use at most {MAX_HINT_CHARS} characters.")
    if any(_is_control(char) for char in hint):
        raise StageError("extract", "The hint must be one line of plain text, with no control characters.")
    return hint.strip()


def _with_hint(prompt: str, hint: str | None) -> str:
    if hint is None:
        return prompt
    return f"{prompt.rstrip()}\n\n{HINT_LABEL} {hint}"


def _ask(
    client: LLMClient, prompt: str, text: str | None, image: bytes | None, json_schema: dict
) -> str:
    try:
        return client.complete(prompt, text=text, image=image, json_schema=json_schema)
    except Exception as exc:
        raise StageError(
            "extract", f"The model could not answer right now ({type(exc).__name__}). Try again in a minute."
        ) from exc


def describe_errors(exc: ValidationError) -> str:
    """Field paths and messages only. The rejected values are left out."""
    errors = exc.errors(include_input=False, include_url=False, include_context=False)
    lines = [f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in errors]
    return "; ".join(lines)[:_MAX_ERROR_CHARS]


def _retry_prompt(prompt: str, error: str) -> str:
    return (
        f"{prompt}\n\nYour previous answer was rejected by schema validation: {error}\n"
        "Answer again with JSON that matches the schema."
    )
