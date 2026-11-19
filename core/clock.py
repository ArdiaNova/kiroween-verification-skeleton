"""Injectable clock. Code that needs the time takes a Clock argument."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    """Default clock. The only place in the Core that reads real time."""
    return datetime.now(timezone.utc)
