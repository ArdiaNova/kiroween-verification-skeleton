"""Turns the fixed fields an adapter sends into the one-line hint for the model.

An adapter never writes hint text itself and never passes raw user text. It hands
the fields it received to build_hint, and gets back one of two fixed sentences, or
None. An invalid value raises ValueError.
"""

from __future__ import annotations

from typing import Any

CURRENCIES = ("IDR", "USD")


def build_hint(fields: dict[str, Any]) -> str | None:
    """The hint for the receipt currency, or None when no currency was given."""
    currency = fields.get("currency")
    if currency is None:
        return None
    if not isinstance(currency, str) or currency not in CURRENCIES:
        raise ValueError('The currency must be "IDR" or "USD".')
    return f"The receipt currency is {currency}."
