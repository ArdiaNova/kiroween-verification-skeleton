"""Error types shared by the Core and its adapters."""

from typing import Literal

Stage = Literal["start", "extract", "verify", "edit", "approve", "reject", "limit"]


class StageError(Exception):
    """A pipeline stage failed. The pipeline stops and reports which stage."""

    def __init__(self, stage: Stage, message: str) -> None:
        super().__init__(f"[{stage}] {message}")
        self.stage: Stage = stage
        self.message: str = message


class PackError(Exception):
    """A Domain Pack is invalid or incomplete."""
