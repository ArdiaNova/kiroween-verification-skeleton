import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from core.errors import PackError, StageError
from core.models import (
    AuditEntry,
    Claim,
    Extraction,
    Finding,
    Record,
    Review,
    ReviewStatus,
    RuleContext,
    Severity,
    ThemeTokens,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_extraction() -> Extraction:
    return Extraction(
        id="x1", pack="p", claims={"total": Decimal("1.50")},
        model="m", prompt_version="v1", created_at=NOW,
    )


def test_finding_fields_and_severities() -> None:
    f = Finding(rule_id="r", severity=Severity.warning, message="m", evidence={"a": 1})
    assert (f.rule_id, f.severity, f.message, f.evidence) == ("r", "warning", "m", {"a": 1})
    assert [s.value for s in Severity] == ["info", "warning", "error"]


def test_finding_requires_all_fields_and_valid_severity() -> None:
    with pytest.raises(ValidationError):
        Finding(rule_id="r", severity="fatal", message="m", evidence={})
    with pytest.raises(ValidationError):
        Finding(rule_id="r", severity="info", message="m")  # type: ignore[call-arg]


def test_finding_evidence_decimal_serializes_as_string() -> None:
    f = Finding(rule_id="r", severity="error", message="m", evidence={"x": Decimal("10.50")})
    assert json.loads(f.model_dump_json())["evidence"]["x"] == "10.50"


class Money(Claim):
    amount: Decimal


@given(st.decimals(allow_nan=False, allow_infinity=False, places=2, min_value=-10**9, max_value=10**9))
def test_decimal_round_trips_through_json_as_string(d: Decimal) -> None:
    dumped = Money(amount=d).model_dump_json()
    assert isinstance(json.loads(dumped)["amount"], str)
    assert Money.model_validate_json(dumped).amount == d


def test_decimal_in_record_claims_is_string_in_json() -> None:
    rec = Record(
        id="r1", pack="p", owner="o", claims={"total": Decimal("150000")},
        findings=[], model="m", prompt_version="v1", approved_at=NOW,
    )
    assert json.loads(rec.model_dump_json())["claims"]["total"] == "150000"


def test_claim_base_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Money(amount=Decimal(1), other=1)  # type: ignore[call-arg]


def test_owner_on_review_and_record() -> None:
    review = Review(id="v", pack="p", owner="alice", extraction=make_extraction(), claims={})
    record = Record(
        id="r", pack="p", owner="alice", claims={}, findings=[],
        model="m", prompt_version="v1", approved_at=NOW,
    )
    assert review.owner == record.owner == "alice"
    assert review.status is ReviewStatus.pending
    with pytest.raises(ValidationError):
        Review(id="v", pack="p", extraction=make_extraction(), claims={})  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Record(id="r", pack="p", claims={}, findings=[], model="m",
               prompt_version="v1", approved_at=NOW)  # type: ignore[call-arg]


def test_record_keeps_model_prompt_version_and_audit() -> None:
    audit = AuditEntry(at=NOW, kind="edit", field_path="total", old="1", new="2")
    rec = Record(
        id="r", pack="p", owner="o", claims={}, findings=[],
        model="m1", prompt_version="v7", approved_at=NOW, audit=[audit],
    )
    assert (rec.model, rec.prompt_version, rec.audit) == ("m1", "v7", [audit])


def test_audit_kind_is_restricted() -> None:
    with pytest.raises(ValidationError):
        AuditEntry(at=NOW, kind="delete", field_path="x")  # type: ignore[arg-type]


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValidationError):
        AuditEntry(at=datetime(2026, 1, 1), kind="edit", field_path="x")
    with pytest.raises(ValidationError):
        RuleContext(now=datetime(2026, 1, 1), history=[])


def test_rule_context_holds_now_and_history() -> None:
    rec = Record(
        id="r", pack="p", owner="o", claims={}, findings=[],
        model="m", prompt_version="v1", approved_at=NOW,
    )
    ctx = RuleContext(now=NOW, history=[rec])
    assert ctx.now == NOW and list(ctx.history) == [rec]


def test_theme_tokens_require_all_mascot_states() -> None:
    mode = {"colors": {"bg": "#fff"}, "fonts": {"body": "sans"}}
    data = {"mode": {"plain": mode, "halloween": mode},
            "mascot": {"idle": "i.svg", "success": "s.svg", "alert": "a.svg"}}
    assert ThemeTokens.model_validate(data).mascot.alert == "a.svg"
    del data["mascot"]["alert"]  # type: ignore[attr-defined]
    with pytest.raises(ValidationError):
        ThemeTokens.model_validate(data)


@pytest.mark.parametrize("stage", ["start", "extract", "verify", "edit", "approve", "reject", "limit", "transcribe"])
def test_stage_error_carries_stage_name(stage: str) -> None:
    err = StageError(stage, "boom")  # type: ignore[arg-type]
    assert err.stage == stage and err.message == "boom"
    assert stage in str(err) and "boom" in str(err)
    with pytest.raises(StageError):
        raise err


def test_pack_error_message() -> None:
    assert str(PackError("missing part: rules")) == "missing part: rules"


def _unknown_field_cases() -> list[tuple[type, dict]]:
    return [
        (Finding, {"rule_id": "r", "severity": "info", "message": "m", "evidence": {}}),
        (AuditEntry, {"at": NOW, "kind": "edit", "field_path": "x"}),
        (Extraction, {"id": "x", "pack": "p", "claims": {}, "model": "m",
                      "prompt_version": "v1", "created_at": NOW}),
        (Review, {"id": "v", "pack": "p", "owner": "o",
                  "extraction": make_extraction(), "claims": {}}),
        (Record, {"id": "r", "pack": "p", "owner": "o", "claims": {}, "findings": [],
                  "model": "m", "prompt_version": "v1", "approved_at": NOW}),
    ]


@pytest.mark.parametrize("model,data", _unknown_field_cases(), ids=lambda v: getattr(v, "__name__", ""))
def test_models_reject_unknown_fields(model: type, data: dict) -> None:
    model(**data)  # valid without the extra field
    with pytest.raises(ValidationError):
        model(**data, unexpected=1)
