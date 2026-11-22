# Design Document: ERP Dashboard

## Overview

The ERP Dashboard is a small, read-only page and JSON API inside the existing FastAPI web adapter. It shows what the system receives after a human approves a receipt: a list of approved receipts, a list of products with price statistics, a price movement timeline with a hand-drawn SVG chart, an audit view for each receipt, and JSON/CSV exports. The page is titled "What your system receives". It does not claim to be an ERP.

The dashboard adds no storage and no core code. It reads the Records that `core.pipeline.approve` already saved, through the existing `Storage.list(pack, owner, limit)` and `Storage.get(record_id)` methods. `list` already filters by pack and owner in SQL and loads the audit entries, so the dashboard needs no new query. All receipt-specific logic (name normalization, per-currency aggregation, price chart geometry, CSV and JSON export, demo data) lives in a new package `apps/receipt_checker/erp/` as pure functions. `core/` is not touched, and `tests/test_core_generic.py` keeps passing because no receipt words enter `core/`.

Demo data is kept apart from real data by pack name. Real Records have `pack = "receipt_checker"`. Demo Records have `pack = "receipt_checker_demo"`, which no pipeline route can produce, because routes only accept packs in the `ENABLED_PACKS` allowlist. Every API route takes `source=real|demo` and reads exactly one of the two. The two sources are never merged, and every response and export names its source.

### Design decisions

| Decision | Alternatives | Why this one |
|---|---|---|
| Read through `Storage.list` with a cap of 500 Records, filtered by owner in SQL | New aggregate SQL queries in core | Reuses tested owner isolation. No core change. 500 Records is far above what a demo visitor has. The response says when the list was truncated. |
| Pure aggregation in `apps/receipt_checker/erp/` | Aggregation in the route or in SQL | Pure functions are easy to test with Hypothesis and keep routes short, as `test_structure.py` demands. |
| Demo data stored as Records with a separate pack name | Owner prefix such as `demo:<ip>`; in-memory only | A visitor id can come from a trusted header, so an owner prefix can be imitated. The pack name is never taken from a request, so it cannot. |
| Demo seed saves Records directly with `Storage.save` | Replay samples through `start` and `approve` | Replay needs the registered pack name and would create real Records. The demo needs price history over several weeks and one visible human edit, which replay cannot produce. |
| Chart geometry computed on the server, drawn by the page | Server returns an SVG string; page computes the geometry | Geometry is a pure function that Hypothesis can test. The page only creates SVG elements with `createElementNS`, so there is no HTML string building. |
| Separate `adapters/web/erp.py` module installed by `create_app` | More routes inside `app.py` | `app.py` stays small. `test_structure.py` forbids routes that touch the store, so the dashboard routes get their own module and their own structure test. |
| Page files `erp.html`, `erp.js`, `erp.css` added to the fixed asset table | Reuse `index.html` | Keeps the review page unchanged and keeps the fixed-table rule (a URL never becomes a file path). |

## Architecture

```mermaid
graph TD
    Browser[Browser: erp.html, erp.js, erp.css] -->|GET /api/erp/...| Routes[adapters/web/erp.py routes]
    Browser -->|POST /api/erp/demo| Routes
    Routes -->|visitor id| Inputs[adapters/web/inputs.visitor_id_from]
    Routes -->|list / get| Store[core.storage Storage]
    Routes -->|Records| ErpPkg[apps/receipt_checker/erp]
    ErpPkg --> Rows[rows.py: parse and normalize]
    ErpPkg --> Products[products.py: aggregate, movement, chart]
    ErpPkg --> Audit[audit.py: audit view]
    ErpPkg --> Export[export.py: JSON and CSV]
    ErpPkg --> Demo[demo.py: demo Records]
    Routes -->|demo seed only| Store
    Store --> DB[(records, audit_entries)]
    Pipeline[core.pipeline.approve] -->|only writer of real Records| Store
```

### Data flow for a read

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as erp routes
    participant S as Storage
    participant E as erp package (pure)
    B->>R: GET /api/erp/products?source=real
    R->>R: owner = visitor id, pack = pack_for(source)
    R->>S: list(pack, owner, LIMIT + 1)
    S-->>R: Records (owner filtered in SQL)
    R->>E: product_rows(parse_records(records))
    E-->>R: ProductsView
    R-->>B: JSON, Cache-Control: no-store, security headers
