"""Shared data models. Generic: no domain logic."""

from collections.abc import Sequence
from enum import StrEnum
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Severity(StrEnum):
    info = "info"
    warning = "warning"
    error = "error"


class Claim(BaseModel):
    """Base class for Domain Pack claim schemas."""

    model_config = ConfigDict(extra="forbid")


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(description="Id of the rule that produced this finding.")
    severity: Severity
    message: str
    evidence: dict[str, Any] = Field(description="Values that triggered the rule.")
    fields: list[str] = Field(
        default_factory=list,
        description='Claim field paths the finding is about, for example "subtotal" or "items.0.line_total".',
    )
    fix: dict[str, Any] | None = Field(
        default=None,
        description="Field path to value: a correction the rule worked out itself, never the model. Applied only by a person.",
    )


class AuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at: AwareDatetime
    kind: Literal["extraction", "edit"]
    field_path: str
    old: Any = None
    new: Any = None


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    pack: str
    claims: dict[str, Any] = Field(description="Claims validated by the pack schema.")
    model: str = Field(description="Model that produced the extraction.")
    prompt_version: str
    created_at: AwareDatetime


class ReviewStatus(StrEnum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    pack: str
    owner: str
    extraction: Extraction
    claims: dict[str, Any]
    findings: list[Finding] = Field(default_factory=list)
    edits: list[AuditEntry] = Field(default_factory=list)
    status: ReviewStatus = ReviewStatus.pending


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    pack: str
    owner: str
    claims: dict[str, Any]
    findings: list[Finding]
    model: str
    prompt_version: str
    approved_at: AwareDatetime
    audit: list[AuditEntry] = Field(default_factory=list)


class RuleContext(BaseModel):
    now: AwareDatetime  # current UTC time, supplied by Core
    history: Sequence[Record]  # earlier Records of the same owner only, read-only


class ThemeColors(BaseModel):
    model_config = ConfigDict(extra="forbid")
    colors: dict[str, str]
    fonts: dict[str, str]


class ThemeModes(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plain: ThemeColors
    halloween: ThemeColors


class MascotStates(BaseModel):
    """Image paths for each mascot state. All three are required."""

    model_config = ConfigDict(extra="forbid")
    idle: str
    success: str
    alert: str


class ThemeTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: ThemeModes
    mascot: MascotStates
