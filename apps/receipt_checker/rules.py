"""Receipt Checker rules. Pure functions: no I/O, no model calls, no real clock.

Money is Decimal. Every amount is rounded to whole rupiah (IDR) with ROUND_HALF_UP
before it is compared, and two amounts that should be equal are a mismatch only if
they differ by more than TOLERANCE. All arithmetic runs in a wide decimal context,
so products and sums are exact. The current time comes only from ctx.now.

Dates are compared as printed: the calendar date of a receipt is its date in the
UTC offset it was extracted with. Amounts in evidence are plain strings.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from functools import reduce
from typing import Any

from pydantic import ValidationError

from apps.receipt_checker.schema import ReceiptClaims
from core.models import Finding, Record, RuleContext, Severity

TOLERANCE = Decimal("0")  # whole rupiah two equal amounts may differ by
UNUSUAL_HIGH_RATIO = Decimal("2")  # flag a price above 2x the usual (median) price
UNUSUAL_LOW_RATIO = Decimal("0.5")  # flag a price below 0.5x the usual (median) price
MIN_PRICE_HISTORY = 3  # earlier prices of an item needed before it can look unusual
MAX_FUTURE = timedelta(days=1)  # a receipt may be dated at most this far after ctx.now
MAX_AGE = timedelta(days=1826)  # about five years before ctx.now

_CTX = Context(prec=60, rounding=ROUND_HALF_UP)
_RUPIAH = Decimal(1)


# ---- helpers ------------------------------------------------------------------


def _rupiah(value: Decimal) -> Decimal:
    return _CTX.quantize(value, _RUPIAH)


def _text(value: Decimal) -> str:
    return format(value, "f")


def _differs(a: Decimal, b: Decimal) -> bool:
    return _CTX.abs(_CTX.subtract(a, b)) > TOLERANCE


def _sum(values: Any) -> Decimal:
    return reduce(_CTX.add, values, Decimal(0))


def _name_key(name: str) -> str:
    return name.strip().casefold()


def _finding(rule_id: str, severity: Severity, message: str, evidence: dict[str, Any]) -> Finding:
    return Finding(rule_id=rule_id, severity=severity, message=message, evidence=evidence)


def _past_receipts(ctx: RuleContext) -> list[tuple[Record, ReceiptClaims]]:
    """Earlier Records read as receipts. A Record that does not parse is skipped."""
    parsed = []
    for record in ctx.history:
        try:
            parsed.append((record, ReceiptClaims.model_validate(record.claims)))
        except ValidationError:
            continue
    return parsed


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return _CTX.divide(_CTX.add(ordered[middle - 1], ordered[middle]), Decimal(2))


# ---- arithmetic rules ----------------------------------------------------------


def line_sum_matches_subtotal(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Error if the line totals do not add up to the subtotal. Skipped if subtotal is null."""
    if claims.subtotal is None:
        return []
    line_sum = _sum(_rupiah(item.line_total) for item in claims.items)
    subtotal = _rupiah(claims.subtotal)
    if not _differs(line_sum, subtotal):
        return []
    message = f"The line totals add up to {_text(line_sum)}, but the subtotal is {_text(subtotal)}."
    evidence = {
        "line_total_sum": _text(line_sum),
        "subtotal": _text(subtotal),
        "difference": _text(_CTX.subtract(subtotal, line_sum)),
        "item_count": len(claims.items),
        "tolerance": _text(TOLERANCE),
    }
    return [_finding("line_sum_matches_subtotal", Severity.error, message, evidence)]