```

### Data flow for the demo seed

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as erp routes
    participant E as erp.demo
    participant S as Storage
    B->>R: POST /api/erp/demo
    R->>E: demo_records(owner, now)
    E-->>R: Records with pack receipt_checker_demo, deterministic ids
    loop each Record
        R->>S: get(id) (KeyError means missing)
        R->>S: save(record) if missing
    end
    R-->>B: {source: "demo", added: n, total: m}
```

### Fixed routes

| Method | Path | Purpose |
|---|---|---|
| GET | `/erp` | The page (`erp.html`) |
| GET | `/static/erp.js`, `/static/erp.css` | Page script and style |
| GET | `/api/erp/records?source=` | Records list and per-currency totals |
| GET | `/api/erp/products?source=` | Product list |
| GET | `/api/erp/movement?source=&name=&currency=` | Timeline and chart geometry for one product |
| GET | `/api/erp/records/{record_id}/audit?source=` | Audit view for one Record |
| GET | `/api/erp/export/{kind}.{fmt}?source=` | Download. `kind` is `records` or `products`, `fmt` is `json` or `csv` |
| POST | `/api/erp/demo` | Load demo data for this visitor. The only write, and it only writes demo Records |

The paths do not collide with `GET /{pack}/samples` (two segments) or `POST /{pack}/start`. The dashboard routes are installed only when `receipt_checker` is in `ENABLED_PACKS`.

## Components and Interfaces

### Component 1: `apps/receipt_checker/erp/rows.py`

**Purpose**: Turn stored Records into typed rows. Pure.

```python
REAL_PACK = "receipt_checker"
DEMO_PACK = "receipt_checker_demo"

class LineRow(BaseModel):
    record_id: str
    name: str                 # as printed
    key: str                  # normalized name
    currency: str
    quantity: Decimal
    unit_price: Decimal
    when: datetime            # receipt date, or approved_at if the receipt has none
    estimated_when: bool      # True when `when` is approved_at
    store: str

class ReceiptRow(BaseModel):
    record_id: str
    store: str
    currency: str
    date: datetime | None
    total: Decimal
    approved_at: datetime
    item_count: int
    audit_entries: int        # every audit entry, including the extraction entry
    edits: int                # audit entries of kind "edit"
    lines: list[LineRow]

def normalize_name(name: str) -> str: ...
def parse_records(records: Sequence[Record]) -> tuple[list[ReceiptRow], int]:
    """Rows and the number of Records skipped because their claims do not parse."""
```

**Responsibilities**:
- Validate `record.claims` with `ReceiptClaims`. A Record that does not parse is skipped and counted, never raised.
- Compute `when` and `estimated_when`.
- Normalize product names: NFKC, strip, collapse inner whitespace, casefold.

### Component 2: `apps/receipt_checker/erp/products.py`

**Purpose**: Aggregate lines into products and build one product's timeline and chart geometry. Pure.

```python
class ProductRow(BaseModel):
    key: str
    name: str                 # name as printed on the latest purchase
    currency: str
    average_price: Decimal    # mean of unit prices, rounded to the currency minor unit
    last_price: Decimal
    total_quantity: Decimal
    purchases: int
    last_purchased: datetime

class MovementPoint(BaseModel):
    when: datetime
    estimated_when: bool
    quantity: Decimal
    unit_price: Decimal
    store: str
    record_id: str

class ChartPoint(BaseModel):
    x: int                    # inside the viewBox
    y: int
    when: datetime
    price: Decimal

class Chart(BaseModel):
    width: int
    height: int
    points: list[ChartPoint]
    price_min: Decimal
    price_max: Decimal
    first_when: datetime
    last_when: datetime

def product_rows(rows: Sequence[ReceiptRow]) -> list[ProductRow]: ...
def movement(rows: Sequence[ReceiptRow], key: str, currency: str) -> list[MovementPoint]: ...
def chart_geometry(points: Sequence[MovementPoint], width: int = 320, height: int = 160) -> Chart | None: ...
def totals_by_currency(rows: Sequence[ReceiptRow]) -> dict[str, Decimal]: ...
```

