"""Bundled samples for the web adapter: no model, no rate limit.

A sample is replayed through the real pipeline. ReplayClient answers every model call
with the sample's expected extraction, so the extract, verify and review steps run as
they do for a live receipt. NoLimiter replaces the rate limiter, so a sample click never
uses a request slot and never locks a visitor out.

Samples that need earlier Records (a duplicate, an unusual price) get them from their
.history.json file. Those earlier receipts are shown to the checks of that one review only,
through HistoryStore. They are never saved, so a sample click adds nothing to the visitor's
records: only Approve saves.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ValidationError

from core.models import Record, Review
from core.pack import DomainPack
from core.pipeline import PipelineContext, start
from core.storage.base import Storage

HISTORY_MODEL = "sample-history"


class ReplayClient:
    """An LLMClient that returns a fixed answer. Used only for the bundled samples."""

    model = "sample-replay"

    def __init__(self, response: str) -> None:
        self._response = response

    def complete(self, prompt: str, *, text: str | None, image: bytes | None, json_schema: dict) -> str:
        return self._response


class NoLimiter:
    """The rate limiter's interface, doing nothing. Sample clicks are free."""

    def check_and_record(self, visitor_id: str) -> None:
        return None


@dataclass(frozen=True)
class SampleData:
    name: str
    text: str  # the printed receipt
    claims: str  # the .json text, replayed as the model's answer
    history: tuple[str, ...]  # JSON text of each earlier receipt
    expected_rejection: bool  # the expected extraction does not validate (an unsupported input)


def _load_history(path: Path, schema: type[BaseModel]) -> tuple[str, ...]:
    if not path.is_file():
        return ()
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError(f"{path.name} must hold a list of earlier receipts.")
    for entry in entries:
        schema.model_validate(entry)  # a broken history file stops the server at startup
    return tuple(json.dumps(entry) for entry in entries)


def _is_rejected(claims: str, schema: type[BaseModel]) -> bool:
    try:
        schema.model_validate_json(claims)
    except ValidationError:
        return True
    return False


def load_samples(directory: Path, schema: type[BaseModel]) -> dict[str, SampleData]:
    """Samples that have both <name>.txt and <name>.json, by name. History files are not samples."""
    if not directory.is_dir():
        return {}
    texts = {path.stem for path in directory.glob("*.txt")}
    claims = {path.stem for path in directory.glob("*.json") if not path.name.endswith(".history.json")}
    samples = {}
    for name in sorted(texts & claims):
        claims_text = (directory / f"{name}.json").read_text(encoding="utf-8")
        samples[name] = SampleData(
            name=name,
            text=(directory / f"{name}.txt").read_text(encoding="utf-8"),
            claims=claims_text,
            history=_load_history(directory / f"{name}.history.json", schema),
            expected_rejection=_is_rejected(claims_text, schema),
        )
    return samples


class HistoryStore:
    """A Storage that adds a sample's earlier receipts to list(), and saves nothing itself."""

    def __init__(self, base: Storage, extra: list[Record]) -> None:
        self._base = base
        self._extra = extra

    def list(self, pack: str, owner: str, limit: int) -> list[Record]:
        extra = [r for r in self._extra if r.pack == pack and r.owner == owner]
        return (extra + self._base.list(pack, owner, limit))[:limit]

    def get(self, record_id: str) -> Record:
        return self._base.get(record_id)

    def save(self, record: Record) -> str:
        return self._base.save(record)


def history_records(ctx: PipelineContext, pack: DomainPack, sample: SampleData, visitor_id: str) -> list[Record]:
    """The sample's earlier receipts as unsaved Records of this visitor."""
    now = ctx.clock()
    return [
        Record(
            id=f"sample-history-{index}",
            pack=pack.name,
            owner=visitor_id,
            claims=pack.schema.model_validate_json(earlier).model_dump(mode="json"),
            findings=[],
            model=HISTORY_MODEL,
            prompt_version=pack.prompt_version,
            approved_at=now,
        )
        for index, earlier in enumerate(sample.history)
    ]


def replay_sample(ctx: PipelineContext, pack: DomainPack, sample: SampleData, visitor_id: str) -> Review:
    """Run a sample through start for this visitor. Its history is seen by the checks only."""
    store = HistoryStore(ctx.store, history_records(ctx, pack, sample, visitor_id)) if sample.history else ctx.store
    return start(
        replace(ctx, client=ReplayClient(sample.claims), store=store),
        pack.name,
        text=sample.text,
        visitor_id=visitor_id,
    )
