"""Receipt Checker rules. Pure functions: no I/O, no model calls, no real clock.

Money is Decimal. Every amount is rounded to the minor unit of the receipt's
currency (IDR: 0 decimals, USD: 2) with ROUND_HALF_UP before it is compared. Two
amounts that should be equal are a mismatch only if they differ by more than
TOLERANCE, which is counted in minor units (1 = one rupiah or one cent) and is 0.
All arithmetic runs in a wide decimal context, so products and sums are exact.
The current time comes only from ctx.now.

History never mixes currencies. Dates are compared as printed: the calendar date
of a receipt is its date in the UTC offset it was extracted with. Amounts in
evidence are plain strings.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal
from functools import reduce
from typing import Any

from pydantic import ValidationError

from apps.receipt_checker.schema import ReceiptClaims
from core.models import Finding, Record, RuleContext, Severity

MINOR_UNIT_DIGITS = {"IDR": 0, "USD": 2}  # decimals of each supported currency's minor unit
TOLERANCE = Decimal("0")  # allowed difference in minor units (1 = one rupiah, one cent)
UNUSUAL_HIGH_RATIO = Decimal("2")  # flag a price above 2x the usual (median) price
UNUSUAL_LOW_RATIO = Decimal("0.5")  # flag a price below 0.5x the usual (median) price
MIN_PRICE_HISTORY = 3  # earlier prices of an item needed before it can look unusual
MAX_FUTURE = timedelta(days=1)  # a receipt may be dated at most this far after ctx.now
MAX_AGE = timedelta(days=1826)  # about five years before ctx.now

_CTX = Context(prec=60, rounding=ROUND_HALF_UP)


# ---- helpers ------------------------------------------------------------------


def _unit(currency: str) -> Decimal:
    """The value of one minor unit: 1 for IDR, 0.01 for USD."""
    return Decimal(1).scaleb(-MINOR_UNIT_DIGITS[currency])


def _round(value: Decimal, currency: str) -> Decimal:
    return _CTX.quantize(value, _unit(currency))


def _tolerance(currency: str) -> Decimal:
    return _CTX.multiply(TOLERANCE, _unit(currency))


def _differs(a: Decimal, b: Decimal, currency: str) -> bool:
    return _CTX.abs(_CTX.subtract(a, b)) > _tolerance(currency)


def _sum(values: Any, currency: str) -> Decimal:
    return _round(reduce(_CTX.add, values, Decimal(0)), currency)


def _text(value: Decimal) -> str:
    return format(value, "f")


def _money(value: Decimal, currency: str) -> str:
    return f"{_text(value)} {currency}"


def _name_key(name: str) -> str:
    return name.strip().casefold()


def _finding(
    rule_id: str,
    severity: Severity,
    message: str,
    evidence: dict[str, Any],
    fields: list[str] | None = None,
    fix: dict[str, str] | None = None,
) -> Finding:
    return Finding(rule_id=rule_id, severity=severity, message=message, evidence=evidence, fields=fields or [], fix=fix)


def _past_receipts(ctx: RuleContext) -> list[tuple[Record, ReceiptClaims]]:
    """Earlier Records read as receipts. A Record that does not parse is skipped.

    A Record without a currency field is read as USD, the schema default.
    """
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


def _line_sum_target(claims: ReceiptClaims) -> tuple[str, Decimal] | None:
    """What the line totals must add up to: the subtotal, or else the total of a simple
    receipt (no tax, no other charges, at least one item), such as a handwritten nota."""
    if claims.subtotal is not None:
        return "subtotal", claims.subtotal
    if claims.tax is None and claims.other_charges is None and claims.items:
        return "total", claims.total
    return None


def line_sum_matches_subtotal(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Error if the line totals do not add up to the subtotal.

    With no subtotal, a receipt with no tax and no other charges is checked against its
    total instead. Otherwise a null subtotal skips the check.
    """
    target = _line_sum_target(claims)
    if target is None:
        return []
    name, raw = target
    cur = claims.currency
    line_sum = _sum((_round(item.line_total, cur) for item in claims.items), cur)
    expected = _round(raw, cur)
    if not _differs(line_sum, expected, cur):
        return []
    message = f"The line totals add up to {_money(line_sum, cur)}, but the {name} is {_money(expected, cur)}."
    evidence = {
        "currency": cur,
        "line_total_sum": _text(line_sum),
        name: _text(expected),
        "difference": _text(_CTX.subtract(expected, line_sum)),
        "item_count": len(claims.items),
        "tolerance": _text(_tolerance(cur)),
    }
    return [_finding("line_sum_matches_subtotal", Severity.error, message, evidence, [name], {name: _text(line_sum)})]