**Responsibilities**:
- Group by `(key, currency)`. Currencies are never summed, averaged or compared across groups.
- Use `ROUND_HALF_UP` and the currency minor unit (IDR 0 decimals, USD 2) for the average, with a wide `decimal.Context` so sums are exact. The minor unit table is read from `apps.receipt_checker.rules.MINOR_UNIT_DIGITS`.
- Sort deterministically so the output does not depend on input order.

### Component 3: `apps/receipt_checker/erp/audit.py`

**Purpose**: Build the audit view of one Record. Pure.

```python
class AuditLine(BaseModel):
    at: datetime
    kind: Literal["extraction", "edit"]
    field_path: str
    old_text: str | None      # compact JSON text, truncated
    new_text: str | None

class AuditView(BaseModel):
    record_id: str
    model: str
    prompt_version: str
    approved_at: datetime
    model_read: ReceiptSummary | None   # what the model read, from the extraction entry
    final: ReceiptSummary | None        # what was approved
    entries: list[AuditLine]            # in stored order
    findings: list[FindingView]         # rule findings at approval

def audit_view(record: Record) -> AuditView: ...
def value_text(value: Any, limit: int = 1000) -> str | None: ...
```

### Component 4: `apps/receipt_checker/erp/export.py`

**Purpose**: Serialize views to JSON and CSV. Pure.

```python
FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")

def csv_cell(value: str) -> str:
    """Neutralize a spreadsheet formula. Plain Decimal strings pass unchanged."""
def records_csv(rows: Sequence[ReceiptRow], source: str) -> str: ...
def products_csv(products: Sequence[ProductRow], source: str) -> str: ...
def records_json(rows: Sequence[ReceiptRow], source: str, exported_at: datetime) -> str: ...
def products_json(products: Sequence[ProductRow], source: str, exported_at: datetime) -> str: ...
```

### Component 5: `apps/receipt_checker/erp/demo.py`

**Purpose**: Build the demo Records from the bundled clean samples. Pure: no file access at call time other than the sample JSON read once at import through a helper, and `now` is passed in.

```python
def demo_records(owner: str, now: datetime) -> list[Record]:
    """Deterministic. Same owner gives the same ids. Pack is DEMO_PACK."""
```

The demo set is derived from `clean_idr.json` and `clean_usd.json`: six weekly IDR receipts and four weekly USD receipts, with unit prices scaled by a fixed table of factors, line totals, subtotal, tax and total recomputed with `Decimal` and the currency minor unit, and the store name alternating between two stores. One IDR Record carries a realistic correction: its `extraction` audit entry has a misread total, followed by one `edit` entry that fixes it. All final claims pass the Receipt Checker rules with no findings.

### Component 6: `adapters/web/erp.py`

**Purpose**: HTTP layer. Parses the request, picks `(pack, owner)`, calls one `erp` function, and formats the answer.

```python
def install_erp(
    app: FastAPI,
    *,
    store: Storage,
    clock: Clock,
    visitor: Callable[[Request], str],
    assets: dict[str, Asset],
) -> None: ...

ERP_RECORD_LIMIT = 500
PRIVATE_HEADERS = {**SECURITY_HEADERS, "Cache-Control": "no-store"}
```

**Responsibilities**:
- `pack_for(source)`: `real` gives `REAL_PACK`, `demo` gives `DEMO_PACK`, anything else raises `WebError(422, "erp", "Unknown source.")`.
- Every read calls `store.list(pack, visitor(request), ERP_RECORD_LIMIT + 1)`. The owner comes only from the request's visitor id, never from a query parameter.
- The audit route calls `store.get(record_id)` and then checks `record.owner == visitor` and `record.pack == pack_for(source)`. Any mismatch gives the same `404 "Record not found."` as a missing id.
- Every API answer uses `Cache-Control: no-store` and the existing security headers.
- Only `GET` routes plus `POST /api/erp/demo`.

### Component 7: Page files `adapters/web/static/erp.html`, `erp.js`, `erp.css`

**Purpose**: Mobile-first, accessible, theme-aware read-only view.

