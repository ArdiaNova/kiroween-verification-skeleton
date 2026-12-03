"""context_from_env reads DATABASE_URL and RATE_LIMIT_* from a fake environment."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.config import context_from_env
from core.errors import StageError
from core.limits import DEFAULT_PER_DAY, DEFAULT_PER_VISITOR
from core.storage.sqlalchemy_store import DEFAULT_DATABASE_URL
from tests.fakes import FakeLLMClient


def test_defaults_to_sqlite_and_default_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the default SQLite file is created here
    client = FakeLLMClient()
    ctx = context_from_env(client, {})
    assert ctx.store.url == DEFAULT_DATABASE_URL
    assert ctx.store.engine.dialect.name == "sqlite"
    assert ctx.limiter._limits.per_visitor == DEFAULT_PER_VISITOR
    assert ctx.limiter._limits.per_day == DEFAULT_PER_DAY
    assert ctx.client is client


def test_database_url_is_used_when_set() -> None:
    ctx = context_from_env(FakeLLMClient(), {"DATABASE_URL": "sqlite://"})
    assert ctx.store.url == "sqlite://"


def test_limits_come_from_environment() -> None:
    env = {"DATABASE_URL": "sqlite://", "RATE_LIMIT_PER_VISITOR": "3", "RATE_LIMIT_PER_DAY": "7"}
    ctx = context_from_env(FakeLLMClient(), env)
    assert ctx.limiter._limits.per_visitor == 3
    assert ctx.limiter._limits.per_day == 7


def test_bad_limit_raises_stage_error() -> None:
    env = {"DATABASE_URL": "sqlite://", "RATE_LIMIT_PER_DAY": "0"}
    with pytest.raises(StageError):
        context_from_env(FakeLLMClient(), env)


def test_no_client_without_an_api_key() -> None:
    from core.config import client_from_env, live_context_from_env

    assert client_from_env({}) is None and live_context_from_env({}) is None


def test_gemini_is_the_client_and_deepseek_is_added_as_the_backup_only_with_its_key() -> None:
    from core.config import client_from_env, live_context_from_env
    from core.llm_fallback import FallbackClient
    from core.llm_gemini import GeminiClient

    alone = client_from_env({"LLM_API_KEY": "k", "LLM_MODEL": "m1"})
    assert isinstance(alone, GeminiClient) and alone.model == "m1"
    both = client_from_env({"LLM_API_KEY": "k", "LLM_FALLBACK_API_KEY": "d"})
    assert isinstance(both, FallbackClient)
    ctx = live_context_from_env({"LLM_API_KEY": "k", "DATABASE_URL": "sqlite://"})
    assert ctx is not None and isinstance(ctx.client, GeminiClient)


def test_audio_transcription_is_off_by_default_and_needs_the_flag_and_a_key() -> None:
    from core.config import live_context_from_env, transcriber_from_env
    from core.llm_gemini import GeminiTranscriber

    base = {"LLM_API_KEY": "k", "DATABASE_URL": "sqlite://"}
    assert transcriber_from_env({}) is None and transcriber_from_env(base) is None
    assert transcriber_from_env({"AUDIO_TRANSCRIPTION": "true"}) is None  # no key
    assert transcriber_from_env({**base, "AUDIO_TRANSCRIPTION": "false"}) is None
    assert isinstance(transcriber_from_env({**base, "AUDIO_TRANSCRIPTION": " True "}), GeminiTranscriber)
    assert live_context_from_env(base).transcriber is None
    assert isinstance(live_context_from_env({**base, "AUDIO_TRANSCRIPTION": "1"}).transcriber, GeminiTranscriber)


def test_a_second_gemini_model_sits_between_gemini_and_deepseek() -> None:
    from core.config import client_from_env
    from core.llm_fallback import FallbackClient
    from core.llm_gemini import GeminiClient
    client = client_from_env({"LLM_API_KEY": "k", "LLM_MODEL": "m1", "LLM_BACKUP_MODEL": "m2", "LLM_FALLBACK_API_KEY": "d"})
    assert isinstance(client, FallbackClient) and client.model == "m1"
    inner = client._backup
    assert isinstance(inner, FallbackClient) and isinstance(inner._primary, GeminiClient) and inner._primary.model == "m2"
    same = client_from_env({"LLM_API_KEY": "k", "LLM_MODEL": "m1", "LLM_BACKUP_MODEL": "m1"})
    assert isinstance(same, GeminiClient)  # a backup equal to the primary is skipped


# ---- EXTRACT_MAX_RETRIES -----------------------------------------------------------------------
from hypothesis import assume, given, strategies as st  # noqa: E402
from core.config import retries_from_env  # noqa: E402
from core.extract import DEFAULT_RETRIES  # noqa: E402


def test_retries_default_and_from_env_reach_the_context() -> None:
    assert retries_from_env({}) == DEFAULT_RETRIES == 2
    assert retries_from_env({"EXTRACT_MAX_RETRIES": "  "}) == DEFAULT_RETRIES
    assert retries_from_env({"EXTRACT_MAX_RETRIES": "0"}) == 0
    ctx = context_from_env(FakeLLMClient(), {"DATABASE_URL": "sqlite://", "EXTRACT_MAX_RETRIES": "3"})
    assert ctx.extract_retries == 3


@given(st.integers(0, 3))
def test_retries_accepts_every_whole_number_from_0_to_3(value: int) -> None:
    assert retries_from_env({"EXTRACT_MAX_RETRIES": str(value)}) == value


@given(st.one_of(st.integers(max_value=-1), st.integers(min_value=4), st.text(max_size=8)))
def test_retries_outside_0_to_3_raise_a_value_error_naming_the_variable(value) -> None:
    raw = str(value)
    assume(raw.strip() not in {"", "0", "1", "2", "3"})  # blank means unset
    with pytest.raises(ValueError, match="EXTRACT_MAX_RETRIES"):
        retries_from_env({"EXTRACT_MAX_RETRIES": raw})
