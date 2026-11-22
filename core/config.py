"""Build the live PipelineContext from environment settings.

One place reads DATABASE_URL and RATE_LIMIT_* so no adapter copies the wiring.
"""
from __future__ import annotations

from collections.abc import Mapping

import os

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
    return PipelineContext.build(store, client, limits=Limits.from_env(environ), transcriber=transcriber)


def client_from_env(environ: Mapping[str, str] | None = None) -> LLMClient | None:
    """Gemini, with DeepSeek as the backup when LLM_FALLBACK_API_KEY is set. None without LLM_API_KEY."""
    env = os.environ if environ is None else environ
    if not env.get("LLM_API_KEY"):
        return None
    primary = GeminiClient.from_env(env)
    if not env.get("LLM_FALLBACK_API_KEY"):
        return primary
    return FallbackClient(primary, DeepSeekClient.from_env(env))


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