Page structure:
- Header with title "What your system receives", an intro that says this is a read-only view of what was saved after approval and is not a real ERP, a link back to the receipt checker, and the Halloween theme button.
- Source switch: two radio buttons, "My approved receipts" and "Demo data".
- Demo banner (`role="note"`), shown only in the demo source: "Demo data. These receipts are made up from the bundled samples. They are not your records." A "Load demo data" button.
- Section "Receipts": table with caption, per-currency totals, and a "View audit" button per row.
- Section "Products": table with a "View movement" button per row.
- Section "Product movement": a heading, the SVG chart (`role="img"` with an `aria-label` that states the first and last price and the dates), and the same data as a table beneath it.
- Section "Audit": model read, edits with times, approval, findings.
- Export links: Records JSON, Records CSV, Products JSON, Products CSV. Each `href` is set by the script and includes the current `source`.

Script rules (strict CSP, `script-src 'self'`, `style-src 'self'`):
- No inline script, no inline style, no `style` attribute, no inline event handlers.
- Text from the server is set only with `textContent` or `setAttribute`. `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` and `eval` are not used.
- SVG elements are made with `createElementNS` and styled by CSS classes set with `setAttribute("class", ...)`.
- Colors come from the existing CSS variables, so the plain and Halloween themes both work.

## Data Models

### Views returned by the API

These models and the functions that build them from rows (`records_view`, `products_view`, `movement_view`) live in `apps/receipt_checker/erp/views.py`. They are pure. `records_view` sorts rows newest approval first, with the record id as the tie-breaker.

```python
class RecordsView(BaseModel):
    source: Literal["real", "demo"]
    records: list[ReceiptRowView]        # newest approval first
    totals: list[CurrencyTotal]          # one entry per currency, sorted by code
    skipped: int                         # Records whose claims could not be read
    truncated: bool                      # more than ERP_RECORD_LIMIT Records exist

class CurrencyTotal(BaseModel):
    currency: str
    total: Decimal                       # sum of totals in this currency only
    records: int

class ProductsView(BaseModel):
    source: Literal["real", "demo"]
    products: list[ProductRow]           # sorted by currency, then key
    skipped: int
    truncated: bool

class MovementView(BaseModel):
    source: Literal["real", "demo"]
    name: str
    currency: str
    points: list[MovementPoint]          # oldest first
    chart: Chart | None                  # None when there are no points
```

Money and quantities are `Decimal` in Python and are written to JSON as strings (`model_dump(mode="json")`), as the storage layer already does. No `float` appears anywhere.

### Validation rules

- `source` is one of `real`, `demo`. Anything else is a 422.
- `name` (movement) is a non-empty string of at most 200 characters. `currency` is `IDR` or `USD`. Anything else is a 422.
- `record_id` is used only as a lookup key in a parameterized query. The audit route compares the owner and pack after loading.
- `kind` is `records` or `products`, and `fmt` is `json` or `csv`. Anything else is a 404.

### Export columns

`records.csv`: `source, record_id, store, date, currency, total, item_count, audit_entries, edits, approved_at`.
`products.csv`: `source, name, currency, average_price, last_price, total_quantity, purchases, last_purchased`.

Records and products JSON hold the same fields, with `source` and `exported_at` at the top level.

## Algorithmic Pseudocode

### Normalize a product name

```python
def normalize_name(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()
```

**Preconditions:** `name` is any string.
**Postconditions:** the result has no leading or trailing whitespace and no run of two spaces; `normalize_name(normalize_name(x)) == normalize_name(x)`; names that differ only in case, outer whitespace or inner whitespace runs give the same key.

### Parse records into rows

```pascal
ALGORITHM parseRecords(records)
INPUT: records, a list of Record
OUTPUT: (rows, skipped)

BEGIN
  rows ← empty list
  skipped ← 0
  FOR each record IN records DO
    TRY claims ← ReceiptClaims.model_validate(record.claims)
    ON ValidationError DO
      skipped ← skipped + 1
      CONTINUE
    END TRY
    when ← claims.date IF claims.date IS NOT NULL ELSE record.approved_at
    lines ← for each item IN claims.items: LineRow(key = normalizeName(item.name), when, ...)
    rows.append(ReceiptRow(..., audit_entries = length(record.audit),
                           edits = count of entries with kind = "edit", lines))
  END FOR
  RETURN (rows, skipped)
END
```

**Loop invariants:** `length(rows) + skipped` equals the number of records processed so far.

### Aggregate products

