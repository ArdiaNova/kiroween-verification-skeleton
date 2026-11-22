"""Optional audio to text. Off by default.

A Transcriber turns audio bytes into text. The pipeline treats the transcript like
text input: it goes through the same extract, verify and review steps. Any provider
can implement the protocol. Audio is only used when a transcriber is configured.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from core.errors import StageError

AUDIO_OFF = "Audio input is turned off on this server. Send text or an image."
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TRANSCRIPT_CHARS = 20_000


@runtime_checkable
class Transcriber(Protocol):
    def transcribe(self, audio: bytes) -> str: ...


def transcribe_audio(transcriber: Transcriber | None, audio: bytes) -> str:
    """The transcript of `audio`. Every problem is a StageError("transcribe", ...)."""
    if transcriber is None:
        raise StageError("transcribe", AUDIO_OFF)
    if not audio:
        raise StageError("transcribe", "The audio is empty.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise StageError("transcribe", f"The audio is larger than {MAX_AUDIO_BYTES // (1024 * 1024)} MB.")
    try:
        text = transcriber.transcribe(audio)
    except Exception as exc:
        raise StageError("transcribe", f"The transcription failed ({type(exc).__name__}).") from exc
    text = text.strip() if isinstance(text, str) else ""
    if not text:
        raise StageError("transcribe", "No speech was found in the audio.")
    if len(text) > MAX_TRANSCRIPT_CHARS:
        raise StageError("transcribe", "The transcript is too long. Send a shorter recording.")
    return text
