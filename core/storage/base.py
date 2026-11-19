"""Storage interface for approved Records."""

from __future__ import annotations

from typing import Protocol

from core.models import Record


class Storage(Protocol):
    def save(self, record: Record) -> str:
        """Save a Record and its audit entries in one transaction. Returns the id."""
        ...

    def get(self, record_id: str) -> Record:
        """Return the Record. Raises KeyError if it does not exist."""
        ...

    def list(self, pack: str, owner: str, limit: int) -> list[Record]:
        """Newest first. Only Records of this pack and this owner."""
        ...