```pascal
ALGORITHM productRows(rows)
INPUT: rows, a list of ReceiptRow
OUTPUT: products, a list of ProductRow

BEGIN
  groups ← map from (key, currency) to list of LineRow
  FOR each row IN rows DO
    FOR each line IN row.lines DO
      groups[(line.key, line.currency)].append(line)
    END FOR
  END FOR

  products ← empty list
  FOR each (key, currency), lines IN groups DO
    ordered ← sort lines by (when, record_id, unit_price)       // total order, input-order independent
    latest ← last element of ordered
    average ← round(sum(unit_price) / count, minor unit of currency, ROUND_HALF_UP)
    products.append(ProductRow(key, latest.name, currency, average, latest.unit_price,
                               sum(quantity), count, latest.when))
  END FOR
  RETURN sort products by (currency, key)
END
```

**Preconditions:** every `LineRow.currency` is `IDR` or `USD`.
**Postconditions:** each product has exactly one currency; the sum of `purchases` over all products equals the number of lines; `min(unit_price) <= average_price <= max(unit_price)` after rounding to the minor unit; the result is the same for any permutation of `rows`.
**Loop invariants:** after each group, `products` holds one row per processed group.

### Chart geometry

```pascal
ALGORITHM chartGeometry(points, width, height)
INPUT: points, a list of MovementPoint sorted oldest first; width, height positive integers
OUTPUT: Chart or None

BEGIN
  IF points IS EMPTY THEN RETURN None
  pad ← 24                                   // room for the dots; the page draws the labels as HTML text
  t0, t1 ← timestamp of first, last point
  p_min, p_max ← min, max of unit_price
  FOR each point IN points DO
    x ← pad + (width - 2·pad) / 2                         IF t1 = t0
        pad + round((t - t0) · (width - 2·pad) / (t1 - t0)) OTHERWISE
    y ← pad + (height - 2·pad) / 2                        IF p_max = p_min
        height - pad - round((p - p_min) · (height - 2·pad) / (p_max - p_min)) OTHERWISE
    ASSERT 0 <= x <= width AND 0 <= y <= height
  END FOR
  RETURN Chart(width, height, chartPoints, p_min, p_max, t0, t1)
END
```

**Preconditions:** `points` sorted by `when` ascending; `width > 2·pad`; `height > 2·pad`.
**Postconditions:** every coordinate is an integer inside the viewBox; `x` is non-decreasing along the list; a higher price never has a larger `y` than a lower price (SVG y grows downward); the number of chart points equals the number of input points; all arithmetic uses `Decimal`, never `float`.

### CSV cell guard

```pascal
ALGORITHM csvCell(value)
INPUT: value, a string
OUTPUT: a string that a spreadsheet will not run as a formula

BEGIN
  IF value matches the plain number pattern ^-?[0-9]+(\.[0-9]+)?$ THEN RETURN value
  IF value is not empty AND first character of value IN FORMULA_TRIGGERS THEN RETURN "'" + value
  IF value starts with spaces followed by a trigger character THEN RETURN "'" + value
  RETURN value
END
```

**Preconditions:** `value` is a string (all cells are converted with `str` first; `None` becomes the empty string).
**Postconditions:** the result never starts, after optional spaces, with `=`, `+`, `-`, `@`, tab, carriage return or line feed, unless the whole value is a plain number; removing one leading `'` from a guarded cell gives back the input; a cell that needed no guard is unchanged. The `csv` module then quotes commas, quotes and newlines (`QUOTE_MINIMAL`, `lineterminator="\r\n"`).

### Demo records

```pascal
ALGORITHM demoRecords(owner, now)
INPUT: owner, a visitor id; now, an aware datetime
OUTPUT: list of Record, all with pack = DEMO_PACK

BEGIN
  records ← empty list
  FOR each (series, index) IN DEMO_SCHEDULE DO          // fixed table: base sample, week offset, factor, store
    claims ← scaleReceipt(base[series], factor[index], store[index], date = now - offset[index])
    id ← "demo-" + first 16 hex chars of sha256(owner + ":" + series + ":" + index)
    audit ← [extraction entry with claims]
    IF (series, index) IS the correction case THEN
      audit ← [extraction entry with a misread total, edit entry fixing "total"]
    records.append(Record(id, DEMO_PACK, owner, claims, findings = [], model = "demo-data",
                          prompt_version = "demo-data", approved_at = date + 5 minutes, audit))
  END FOR
  RETURN records
END
```