def subtotal_plus_tax_equals_total(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Error if subtotal plus tax is not the total. Skipped if subtotal or tax is null."""
    if claims.subtotal is None or claims.tax is None:
        return []
    subtotal, tax = _rupiah(claims.subtotal), _rupiah(claims.tax)
    expected, total = _CTX.add(subtotal, tax), _rupiah(claims.total)
    if not _differs(expected, total):
        return []
    message = (
        f"The subtotal {_text(subtotal)} plus the tax {_text(tax)} is {_text(expected)}, "
        f"but the total is {_text(total)}."
    )
    evidence = {
        "subtotal": _text(subtotal),
        "tax": _text(tax),
        "expected_total": _text(expected),
        "total": _text(total),
        "difference": _text(_CTX.subtract(total, expected)),
        "tolerance": _text(TOLERANCE),
    }
    return [_finding("subtotal_plus_tax_equals_total", Severity.error, message, evidence)]


def qty_times_price_equals_line(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """One error for each item whose quantity times unit price is not its line total."""
    findings = []
    for index, item in enumerate(claims.items):
        expected = _rupiah(_CTX.multiply(item.quantity, item.unit_price))
        line_total = _rupiah(item.line_total)
        if not _differs(expected, line_total):
            continue
        message = (
            f'"{item.name}": {_text(item.quantity)} x {_text(item.unit_price)} is {_text(expected)}, '
            f"but the line total is {_text(line_total)}."
        )
        evidence = {
            "item_index": index,
            "item": item.name,
            "quantity": _text(item.quantity),
            "unit_price": _text(item.unit_price),
            "expected_line_total": _text(expected),
            "line_total": _text(line_total),
            "tolerance": _text(TOLERANCE),
        }
        findings.append(_finding("qty_times_price_equals_line", Severity.error, message, evidence))
    return findings


# ---- history rules -------------------------------------------------------------


def _receipt_key(claims: ReceiptClaims) -> tuple[str, Decimal, date]:
    return (_name_key(claims.store), _rupiah(claims.total), claims.date.date())


def possible_duplicate(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if an earlier Record has the same store, total, and printed calendar date."""
    key = _receipt_key(claims)
    matches = [record.id for record, past in _past_receipts(ctx) if _receipt_key(past) == key]
    if not matches:
        return []
    store, total, day = claims.store.strip(), _text(key[1]), key[2].isoformat()
    message = f'A receipt from "{store}" with total {total} on {day} is already saved. This may be a duplicate.'
    evidence = {"store": store, "total": total, "date": day, "matching_record_ids": matches}
    return [_finding("possible_duplicate", Severity.warning, message, evidence)]


def _earlier_prices(ctx: RuleContext) -> dict[str, list[Decimal]]:
    prices: dict[str, list[Decimal]] = {}
    for _, past in _past_receipts(ctx):
        for item in past.items:
            if key := _name_key(item.name):
                prices.setdefault(key, []).append(_rupiah(item.unit_price))
    return prices


def unusual_price(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if an item's price is far from the median of its earlier prices.

    Needs at least MIN_PRICE_HISTORY earlier prices. Flags a price above
    UNUSUAL_HIGH_RATIO times the median or below UNUSUAL_LOW_RATIO times it.
    """
    earlier = _earlier_prices(ctx)
    findings = []
    for index, item in enumerate(claims.items):
        known = earlier.get(_name_key(item.name), [])
        if len(known) < MIN_PRICE_HISTORY:
            continue
        price, median = _rupiah(item.unit_price), _median(known)
        if median <= 0:
            continue
        if price > _CTX.multiply(median, UNUSUAL_HIGH_RATIO):
            direction = "higher"
        elif price < _CTX.multiply(median, UNUSUAL_LOW_RATIO):
            direction = "lower"
        else:
            continue
        message = (
            f'The price of "{item.name}" is {_text(price)}, which is unusually {direction} than '
            f"the usual {_text(median)} (median of {len(known)} earlier prices)."
        )
        evidence = {
            "item_index": index,
            "item": item.name,
            "unit_price": _text(price),
            "median_price": _text(median),
            "earlier_price_count": len(known),
            "direction": direction,
            "high_ratio": _text(UNUSUAL_HIGH_RATIO),
            "low_ratio": _text(UNUSUAL_LOW_RATIO),
        }
        findings.append(_finding("unusual_price", Severity.warning, message, evidence))
    return findings


# ---- date rule -----------------------------------------------------------------


def implausible_date(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if the date is more than a day after ctx.now or more than five years before it."""
    latest, earliest = ctx.now + MAX_FUTURE, ctx.now - MAX_AGE
    if claims.date > latest:
        reason = "is in the future"
    elif claims.date < earliest:
        reason = "is more than five years in the past"
    else:
        return []
    message = f"The receipt date {claims.date.isoformat()} {reason}."
    evidence = {
        "date": claims.date.isoformat(),
        "now": ctx.now.isoformat(),
        "latest_allowed": latest.isoformat(),
        "earliest_allowed": earliest.isoformat(),
    }
    return [_finding("implausible_date", Severity.warning, message, evidence)]


RULES = [
    line_sum_matches_subtotal,
    subtotal_plus_tax_equals_total,
    qty_times_price_equals_line,
    possible_duplicate,
    unusual_price,
    implausible_date,
]