def subtotal_plus_tax_equals_total(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Error if subtotal + tax + other_charges is not the total.

    other_charges is the net of service charge, discounts and rounding. A null
    other_charges counts as zero. Skipped if subtotal or tax is null.
    """
    if claims.subtotal is None or claims.tax is None:
        return []
    cur = claims.currency
    subtotal, tax = _round(claims.subtotal, cur), _round(claims.tax, cur)
    other = _round(Decimal(0) if claims.other_charges is None else claims.other_charges, cur)
    expected = _CTX.add(_CTX.add(subtotal, tax), other)
    total = _round(claims.total, cur)
    if not _differs(expected, total, cur):
        return []
    parts = f"The subtotal {_money(subtotal, cur)} plus the tax {_money(tax, cur)}"
    if claims.other_charges is not None:
        parts += f" plus other charges {_money(other, cur)}"
    message = f"{parts} is {_money(expected, cur)}, but the total is {_money(total, cur)}."
    evidence = {
        "currency": cur,
        "subtotal": _text(subtotal),
        "tax": _text(tax),
        "other_charges": _text(other),
        "expected_total": _text(expected),
        "total": _text(total),
        "difference": _text(_CTX.subtract(total, expected)),
        "tolerance": _text(_tolerance(cur)),
    }
    fields = ["subtotal", "tax", "total"] + (["other_charges"] if claims.other_charges is not None else [])
    return [_finding("subtotal_plus_tax_equals_total", Severity.error, message, evidence, fields, {"total": _text(expected)})]


def qty_times_price_equals_line(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """One error for each item whose quantity times unit price is not its line total."""
    cur = claims.currency
    findings = []
    for index, item in enumerate(claims.items):
        expected = _round(_CTX.multiply(item.quantity, item.unit_price), cur)
        line_total = _round(item.line_total, cur)
        if not _differs(expected, line_total, cur):
            continue
        message = (
            f'"{item.name}": {_text(item.quantity)} x {_text(item.unit_price)} is '
            f"{_money(expected, cur)}, but the line total is {_money(line_total, cur)}."
        )
        evidence = {
            "currency": cur,
            "item_index": index,
            "item": item.name,
            "quantity": _text(item.quantity),
            "unit_price": _text(item.unit_price),
            "expected_line_total": _text(expected),
            "line_total": _text(line_total),
            "tolerance": _text(_tolerance(cur)),
        }
        path = f"items.{index}.line_total"
        findings.append(_finding("qty_times_price_equals_line", Severity.error, message, evidence, [path], {path: _text(expected)}))
    return findings


# ---- history rules -------------------------------------------------------------


def _receipt_key(claims: ReceiptClaims) -> tuple[str, str, Decimal, date] | None:
    """Store, currency, total and printed date. None without a date: such a receipt cannot be matched."""
    if claims.date is None:
        return None
    cur = claims.currency
    return (_name_key(claims.store), cur, _round(claims.total, cur), claims.date.date())


def possible_duplicate(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if an earlier Record has the same store, currency, total, and printed date."""
    key = _receipt_key(claims)
    if key is None:
        return []
    matches = [record.id for record, past in _past_receipts(ctx) if _receipt_key(past) == key]
    if not matches:
        return []
    store, cur, total, day = claims.store.strip(), key[1], key[2], key[3].isoformat()
    message = (
        f'A receipt from "{store}" with total {_money(total, cur)} on {day} is already saved. '
        "This may be a duplicate."
    )
    evidence = {
        "store": store, "currency": cur, "total": _text(total), "date": day,
        "matching_record_ids": matches,
    }
    return [_finding("possible_duplicate", Severity.warning, message, evidence, ["store", "total", "date"])]


def _earlier_prices(ctx: RuleContext, currency: str) -> dict[str, list[Decimal]]:
    """Earlier unit prices by item name. Only records in the same currency count."""
    prices: dict[str, list[Decimal]] = {}
    for _, past in _past_receipts(ctx):
        if past.currency != currency:
            continue
        for item in past.items:
            if key := _name_key(item.name):
                prices.setdefault(key, []).append(_round(item.unit_price, currency))
    return prices


def unusual_price(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if an item's price is far from the median of its earlier prices.

    Needs at least MIN_PRICE_HISTORY earlier prices in the same currency. Flags a
    price above UNUSUAL_HIGH_RATIO times the median or below UNUSUAL_LOW_RATIO times it.
    """
    cur = claims.currency
    earlier = _earlier_prices(ctx, cur)
    findings = []
    for index, item in enumerate(claims.items):
        known = earlier.get(_name_key(item.name), [])
        if len(known) < MIN_PRICE_HISTORY:
            continue
        price, median = _round(item.unit_price, cur), _median(known)
        if median <= 0:
            continue
        if price > _CTX.multiply(median, UNUSUAL_HIGH_RATIO):
            direction = "higher"
        elif price < _CTX.multiply(median, UNUSUAL_LOW_RATIO):
            direction = "lower"
        else:
            continue
        message = (
            f'The price of "{item.name}" is {_money(price, cur)}, which is unusually {direction} '
            f"than the usual {_money(median, cur)} (median of {len(known)} earlier prices)."
        )
        evidence = {
            "currency": cur,
            "item_index": index,
            "item": item.name,
            "unit_price": _text(price),
            "median_price": _text(median),
            "earlier_price_count": len(known),
            "direction": direction,
            "high_ratio": _text(UNUSUAL_HIGH_RATIO),
            "low_ratio": _text(UNUSUAL_LOW_RATIO),
        }
        findings.append(_finding("unusual_price", Severity.warning, message, evidence, [f"items.{index}.unit_price"]))
    return findings


# ---- date rule -----------------------------------------------------------------


def implausible_date(claims: ReceiptClaims, ctx: RuleContext) -> list[Finding]:
    """Warning if the date is more than a day after ctx.now or more than five years before it. No date, no check."""
    if claims.date is None:
        return []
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
    return [_finding("implausible_date", Severity.warning, message, evidence, ["date"])]


RULES = [
    line_sum_matches_subtotal,
    subtotal_plus_tax_equals_total,
    qty_times_price_equals_line,
    possible_duplicate,
    unusual_price,
    implausible_date,
]