**Postconditions:** same `(owner, now)` gives the same list; different owners give disjoint ids; every `claims` validates against `ReceiptClaims` and produces no findings from `RULES`; `scaleReceipt` recomputes `line_total = quantity × unit_price`, `subtotal`, `tax` (10 percent, rounded half up to the minor unit) and `total`, so the arithmetic rules hold.

## Example Usage

```python
# Read path in a route (adapters/web/erp.py)
def records_route(request: Request, source: str = "real") -> Response:
    pack = pack_for(source)
    stored = store.list(pack, visitor(request), ERP_RECORD_LIMIT + 1)
    rows, skipped = parse_records(stored[:ERP_RECORD_LIMIT])
    view = RecordsView(source=source, records=[...], totals=totals_by_currency(rows),
                       skipped=skipped, truncated=len(stored) > ERP_RECORD_LIMIT)
    return private_json(view)

# Aggregation
rows, _ = parse_records(records)
products = product_rows(rows)                       # one row per (name, currency)
points = movement(rows, normalize_name("Nasi Goreng"), "IDR")
chart = chart_geometry(points)

# Export
csv_text = products_csv(products, source="demo")
assert csv_cell("=HYPERLINK(\"http://x\")").startswith("'=")
assert csv_cell("-12500") == "-12500"               # a plain number is left alone
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Owner isolation on every route

For any set of Records belonging to several Visitors, and for any Visitor, every Dashboard_API route (records, products, movement, audit, exports) returns only data derived from that Visitor's own Records, and ignores any owner value sent in the query string or body.

**Validates: Requirements 8.1, 8.3, 8.4, 6.10**

### Property 2: Source separation

For any mix of Records of pack `receipt_checker` and pack `receipt_checker_demo` for several Visitors, a request with `source=real` returns no Demo_Record and a request with `source=demo` returns no real Record. The demo seed writes only Records of pack `receipt_checker_demo`.

**Validates: Requirements 7.8, 7.10**

### Property 3: Receipt rows are faithful and accounted for

For any list of Records, `parse_records` returns rows plus a skipped count such that `len(rows) + skipped == len(records)`. Each row's `audit_entries` equals the Record's audit length, `edits` equals the number of audit entries of kind `edit`, `item_count` equals the number of items, and the records route lists rows newest approval first.

**Validates: Requirements 2.1, 2.2, 2.3, 2.6**

### Property 4: Totals are per currency only

For any list of Receipt_Rows, `totals_by_currency` has one entry per currency present, and each entry's total and count equal an independent sum and count over only the rows of that currency.

**Validates: Requirements 2.4, 2.5, 10.3**

### Property 5: Name normalization is idempotent and variant-insensitive

For any string `s`, `normalize_name(normalize_name(s)) == normalize_name(s)`, and `normalize_name(s)` equals `normalize_name(t)` where `t` is `s` with changed letter case, added outer whitespace, or inner whitespace runs replaced by other whitespace runs.

**Validates: Requirements 3.2**

### Property 6: Product aggregation is exact and per currency

For any list of Receipt_Rows, every Product_Row has exactly one currency; the sum of `purchases` over all Product_Rows equals the total number of Lines; `total_quantity` equals the sum of the group's quantities; `last_price` equals the unit price of the group's latest Line; `average_price` equals the mean of the group's unit prices rounded half up to the currency minor unit and lies between the group's minimum and maximum unit price (after rounding); and every Money_Value is a `Decimal`.

**Validates: Requirements 3.1, 3.3, 3.4, 3.5, 3.8, 3.9, 10.1**

### Property 7: Aggregation is independent of input order

For any list of Receipt_Rows and any permutation of it, `product_rows` returns the same list of Product_Rows, and `movement` returns the same points.

**Validates: Requirements 3.7**

### Property 8: Movement is complete and ordered

For any list of Receipt_Rows, any Product_Key and any currency, `movement` returns exactly the Lines with that key and currency, sorted by date ascending, and uses the approval time (marked estimated) for Lines whose receipt has no date.

**Validates: Requirements 4.1, 3.6**

### Property 9: Chart geometry stays inside the viewBox and preserves order

For any non-empty list of Movement points sorted by date and any positive width and height larger than twice the padding, `chart_geometry` returns one integer point per input point, every `x` is in `[0, width]` and every `y` is in `[0, height]`, `x` never decreases along the list, a higher price never has a larger `y`, all-equal dates give the centre `x`, and all-equal prices give the centre `y`.

**Validates: Requirements 4.3, 4.4, 4.5**

### Property 10: Audit view mirrors the Record

For any Record, `audit_view` returns entries in the same order and number as `record.audit`, each with the same time, kind and field path; `model_read` equals the claims of the extraction entry when they parse; `final` equals the Record's claims; and the approval time, model and prompt version equal the Record's.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4**

### Property 11: Foreign and missing audit ids are indistinguishable

For any Record id that is missing, owned by another Visitor, or stored in the other Source, the audit route answers the same status and the same body.

**Validates: Requirements 5.6**

### Property 12: Value text is bounded

For any JSON value, `value_text` returns text of at most the limit plus the length of the truncation mark, and returns the full compact JSON when it is within the limit.

**Validates: Requirements 5.5**

### Property 13: CSV guard blocks formulas and keeps numbers

For any string `s`, `csv_cell(s)` does not start, after optional leading spaces, with `=`, `+`, `-`, `@`, tab, carriage return or line feed unless `s` is a plain number, in which case it is returned unchanged; and removing one leading single quote from a changed cell returns `s`.

**Validates: Requirements 6.6, 6.7**

### Property 14: CSV round trip

For any list of text cells including commas, quotes, line breaks and formula characters, writing them with the CSV exporter and reading the result with `csv.reader` gives back the same cells after the guard prefix is removed from guarded cells.

**Validates: Requirements 6.8, 6.5**

### Property 15: JSON export keeps money exact

For any list of Receipt_Rows or Product_Rows and any source, parsing the JSON export gives `source` equal to the requested source, every Money_Value as a string without exponent notation, and `Decimal(string)` equal to the original `Decimal` value.

**Validates: Requirements 6.3, 6.4, 10.2**

### Property 16: Demo records are deterministic and valid

For any owner and any aware `now`, `demo_records` returns the same list when called twice, uses only ids that depend on the owner (different owners give disjoint ids), every Record has pack `receipt_checker_demo`, every Record's claims validate against `ReceiptClaims`, and the Receipt Checker rules return no findings for them.

**Validates: Requirements 7.3, 7.5, 7.10**

### Property 17: Demo seed is idempotent

For any Visitor and any number of seed calls `n >= 1`, the store holds exactly the Demo_Records of one `demo_records` call for that Visitor, and calls after the first report zero Records added.

**Validates: Requirements 7.1, 7.4**

## Error Handling

### Unknown source, name or currency
**Condition**: `source` is not `real` or `demo`, or `currency` is not `IDR` or `USD`, or `name` is empty or longer than 200 characters.
**Response**: `422` with `{"stage": "erp", "message": "..."}` through the existing `WebError` handler.
**Recovery**: The page only sends valid values, so this appears only for hand-made requests.

### Record not found or owned by someone else
**Condition**: `record_id` does not exist, belongs to another visitor, or belongs to the other source.
**Response**: `404 {"stage": "erp", "message": "Record not found."}`, identical in all three cases.
**Recovery**: The page shows the message and keeps the lists.

### Product not found
**Condition**: no purchases match `(name, currency)` for this visitor and source.
**Response**: `404 "Product not found."`.

### Unreadable stored Record
**Condition**: a stored Record's claims no longer validate against `ReceiptClaims` (for example after a schema change).
**Response**: The Record is skipped and counted in `skipped`. The page shows "N saved records could not be read."
**Recovery**: None needed. The data is not changed.

### Too many Records
**Condition**: the visitor has more than 500 Records in the chosen source.
**Response**: The newest 500 are used and `truncated` is `true`. The page says "Showing the newest 500 receipts."

### Storage failure
**Condition**: the database raises while listing or saving the demo set.
**Response**: The existing catch-all handler answers `500` with the generic message and logs the exception. Nothing partial is claimed to be saved: each demo Record is saved in its own transaction by `Storage.save`, and the seed is idempotent, so a retry completes the set.

### Empty data
**Condition**: no Records in the chosen source.
**Response**: `200` with empty lists. The page explains the empty state. In the real source it says to approve a receipt first. In both sources it offers "Load demo data".

## Testing Strategy

### Unit testing approach

Example tests, in `apps/receipt_checker/tests/` and `adapters/web/tests/`:
- `normalize_name`: case, whitespace, full-width characters.
- `parse_records`: a valid Record, a Record with `date = null`, a Record with broken claims.
- `product_rows`: two currencies with the same product name give two rows; the average of IDR prices is rounded to 0 decimals and USD to 2.
- `chart_geometry`: empty, one point, two points with equal price, two points with equal time.
- `csv_cell`: each trigger character, a leading space, a negative number, a name with a comma, a quote and a newline.
- Routes with `TestClient` and `SqlAlchemyStore("sqlite://")`: two visitors (different client IPs) each with Records; each sees only their own, on every route including audit and export; the audit route answers 404 for another visitor's id and for a real id asked with `source=demo`.
- Routes answer security headers and `Cache-Control: no-store`.
- Only `GET` routes exist under `/api/erp` except `POST /api/erp/demo`; no `PUT`, `PATCH`, `DELETE`.
- Demo seed: first call adds the set, second call adds nothing; `source=real` stays empty after seeding; real Records are not visible in `source=demo`.
- Page tests: every element id used by `erp.js` exists in `erp.html`; no inline script, no `style` attribute, no `on*` attribute; `erp.js` has none of `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`; the HTML contains the words "What your system receives" and the "not a real ERP" note; the response of `/erp` carries the strict CSP.
- Script harness (Node, skipped when Node is missing, like the existing page tests): render a Records answer whose store name is `<img src=x onerror=alert(1)>` and check that the text appears as text and no element is created from it; render a chart and check the SVG has the expected number of circles.

### Property-based testing approach

Hypothesis, with strategies that build `Record` objects from `ReceiptClaims` (IDR and USD, random prices as `Decimal`, random names including whitespace, case variants, formula characters and HTML characters, optional date). Each property has at least 100 examples. Every pure function in `apps/receipt_checker/erp/` has an example test and a property test.

**Property Test Library**: Hypothesis.

### Integration testing approach

One end-to-end test with the real pipeline: seed a visitor with `replay_sample` and `approve` for two clean samples, then call the dashboard routes as that visitor and check the records list, products list, movement and audit view agree with the approved claims. A second visitor sees nothing.

## Performance Considerations

At most 501 Records are loaded per request, with one extra query for their audit entries (`_load` batches by `IN`). Aggregation is one pass over lines plus a sort. No caching is needed for demo scale. The export uses the same cap.

## Security Considerations

- **Per-visitor separation**: `owner` comes only from `visitor_id_from(request, trusted_proxy_header)`, as in every other route. The SQL filter in `Storage.list` enforces it. `Storage.get` has no owner filter, so the audit route checks owner and pack after the load and answers with the same 404 as a missing id.
- **Demo separation**: demo data has its own pack name that no request can set. A source switch picks exactly one pack. Exports and views carry the `source` field.
- **Read-only**: no route edits or deletes Records. The one `POST` writes only demo Records with deterministic ids, bounded to the fixed demo set.
- **Spreadsheet formula injection**: `csv_cell` guards every text cell of the CSV exports. The JSON export is data, not a spreadsheet, and is left unchanged.
- **HTML injection**: the API returns data as JSON. The page writes it only with `textContent` and `setAttribute`. Download filenames are fixed strings.
- **CSP**: the three new files follow the existing policy (`default-src 'none'`, `script-src 'self'`, `style-src 'self'`). The chart uses CSS classes, not `style` attributes.
- **Private data caching**: API answers send `Cache-Control: no-store`.
- **Money**: Decimal only. Currencies are grouped and never summed or averaged together.
- **No misleading claims**: the page title is "What your system receives" and the intro says it is a read-only view and not a real ERP. Demo data carries a banner and the `source` value `demo` in every export.

## Dependencies

No new dependencies. Uses Python standard library (`csv`, `decimal`, `unicodedata`, `hashlib`, `json`), Pydantic v2, SQLAlchemy through the existing `Storage`, FastAPI, and Hypothesis and pytest for tests. Existing modules used: `core.storage`, `core.models`, `core.clock`, `adapters.web.inputs` (`visitor_id_from`, `WebError`), `adapters.web.pages` (assets and security headers), `apps.receipt_checker.schema`, `apps.receipt_checker.rules` (minor unit table), and the bundled `clean_idr.json` and `clean_usd.json` samples.
