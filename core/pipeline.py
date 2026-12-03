"""The four functions adapters call: start, edit, approve, reject.

Everything the pipeline needs is passed in one PipelineContext. There are no
hidden globals except the pack registry. Every function takes the caller's
visitor_id. A review that is missing, expired, or owned by someone else gives the
same StageError("<stage>", "Review not found."), so a visitor cannot find out
whether another visitor's review id exists. Nothing is written to the Record
storage except by approve().

start() passes an optional hint to the extract stage. The hint is not stored in
the Review or the Record.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import ValidationError

from core.clock import Clock, utc_now
from core.edits import apply_changes
from core.errors import PackError, Stage, StageError
from core.extract import DEFAULT_RETRIES, describe_errors, extract
from core.limits import Limits, RateLimiter
from core.llm import LLMClient
from core.models import AuditEntry, Finding, Record, Review
from core.pack import DomainPack, get
from core.session import DEFAULT_TTL, ReviewSessions
from core.storage.base import Storage
from core.storage.sqlalchemy_store import SqlAlchemyStore
from core.transcribe import AUDIO_OFF, Transcriber, transcribe_audio
from core.verify import verify

NOT_FOUND = "Review not found."
WHOLE_CLAIMS = "$"  # field_path of the audit entry that holds the original extraction


@dataclass(frozen=True)
class PipelineContext:
    store: Storage
    sessions: ReviewSessions
    limiter: RateLimiter
    client: LLMClient
    clock: Clock = utc_now
    transcriber: Transcriber | None = None  # None: audio input is off
    extract_retries: int = DEFAULT_RETRIES  # extra model calls when an answer fails validation

    @classmethod
    def build(
        cls,
        store: SqlAlchemyStore,
        client: LLMClient,
        *,
        limits: Limits | None = None,
        ttl: timedelta = DEFAULT_TTL,
        clock: Clock = utc_now,
        transcriber: Transcriber | None = None,
        extract_retries: int = DEFAULT_RETRIES,
    ) -> PipelineContext:
        """Wire sessions and the rate limiter to the same store and clock."""
        return cls(
            store=store,
            sessions=ReviewSessions(store, ttl=ttl, clock=clock),
            limiter=RateLimiter(store, limits, clock=clock),
            client=client,
            clock=clock,
            transcriber=transcriber,
            extract_retries=extract_retries,
        )


def start(
    ctx: PipelineContext,
    pack: str,
    *,
    text: str | None = None,
    image: bytes | None = None,
    audio: bytes | None = None,
    hint: str | None = None,
    visitor_id: str,
    limit_key: str | None = None,
) -> Review:
    """Extract, verify and open a review owned by visitor_id.

    limit_key is what the rate limit counts (default: visitor_id). An adapter can pass a
    key the visitor cannot reset, such as the client address.
    """
    if audio is not None and ctx.transcriber is None:
        raise StageError("start", AUDIO_OFF)
    if audio is not None and (text is not None or image is not None):
        raise StageError("start", "Give only one input: text, an image, or audio.")
    if not visitor_id:
        raise StageError("start", "A visitor id is required.")
    domain = _get_pack(pack, "start")
    ctx.limiter.check_and_record(limit_key or visitor_id)
    if audio is not None:
        text = transcribe_audio(ctx.transcriber, audio)  # the transcript is used as plain text input
    extraction = extract(domain, ctx.client, text=text, image=image, clock=ctx.clock, hint=hint,
                      retries=ctx.extract_retries)
    findings = _verify(ctx, domain, extraction.claims, visitor_id)
    return ctx.sessions.create(
        pack=domain.name,
        owner=visitor_id,
        extraction=extraction,
        claims=extraction.claims,
        findings=findings,
    )


def edit(
    ctx: PipelineContext, review_id: str, changes: Mapping[str, Any], *, visitor_id: str
) -> Review:
    review = _load_owned(ctx, review_id, visitor_id, "edit")
    pack = _get_pack(review.pack, "edit")
    edited, applied = apply_changes(review.claims, changes)
    claims = _validated(pack, edited)
    findings = _verify(ctx, pack, claims, review.owner)
    now = ctx.clock()
    entries = [
        AuditEntry(at=now, kind="edit", field_path=path, old=old, new=new)
        for path, old, new in applied
    ]
    updated = review.model_copy(
        update={"claims": claims, "findings": findings, "edits": [*review.edits, *entries]}
    )
    if not ctx.sessions.update(updated):
        raise StageError("edit", NOT_FOUND)
    return updated


def approve(ctx: PipelineContext, review_id: str, *, visitor_id: str) -> Record:
    review = _load_owned(ctx, review_id, visitor_id, "approve")
    original = AuditEntry(
        at=review.extraction.created_at,
        kind="extraction",
        field_path=WHOLE_CLAIMS,
        new=review.extraction.claims,
    )
    record = Record(
        id=review.id,  # one review can only ever become one Record (primary key)
        pack=review.pack,
        owner=review.owner,
        claims=review.claims,
        findings=review.findings,
        model=review.extraction.model,
        prompt_version=review.extraction.prompt_version,
        approved_at=ctx.clock(),
        audit=[original, *review.edits],
    )
    try:
        ctx.store.save(record)
    except Exception as exc:
        raise StageError("approve", "The record could not be saved. Nothing was approved.") from exc
    ctx.sessions.delete(review.id)
    return record


def reject(ctx: PipelineContext, review_id: str, *, visitor_id: str) -> None:
    review = _load_owned(ctx, review_id, visitor_id, "reject")
    if not ctx.sessions.delete(review.id):
        raise StageError("reject", NOT_FOUND)


def _load_owned(ctx: PipelineContext, review_id: str, visitor_id: str, stage: Stage) -> Review:
    review = ctx.sessions.get(review_id)
    if review is None or not visitor_id or review.owner != visitor_id:
        raise StageError(stage, NOT_FOUND)
    return review


def _get_pack(name: str, stage: Stage) -> DomainPack:
    try:
        return get(name)
    except PackError as exc:
        raise StageError(stage, str(exc)) from exc


def _validated(pack: DomainPack, claims: dict[str, Any]) -> dict[str, Any]:
    """Check edited claims against the pack schema. Returns them in JSON mode."""
    try:
        return pack.schema.model_validate(claims).model_dump(mode="json")
    except ValidationError as exc:
        message = f"The edited values are not valid: {describe_errors(exc)}"
        raise StageError("edit", message) from exc


def _verify(
    ctx: PipelineContext, pack: DomainPack, claims: dict[str, Any], owner: str
) -> list[Finding]:
    return verify(pack, claims, owner=owner, storage=ctx.store, clock=ctx.clock)
