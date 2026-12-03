"""Generates the Receipt Checker sample receipts. Deterministic: same output every run.

Each sample is a pair of files in this folder:
  <name>.txt           the receipt as plain printed text, what a user pastes or a model reads
  <name>.json          the expected extraction (ReceiptClaims), or for the rejected sample the
                       raw model output that the schema must reject
  <name>.history.json  earlier claims, only for the samples that need earlier Records

There is no randomness and no clock: every value below is fixed. All store names are
invented. Any resemblance to a real business is accidental.

  python -m apps.receipt_checker.samples.generate           write the files
  python -m apps.receipt_checker.samples.generate --check   exit 1 if the files on disk differ
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

Item = tuple[str, str, str, str]  # name, quantity, unit price, line total


@dataclass(frozen=True)
class Receipt:
    store: str
    currency: str
    date: str | None  # ISO 8601 with a UTC offset, or None when the receipt prints no date
    items: tuple[Item, ...]
    subtotal: str | None
    tax: str | None
    total: str
    # printed lines between subtotal and tax (service charge, discount, rounding): (label, signed amount).
    # Their net is the other_charges claim. The claim is left out when there are none.
    other_lines: tuple[tuple[str, str], ...] = ()
    tax_label: str | None = None  # overrides the default tax label, e.g. "PB1"
    note_lines: tuple[str, ...] = ()  # informational lines after the total, e.g. a tax already included


@dataclass(frozen=True)
class Sample:
    name: str
    receipt: Receipt
    expected_rules: tuple[str, ...] = ()  # rule ids the rules must report, in order
    history: tuple[Receipt, ...] = ()  # earlier receipts of the same owner
    rejected: bool = False  # the schema must reject the receipt


# ---- clean receipts: no Finding ----------------------------------------------------

CLEAN_USD = Receipt(
    "Velmora Cafe", "USD", "2026-05-30T10:15:00+00:00",
    (("Latte", "1", "12.49", "12.49"), ("Mocha", "1", "12.49", "12.49"), ("Croissant", "2", "3.20", "6.40")),
    "31.38", "2.51", "33.89",
)
CLEAN_IDR = Receipt(
    "Warung Kelindra", "IDR", "2026-05-30T12:40:00+07:00",
    (("Nasi goreng", "2", "25000", "50000"), ("Es teh", "2", "5000", "10000"), ("Ayam bakar", "1", "32000", "32000")),
    "92000", "9200", "101200",
)
NULL_TAX_IDR = Receipt(  # the receipt prints a subtotal but no tax line
    "Warung Selira", "IDR", "2026-05-24T11:45:00+07:00",
    (("Mie ayam", "2", "15000", "30000"), ("Es teh", "2", "4000", "8000")),
    "38000", None, "38000",
)
SERVICE_CHARGE_IDR = Receipt(  # 100000 + service 5000 + tax 10500 (10% of 105000) is 115500
    "Rumah Makan Selindra", "IDR", "2026-05-31T19:20:00+07:00",
    (("Gurame bakar", "1", "55000", "55000"), ("Cumi goreng", "1", "30000", "30000"),
     ("Es kelapa muda", "3", "5000", "15000")),
    "100000", "10500", "115500", other_lines=(("Service 5%", "5000"),), tax_label="PB1",
)
DISCOUNT_USD = Receipt(  # 50.00 - 4.75 discount + tax 3.62 (8% of 45.25) is 48.87
    "Hollin Bakery", "USD", "2026-05-31T09:30:00+00:00",
    (("Rye loaf", "2", "7.50", "15.00"), ("Berry tart", "4", "5.25", "21.00"),
     ("Seed roll", "6", "1.50", "9.00"), ("Honey bun", "2", "2.50", "5.00")),
    "50.00", "3.62", "48.87", other_lines=(("Member discount", "-4.75"),),
)

NO_DATE_IDR = Receipt(  # a receipt that prints no date: the date claim is null and no date rule can fire
    "Toko Sumber Jaya", "IDR", None,
    (("Indomie goreng", "5", "3500", "17500"), ("Teh celup", "2", "12500", "25000")),
    "42500", None, "42500",
)
INCLUDED_TAX_IDR = Receipt(  # the printed PPN is already inside the prices, so the tax claim is null
    "Minimart Kusuma", "IDR", "2026-05-30T06:10:00+07:00",
    (("Susu UHT", "1", "8700", "8700"), ("Kopi sachet", "1", "42900", "42900")),
    "51600", None, "42400", other_lines=(("Diskon", "-9200"),),
    note_lines=("DPP 38.198   PPN 4.202 (termasuk)", "Tunai Rp 50.000", "Kembalian Rp 7.600"),
)
# ---- planted errors: each trips exactly one rule -----------------------------------

LINE_SUM_USD = Receipt(  # the lines add up to 19.99, the printed subtotal is 21.99
    "Pandrel Market", "USD", "2026-05-28T17:05:00+00:00",
    (("Notebook", "3", "2.50", "7.50"), ("Pen set", "2", "4.25", "8.50"), ("Tape", "1", "3.99", "3.99")),
    "21.99", "1.76", "23.75",
)
SUBTOTAL_TAX_IDR = Receipt(  # 75000 + 8250 is 83250, the printed total is 85250
    "Toko Sarenja", "IDR", "2026-05-27T09:20:00+07:00",
    (("Minyak goreng", "2", "18000", "36000"), ("Gula", "1", "16500", "16500"), ("Teh celup", "3", "7500", "22500")),
    "75000", "8250", "85250",
)
SUBTOTAL_TAX_USD = Receipt(  # 30.75 + 2.46 (8%) is 33.21, the printed total is 35.21
    "Marlow Diner", "USD", "2026-05-27T12:35:00+00:00",
    (("Cheeseburger", "2", "9.75", "19.50"), ("Fries", "1", "4.25", "4.25"), ("Lemonade", "2", "3.50", "7.00")),
    "30.75", "2.46", "35.21",
)
QTY_PRICE_USD = Receipt(  # 2 x 6.50 is 13.00, the printed line total is 14.00
    "Orlith Deli", "USD", "2026-05-26T13:00:00+00:00",
    (("Sandwich", "2", "6.50", "14.00"), ("Soup", "1", "4.75", "4.75"), ("Iced tea", "2", "2.25", "4.50")),
    "23.25", "1.86", "25.11",
)
DUPLICATE_IDR = Receipt(
    "Warung Mendari", "IDR", "2026-05-25T19:30:00+07:00",
    (("Sate ayam", "2", "28000", "56000"), ("Lontong", "2", "4000", "8000"), ("Es jeruk", "2", "6000", "12000")),
    "76000", "7600", "83600",
)
DUPLICATE_EARLIER = Receipt(  # the same receipt, scanned two minutes earlier
    DUPLICATE_IDR.store, "IDR", "2026-05-25T19:28:00+07:00", DUPLICATE_IDR.items, "76000", "7600", "83600",
)


def _cold_brew(date: str, price: str) -> Receipt:
    return Receipt("Quillon Cafe", "USD", f"{date}T09:00:00+00:00", (("Cold brew", "1", price, price),), price, None, price)


UNUSUAL_USD = Receipt(  # Cold brew usually costs 4.50, today it is 12.00
    "Quillon Cafe", "USD", "2026-05-29T08:10:00+00:00",
    (("Cold brew", "1", "12.00", "12.00"), ("Muffin", "1", "3.50", "3.50")),
    "15.50", "1.24", "16.74",
)
UNUSUAL_EARLIER = (
    _cold_brew("2026-05-02", "4.50"), _cold_brew("2026-05-09", "4.50"),
    _cold_brew("2026-05-16", "4.75"), _cold_brew("2026-05-23", "4.50"),
)
FUTURE_DATE_USD = Receipt(  # a printer clock set far in the future
    "Zandor Kitchen", "USD", "2099-01-15T12:00:00+00:00",
    (("Burger", "1", "9.90", "9.90"), ("Fries", "1", "3.50", "3.50"), ("Cola", "2", "1.75", "3.50")),
    "16.90", "1.35", "18.25",
)
OLD_DATE_IDR = Receipt(  # far more than five years before the test clock
    "Toko Lumeria", "IDR", "2019-08-17T10:00:00+07:00",
    (("Roti tawar", "2", "15000", "30000"), ("Selai", "1", "22000", "22000")),
    "52000", "5200", "57200",
)

# ---- unsupported currency: the schema must reject it -------------------------------

EUR_RAW = Receipt(
    "Cafe Orvelle", "EUR", "2026-05-23T14:10:00+00:00",
    (("Croissant", "2", "1.80", "3.60"), ("Espresso", "2", "1.20", "2.40")),
    "6.00", "0.60", "6.60",
)

SAMPLES: tuple[Sample, ...] = (
    Sample("clean_usd", CLEAN_USD),
    Sample("clean_idr", CLEAN_IDR),
    Sample("null_tax_idr", NULL_TAX_IDR),
    Sample("clean_idr_service_charge", SERVICE_CHARGE_IDR),
    Sample("clean_usd_discount", DISCOUNT_USD),
    Sample("no_date_idr", NO_DATE_IDR),
    Sample("included_tax_idr", INCLUDED_TAX_IDR),
    Sample("planted_line_sum_matches_subtotal_usd", LINE_SUM_USD, ("line_sum_matches_subtotal",)),
    Sample("planted_subtotal_plus_tax_equals_total_idr", SUBTOTAL_TAX_IDR, ("subtotal_plus_tax_equals_total",)),
    Sample("planted_subtotal_plus_tax_equals_total_usd", SUBTOTAL_TAX_USD, ("subtotal_plus_tax_equals_total",)),
    Sample("planted_qty_times_price_equals_line_usd", QTY_PRICE_USD, ("qty_times_price_equals_line",)),
    Sample("planted_possible_duplicate_idr", DUPLICATE_IDR, ("possible_duplicate",), (DUPLICATE_EARLIER,)),
    Sample("planted_unusual_price_usd", UNUSUAL_USD, ("unusual_price",), UNUSUAL_EARLIER),
    Sample("planted_implausible_date_future_usd", FUTURE_DATE_USD, ("implausible_date",)),
    Sample("planted_implausible_date_past_idr", OLD_DATE_IDR, ("implausible_date",)),
    Sample("unsupported_currency_eur", EUR_RAW, rejected=True),
)

# ---- rendering ---------------------------------------------------------------------

WIDTH = 40
RULE_LINE = "-" * WIDTH
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
LABELS = {"USD": ("Subtotal", "Tax"), "IDR": ("Subtotal", "PPN"), "EUR": ("Subtotal", "VAT")}
SAMPLE_SUFFIXES = {".txt", ".json"}
SWAP_SEPARATORS = str.maketrans({",": ".", ".": ","})


def printed_amount(currency: str, amount: str) -> str:
    """An amount the way the receipt prints it: Rp 1.250.000, $1,234.50, 1.234,50 EUR."""
    value = Decimal(amount)
    if value < 0:
        return "-" + printed_amount(currency, str(-value))
    if currency == "IDR":
        return "Rp " + f"{int(value):,}".replace(",", ".")
    if currency == "USD":
        return "$" + f"{value:,}"
    return f"{value:,.2f}".translate(SWAP_SEPARATORS) + " \u20ac"


def printed_date(iso: str) -> str:
    moment = datetime.fromisoformat(iso)
    return f"{moment.day:02d} {MONTHS[moment.month - 1]} {moment.year} {moment.hour:02d}:{moment.minute:02d}"


def _row(left: str, right: str) -> str:
    return left + right.rjust(max(WIDTH - len(left), len(right) + 1))


def render_text(receipt: Receipt) -> str:
    cur = receipt.currency
    lines = [receipt.store.upper()]
    if receipt.date is not None:
        lines.append(printed_date(receipt.date))
    lines.append(RULE_LINE)
    for name, quantity, unit_price, line_total in receipt.items:
        lines += [name, _row(f"  {quantity} x {printed_amount(cur, unit_price)}", printed_amount(cur, line_total))]
    lines.append(RULE_LINE)
    subtotal_label, tax_label = LABELS[cur]
    rows = [(subtotal_label, receipt.subtotal), *receipt.other_lines, (receipt.tax_label or tax_label, receipt.tax)]
    for label, amount in rows:
        if amount is not None:
            lines.append(_row(label, printed_amount(cur, amount)))
    lines.append(_row("TOTAL", printed_amount(cur, receipt.total)))
    lines += [*receipt.note_lines, "", "Thank you!"]
    return "\n".join(lines) + "\n"


def net_other_charges(receipt: Receipt) -> str:
    """The signed net of the printed service charge, discount and rounding lines."""
    return str(sum((Decimal(amount) for _, amount in receipt.other_lines), Decimal(0)))


def to_claims(receipt: Receipt) -> dict:
    claims = {
        "store": receipt.store,
        "currency": receipt.currency,
        "date": receipt.date,
        "items": [
            {"name": name, "quantity": quantity, "unit_price": unit_price, "line_total": line_total}
            for name, quantity, unit_price, line_total in receipt.items
        ],
        "subtotal": receipt.subtotal,
        "tax": receipt.tax,
    }
    if receipt.other_lines:  # older samples have no such lines, so their files stay as they were
        claims["other_charges"] = net_other_charges(receipt)
    claims["total"] = receipt.total
    return claims


def _json(data: object) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def build_samples() -> list[Sample]:
    return list(SAMPLES)


def render_files() -> dict[str, str]:
    """File name -> content, for every file this script owns."""
    files: dict[str, str] = {}
    for sample in SAMPLES:
        files[f"{sample.name}.txt"] = render_text(sample.receipt)
        files[f"{sample.name}.json"] = _json(to_claims(sample.receipt))
        if sample.history:
            files[f"{sample.name}.history.json"] = _json([to_claims(r) for r in sample.history])
    return files


# ---- writing and checking ----------------------------------------------------------


def _stale_files(directory: Path, expected: set[str]) -> list[str]:
    found = (p.name for p in directory.glob("*") if p.is_file() and p.suffix in SAMPLE_SUFFIXES)
    return sorted(name for name in found if name not in expected)


def write(directory: Path) -> list[str]:
    """Write every sample file and remove stale .txt and .json files. Returns the written names."""
    files = render_files()
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (directory / name).write_bytes(content.encode("utf-8"))
    for name in _stale_files(directory, set(files)):
        (directory / name).unlink()
    return sorted(files)


def check(directory: Path) -> list[str]:
    """Problems found when comparing the folder with what this script would write."""
    files = render_files()
    problems = []
    for name, content in sorted(files.items()):
        path = directory / name
        if not path.is_file():
            problems.append(f"missing: {name}")
        elif path.read_bytes() != content.encode("utf-8"):
            problems.append(f"differs: {name}")
    problems += [f"unexpected: {name}" for name in _stale_files(directory, set(files))]
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate the Receipt Checker sample receipts.")
    parser.add_argument("--check", action="store_true", help="exit 1 if the files on disk differ")
    args = parser.parse_args(argv)
    directory = Path(__file__).parent
    if args.check:
        problems = check(directory)
        for problem in problems:
            print(problem, file=sys.stderr)
        print("Samples are up to date." if not problems else "Samples are out of date. Run without --check.")
        return 1 if problems else 0
    print(f"Wrote {len(write(directory))} files to {directory}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
