"""Build the live PipelineContext from environment settings.

One place reads DATABASE_URL and RATE_LIMIT_* so no adapter copies the wiring.
"""
from __future__ import annotations

from collections.abc import Mapping

import os

from core.extract import DEFAULT_RETRIES, MAX_RETRIES_LIMIT
from core.limits import Limits
from core.llm import LLMClient
from core.llm_deepseek import DeepSeekClient
from core.llm_fallback import FallbackClient
from core.llm_gemini import GeminiClient, GeminiTranscriber
from core.pipeline import PipelineContext
from core.transcribe import Transcriber
from core.storage.sqlalchemy_store import SqlAlchemyStore, resolve_database_url


def context_from_env(
    client: LLMClient, environ: Mapping[str, str] | None = None, *, transcriber: Transcriber | None = None
) -> PipelineContext:
    """Create the store and context from `environ` (default: os.environ)."""
    store = SqlAlchemyStore(resolve_database_url(environ))
    return PipelineContext.build(
        store, client, limits=Limits.from_env(environ), transcriber=transcriber,
        extract_retries=retries_from_env(environ),
    )


def retries_from_env(environ: Mapping[str, str] | None = None) -> int:
    """EXTRACT_MAX_RETRIES: extra model calls after an invalid answer (0 to 3). Unset or blank: the default."""
    env = os.environ if environ is None else environ
    raw = (env.get("EXTRACT_MAX_RETRIES") or "").strip()
    if not raw:
        return DEFAULT_RETRIES
    if not (raw.isascii() and raw.isdigit() and int(raw) <= MAX_RETRIES_LIMIT):
        raise ValueError(f"EXTRACT_MAX_RETRIES must be a whole number from 0 to {MAX_RETRIES_LIMIT}, got {raw[:20]!r}.")
    return int(raw)


def client_from_env(environ: Mapping[str, str] | None = None) -> LLMClient | None:
    """The model chain, or None without LLM_API_KEY.

    Gemini (LLM_MODEL) first, then a second Gemini model when LLM_BACKUP_MODEL is set (it reads
    images too), then DeepSeek when LLM_FALLBACK_API_KEY is set (text only).
    """
    env = os.environ if environ is None else environ
    if not env.get("LLM_API_KEY"):
        return None
    primary = GeminiClient.from_env(env)
    chain: list[LLMClient] = [primary]
    backup_model = (env.get("LLM_BACKUP_MODEL") or "").strip()
    if backup_model and backup_model != primary.model:
        chain.append(GeminiClient(env["LLM_API_KEY"], backup_model))
    if env.get("LLM_FALLBACK_API_KEY"):
        chain.append(DeepSeekClient.from_env(env))
    client = chain[-1]
    for earlier in reversed(chain[:-1]):
        client = FallbackClient(earlier, client)
    return client


def live_context_from_env(environ: Mapping[str, str] | None = None) -> PipelineContext | None:
    """The live context, or None when no model is configured."""
    env = os.environ if environ is None else environ
    client = client_from_env(env)
    if client is None:
        return None
    return context_from_env(client, env, transcriber=transcriber_from_env(env))


def transcriber_from_env(environ: Mapping[str, str] | None = None) -> Transcriber | None:
    """Gemini transcription when AUDIO_TRANSCRIPTION is true and LLM_API_KEY is set. Off otherwise."""
    env = os.environ if environ is None else environ
    if env.get("AUDIO_TRANSCRIPTION", "").strip().lower() not in {"1", "true", "yes", "on"}:
        return None
    if not env.get("LLM_API_KEY"):
        return None
    return GeminiTranscriber(GeminiClient.from_env(env))
