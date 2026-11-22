"""Audio input: off by default, and with a transcriber the transcript runs the normal pipeline."""
from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from core.errors import StageError
from core.pipeline import PipelineContext, approve, start
from core.transcribe import (
    AUDIO_OFF, MAX_AUDIO_BYTES, MAX_TRANSCRIPT_CHARS, Transcriber, transcribe_audio,
)
from tests.fakes import FakeTranscriber
from tests.test_pipeline import ALICE, clean_registry, count, make_ctx  # noqa: F401  (fixture is reused)
from core.storage.sqlalchemy_store import records, request_log, reviews

AUDIO = b"OggS" + b"\x00" * 16


def with_transcriber(transcriber) -> tuple[PipelineContext, object]:
    ctx, client, _ = make_ctx()
    return replace(ctx, transcriber=transcriber), client


# ---- the wrapper ---------------------------------------------------------------------------
def test_the_fake_follows_the_protocol() -> None:
    assert isinstance(FakeTranscriber("x"), Transcriber)


def test_the_transcript_is_returned_trimmed() -> None:
    fake = FakeTranscriber("  two coffees, ten dollars \n")
    assert transcribe_audio(fake, AUDIO) == "two coffees, ten dollars" and fake.calls == [AUDIO]


def test_no_transcriber_means_audio_is_off() -> None:
    with pytest.raises(StageError, match="turned off") as err:
        transcribe_audio(None, AUDIO)
    assert err.value.stage == "transcribe" and err.value.message == AUDIO_OFF


@pytest.mark.parametrize("audio", [b"", b"x" * (MAX_AUDIO_BYTES + 1)])
def test_empty_and_oversized_audio_never_reach_the_transcriber(audio) -> None:
    fake = FakeTranscriber("text")
    with pytest.raises(StageError) as err:
        transcribe_audio(fake, audio)
    assert err.value.stage == "transcribe" and fake.calls == []


def test_a_failing_transcriber_becomes_a_transcribe_error_without_its_message() -> None:
    fake = FakeTranscriber(error=RuntimeError("secret detail"))
    with pytest.raises(StageError) as err:
        transcribe_audio(fake, AUDIO)
    assert err.value.stage == "transcribe" and "RuntimeError" in err.value.message
    assert "secret detail" not in err.value.message


@pytest.mark.parametrize("transcript", ["", "   \n\t "])
def test_silence_is_reported(transcript) -> None:
    with pytest.raises(StageError, match="No speech"):
        transcribe_audio(FakeTranscriber(transcript), AUDIO)


def test_a_transcript_over_the_limit_is_refused() -> None:
    with pytest.raises(StageError, match="too long"):
        transcribe_audio(FakeTranscriber("a" * (MAX_TRANSCRIPT_CHARS + 1)), AUDIO)


@settings(max_examples=60, deadline=None)
@given(st.text(max_size=200))
def test_any_transcript_is_either_clean_text_or_a_transcribe_error(transcript) -> None:
    try:
        result = transcribe_audio(FakeTranscriber(transcript), AUDIO)
    except StageError as err:
        assert err.stage == "transcribe" and transcript.strip() == ""
    else:
        assert result == transcript.strip() != ""


# ---- through the pipeline -----------------------------------------------------------------------
def test_audio_becomes_text_and_the_normal_pipeline_runs() -> None:
    fake = FakeTranscriber("coffee shop total 10")
    ctx, client = with_transcriber(fake)
    review = start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    assert fake.calls == [AUDIO]
    assert client.calls[0].text == "coffee shop total 10" and client.calls[0].image is None
    assert review.owner == ALICE and review.findings == []
    assert count(ctx, request_log) == 1 and count(ctx, reviews) == 1 and count(ctx, records) == 0
    assert approve(ctx, review.id, visitor_id=ALICE).id == review.id  # nothing is saved before approve


def test_without_the_flag_audio_is_rejected_with_a_clear_error_and_nothing_runs() -> None:
    ctx, client, _ = make_ctx()
    with pytest.raises(StageError, match="Audio input is turned off") as err:
        start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    assert err.value.stage == "start" and client.calls == []
    assert count(ctx, request_log) == 0 and count(ctx, reviews) == 0


def test_audio_together_with_text_or_an_image_is_refused_before_anything_runs() -> None:
    fake = FakeTranscriber("x")
    ctx, client = with_transcriber(fake)
    for extra in ({"text": "t"}, {"image": b"img"}):
        with pytest.raises(StageError, match="only one input"):
            start(ctx, "toy", audio=AUDIO, visitor_id=ALICE, **extra)
    assert fake.calls == [] and client.calls == [] and count(ctx, request_log) == 0


def test_the_rate_limit_is_checked_before_transcribing() -> None:
    from core.limits import Limits

    ctx, client, _ = make_ctx(limits=Limits(1, 100))
    fake = FakeTranscriber("coffee total 10")
    ctx = replace(ctx, transcriber=fake)
    start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    with pytest.raises(StageError) as err:
        start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    assert err.value.stage == "limit" and len(fake.calls) == 1


def test_a_transcription_failure_uses_a_slot_but_saves_nothing() -> None:
    ctx, client = with_transcriber(FakeTranscriber(error=RuntimeError("down")))
    with pytest.raises(StageError) as err:
        start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    assert err.value.stage == "transcribe" and client.calls == []
    assert count(ctx, reviews) == 0 and count(ctx, records) == 0


def test_the_extract_stage_still_validates_a_transcript() -> None:
    ctx, client, _ = make_ctx(["not json"] * 3)
    ctx = replace(ctx, transcriber=FakeTranscriber("hello"))
    with pytest.raises(StageError) as err:
        start(ctx, "toy", audio=AUDIO, visitor_id=ALICE)
    assert err.value.stage == "extract" and len(client.calls) == 3
