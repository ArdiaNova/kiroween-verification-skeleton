# Design Document: Ledger Sheet

## Overview

The Ledger Sheet puts "the database as a spreadsheet" at the bottom of the main Receipt Checker page (`/`), below the review window. Each approved receipt adds one row per item to a ledger table. The sheet grows downward (oldest receipt first, newest last). Below the table, a footer shows per-currency totals and a compact per-product summary. Everything recalculates by itself after every Approve and on page load. There is no "calculate" button.

The sheet only shows stored Records, and Records exist only after Approve, so "storage on approve only" stays intact: pending reviews never appear. The feature is read-only. It reuses the pure ERP code in `apps/receipt_checker/erp/` (rows, products, views, export) and adds one pure module (`ledger.py`), one view builder, one read-only route (`GET /api/erp/ledger`), and two static files (`ledger.js`, `ledger.css`). The existing `/erp` page and its routes stay as they are. `core/` is not touched and no dependency is added. The language is Python 3.11+ (FastAPI, Pydantic v2) and plain browser JavaScript.

The page script `app.js` is not given ledger logic. It only dispatches two DOM events, `receipt-approved` and `pack-selected`. A separate script, `ledger.js`, listens to them, fetches `/api/erp/ledger`, and draws the sheet. This keeps both scripts small and keeps the existing app.js tests nearly unchanged.

## Architecture

```mermaid
graph TD
    P[index.html] --> A[app.js: review flow]
    P --> L[ledger.js: sheet]
    A -- "receipt-approved, pack-selected events" --> L
    L -- "GET /api/erp/ledger?source=" --> R[adapters/web/erp.py: ledger_route]
    L -- "POST /api/erp/demo" --> D[demo_route existing]
    L -- "link" --> X[/api/erp/export/ledger.csv/]
    L -- "link #source=&record=" --> E[/erp page: audit view/]
    R --> LR[load_rows existing: Storage.list by pack and owner]
    LR --> RW[erp/rows.py: parse_records]
    RW --> LG[erp/ledger.py: ledger_lines, ledger_totals]
    RW --> PR[erp/products.py: product_rows]
    LG --> V[erp/views.py: ledger_view]
    PR --> V
    RW --> EX[erp/export.py: ledger_csv, ledger_json]
```

```mermaid
sequenceDiagram
    participant U as Visitor
    participant A as app.js
    participant S as Server
    participant L as ledger.js
    U->>A: press Approve
    A->>S: POST /review/{id}/approve
    S-->>A: record (record_id, claims.store)
    A->>L: event receipt-approved {recordId, pack}
    L->>S: GET /api/erp/ledger?source=real
    S-->>L: lines, totals, products
    L->>L: redraw table, footer, highlight rows of recordId
    L->>U: scroll to first new row, live message "Added 3 rows from Velmora Cafe"
```

### Layering and ownership

| Layer | File | Change |
|---|---|---|
| Pure rows | `apps/receipt_checker/erp/rows.py` | `LineRow` gains `line_total` and `position` |
| Pure sums | `apps/receipt_checker/erp/products.py` | public `exact_sum` (rename of `_sum`) |
| Pure ledger | `apps/receipt_checker/erp/ledger.py` | new: `LedgerLine`, `LedgerTotal`, `ledger_lines`, `ledger_totals` |
| Views | `apps/receipt_checker/erp/views.py` | new: `LedgerView`, `ledger_view` |
| Export | `apps/receipt_checker/erp/export.py` | new: `LEDGER_COLUMNS`, `ledger_csv`, `ledger_json` |
| Routes | `adapters/web/erp.py` | new route `ledger_route`; `export_body` accepts kind `ledger` |
| Page files | `adapters/web/pages.py`, `app.py` | `FILES` gains `/static/ledger.js` and `/static/ledger.css`; two thin page routes |
| Page | `static/index.html`, `static/ledger.js`, `static/ledger.css` | new section, new script, new style sheet |
| Page | `static/app.js` | dispatches `receipt-approved` and `pack-selected` |
| Page | `static/erp.js` | opens an audit from `#source=...&record=...` |

## Components and Interfaces

### Component 1: `erp/rows.py` (extended)

**Purpose**: Keep the line total and the printed order of each item so the ledger needs no second parse.

```python
class LineRow(BaseModel):
    # existing fields unchanged ...
    line_total: Decimal   # as printed on the receipt
    position: int         # 0-based index of the item inside its receipt
```

`_lines` fills `line_total=item.line_total` and `position=index`. `LineRow` is built only in `rows.py`, so no other code changes.

### Component 2: `erp/ledger.py` (new, pure)

**Purpose**: Flatten receipts into spreadsheet rows and compute per-currency totals. No I/O, no clock, no float.

```python
class LedgerLine(BaseModel):
    row: int                    # 1-based sheet row number
    record_id: str
    first_of_receipt: bool      # True on the first item row of each receipt
    when: datetime
    estimated_when: bool        # True when `when` is the approval time
    store: str
    name: str                   # item name as printed
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    currency: str

class LedgerTotal(BaseModel):
    currency: str
    line_total: Decimal         # exact sum of line totals in this currency only
    receipts: int               # distinct Records in this currency
    items: int                  # number of ledger lines in this currency

def ledger_lines(rows: Sequence[ReceiptRow]) -> list[LedgerLine]: ...
def ledger_totals(lines: Sequence[LedgerLine]) -> list[LedgerTotal]: ...
```

### Component 3: `erp/views.py` (extended)

```python
class LedgerLineView(BaseModel):   # Money serializes as plain decimal text
    row: int
    record_id: str
    first_of_receipt: bool
    date: datetime
    date_estimated: bool
    store: str
    name: str
    quantity: Money
    unit_price: Money
    line_total: Money
    currency: str

class LedgerTotalView(BaseModel):
    currency: str
    line_total: Money
    receipts: int
    items: int

class LedgerView(BaseModel):
    source: Source
    lines: list[LedgerLineView]        # oldest receipt first
    totals: list[LedgerTotalView]      # one per currency, sorted by code
    products: list[ProductRowView]     # same rows as /api/erp/products
    skipped: int
    truncated: bool

def ledger_view(source: Source, rows: Sequence[ReceiptRow], skipped: int = 0, truncated: bool = False) -> LedgerView: ...
```

### Component 4: `erp/export.py` (extended)

```python
LEDGER_COLUMNS = (
    "source", "row", "record_id", "date", "date_estimated", "store",
    "item", "quantity", "unit_price", "line_total", "currency",
)
def ledger_csv(lines: Sequence[LedgerLine], source: str) -> str: ...
def ledger_json(lines: Sequence[LedgerLine], source: str, exported_at: datetime) -> str: ...
```

Text cells go through the existing `csv_cell` guard.

### Component 5: `adapters/web/erp.py` (extended)

```python
@app.get("/api/erp/ledger")
def ledger_route(request: Request, source: str = "real") -> Response:
    rows, skipped, truncated = load_rows(store, source, visitor(request))
    return private_json(ledger_view(source, rows, skipped, truncated))
```

`export_body` accepts `kind == "ledger"` (`EXPORT_KINDS` gains `"ledger"`) and returns `ledger_csv(ledger_lines(rows), source)` or `ledger_json(...)`. The route is registered before the existing `/api/erp/{rest:path}` fallback, so non-GET calls still get 405.

### Component 6: Page (`index.html`, `ledger.js`, `ledger.css`)

The section sits after `#done-section`, inside `<main>`:

```html
<section id="ledger-section" aria-labelledby="ledger-heading" hidden>
  <h2 id="ledger-heading" tabindex="-1">Your ledger</h2>
  <p class="hint">Rows appear here only after you press Approve. Nothing pending is shown.</p>
  <p id="ledger-demo-banner" class="notice" hidden>Demo data. These are not your receipts.</p>
  <p id="ledger-live" class="visually-hidden" role="status" aria-live="polite"></p>
  <div class="ledger-actions">
    <button type="button" id="ledger-demo-button">Load demo data</button>
    <button type="button" id="ledger-source-button" hidden>Show my receipts</button>
    <a id="ledger-export" href="/api/erp/export/ledger.csv" download>Download CSV</a>
    <a href="/erp">See what your system receives</a>
  </div>
  <p id="ledger-empty" class="hint">No approved receipts yet.</p>
  <div id="ledger-scroll" class="ledger-scroll" tabindex="0" role="region" aria-labelledby="ledger-heading">
    <table id="ledger-table" class="ledger">
      <caption>Approved receipt items, oldest first. New rows are added at the bottom.</caption>
      <thead><tr>
        <th scope="col">#</th><th scope="col">Date</th><th scope="col">Store</th><th scope="col">Item</th>
        <th scope="col" class="num">Qty</th><th scope="col" class="num">Unit price</th>
        <th scope="col" class="num">Line total</th><th scope="col">Cur.</th><th scope="col">Receipt</th>
      </tr></thead>
      <tbody id="ledger-body"></tbody>
    </table>
  </div>
  <div id="ledger-totals"></div>    <!-- one small table per currency -->
  <div id="ledger-products"></div>  <!-- one product summary table per currency -->
</section>
```

`ledger.js` is an IIFE with `"use strict"`, builds all DOM with `createElement` and `textContent`, and exposes no globals. Main functions:

```
load(highlightRecordId?)  -> GET /api/erp/ledger?source=<state.source>, then render
render(view, highlightId) -> renderRows, renderTotals, renderProducts, setExportLink, toggle empty/demo state
addedMessage(count, store) -> "Added 3 rows from Velmora Cafe" ("Added 1 row from ...")
onApproved(event)         -> if detail.pack is receipt_checker: load(detail.recordId), then announce, scroll
onPackSelected(event)     -> hide section unless pack is receipt_checker, else show and load
loadDemo()                -> POST /api/erp/demo, state.source = "demo", load()
```

State: `{ source: "real" | "demo", pack: null, highlight: null }`. The Receipt cell of a receipt's first row holds a link `/erp#source=<source>&record=<id>` (text "Audit"). Other rows of the same receipt show "" in that cell.

Styling (`ledger.css`) uses only existing color variables. The header cells use `position: sticky; top: 0` inside `.ledger-scroll { max-height: 24rem; overflow: auto }`. Zebra rows use `tbody tr:nth-child(even)` with `var(--color-surface)` and `var(--color-on-surface)`. `.num` is `text-align: right; font-variant-numeric: tabular-nums`. Newly added rows get `.ledger-new` (a left border plus a visible "New" text badge in the `#` cell, so color is not the only cue). The Halloween theme works through the existing tokens, and `ledger.css` defines no theme variable.

### Component 7: `app.js` and `erp.js` hooks

- `app.js`, after a successful approve: `document.dispatchEvent(new CustomEvent("receipt-approved", { detail: { recordId: record.record_id, pack: record.pack, store: record.claims.store } }))`. In `loadPack`: dispatch `pack-selected` with `{ pack: name }`. Both dispatches are guarded with `typeof CustomEvent === "function"`.
- `erp.js`, on init: read `location.hash` as `source` and `record`. If `source` is `real` or `demo`, select it. If `record` is present, call `showAudit(record)` after the first load. An unknown value is ignored.

## Data Models

### Ledger row ordering and numbering

```python
def _sheet_order(row: ReceiptRow) -> tuple[datetime, str]:
    return (row.approved_at, row.record_id)   # total order, so input order never matters
```

Lines of one receipt keep `position` order. Row numbers run 1..n over the whole sheet.

### Validation rules

- `row` values are exactly `1..len(lines)` with no gap.
- Within one `record_id`, lines are contiguous and exactly one has `first_of_receipt == True`, the first.
- Money fields are `Decimal` in Python and plain decimal strings in JSON (no exponent).
- `totals[c].items == count(lines with currency c)` and `totals[c].receipts == distinct record_id count in c`.
- Currencies are never summed together.

## Algorithmic Pseudocode

### ledger_lines

```python
def ledger_lines(rows: Sequence[ReceiptRow]) -> list[LedgerLine]:
    out: list[LedgerLine] = []
    for row in sorted(rows, key=_sheet_order):
        for index, line in enumerate(sorted(row.lines, key=lambda l: l.position)):
            out.append(LedgerLine(
                row=len(out) + 1,
                record_id=row.record_id,
                first_of_receipt=(index == 0),
                when=line.when, estimated_when=line.estimated_when,
                store=line.store, name=line.name,
                quantity=line.quantity, unit_price=line.unit_price,
                line_total=line.line_total, currency=line.currency,
            ))
    return out
```

**Preconditions:** every `ReceiptRow` came from `parse_records`; `record_id` values are unique.

**Postconditions:**
- `len(result) == sum(len(r.lines) for r in rows)`.
- `[l.row for l in result] == [1, ..., len(result)]`.
- The result is the same for any permutation of `rows`.
- Receipt blocks appear in ascending `(approved_at, record_id)` order.

**Loop invariants:** after each receipt, `out` holds the complete blocks of all earlier receipts, and `out[i].row == i + 1`.

### ledger_totals

```python
def ledger_totals(lines: Sequence[LedgerLine]) -> list[LedgerTotal]:
    groups: dict[str, list[LedgerLine]] = defaultdict(list)
    for line in lines:
        groups[line.currency].append(line)
    return [
        LedgerTotal(
            currency=c,
            line_total=exact_sum([l.line_total for l in groups[c]]),
            receipts=len({l.record_id for l in groups[c]}),
            items=len(groups[c]),
        )
        for c in sorted(groups)
    ]
```

**Preconditions:** none beyond valid `LedgerLine` values.

**Postconditions:** one entry per currency present, sorted by code; each sum uses only lines of that currency and is exact (`Context(prec=60)`); an empty input gives an empty list.

**Loop invariants:** each line sits in exactly one currency group.

### Page: render and announce

```
FUNCTION onApproved(detail):
    IF detail.pack != "receipt_checker" THEN RETURN
    state.source = "real"
    view = GET /api/erp/ledger?source=real          # on failure: live message "The ledger could not be refreshed.", keep old rows
    render(view, highlight = detail.recordId)
    added = count of view.lines with record_id == detail.recordId
    live.textContent = addedMessage(added, detail.store)
    scroll first highlighted row into view (block "nearest")
```

`addedMessage(1, "Velmora Cafe")` returns `"Added 1 row from Velmora Cafe"`. For 3 rows it returns `"Added 3 rows from Velmora Cafe"`. The store name is inserted with `textContent`.

## Example Usage

```python
rows, skipped = parse_records(records)
view = ledger_view("real", rows, skipped)
view.lines[0].row            # 1
view.totals                  # [LedgerTotal(currency="IDR", ...), LedgerTotal(currency="USD", ...)]
ledger_csv(ledger_lines(rows), "real")
```

```
GET /api/erp/ledger?source=real
{"source":"real","lines":[{"row":1,"record_id":"…","first_of_receipt":true,"date":"2026-06-01T10:00:00Z",
  "date_estimated":false,"store":"Velmora Cafe","name":"Latte","quantity":"2","unit_price":"3.50",
  "line_total":"7.00","currency":"USD"}, …],
 "totals":[{"currency":"USD","line_total":"21.30","receipts":2,"items":7}],
 "products":[…],"skipped":0,"truncated":false}
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Ledger lines are complete, numbered and ordered

For any list of receipt rows, `ledger_lines` returns exactly one line per item of every receipt, numbers the lines 1..n without gaps, keeps each receipt's items together in printed order with exactly one `first_of_receipt` per receipt, and orders receipts by `(approved_at, record_id)` ascending.

**Validates: Requirements 2.2, 2.3, 2.5**

### Property 2: Ledger totals are exact and never mix currencies

For any list of receipt rows, each `LedgerTotal` equals the exact `Decimal` sum of the line totals of its own currency, its `items` equals the number of lines in that currency, its `receipts` equals the number of distinct records in that currency, and there is exactly one entry per currency, sorted by code.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4**

### Property 3: Ledger output is independent of input order

For any list of receipt rows and any permutation of it, `ledger_lines`, `ledger_totals` and `ledger_view` return equal results.

**Validates: Requirements 2.3, 3.5**

### Property 4: The product summary equals the product aggregation

For any list of receipt rows, `ledger_view(...).products` equals `products_view(...).products`.

**Validates: Requirements 4.1, 4.2, 4.3**

### Property 5: Ledger money strings are plain decimals that round-trip

For any list of receipt rows, every money string in `ledger_view(...).model_dump(mode="json")` matches `^-?[0-9]+(\.[0-9]+)?$` and `Decimal(text)` equals the original value.

**Validates: Requirements 2.9**

### Property 6: The ledger CSV round-trips and guards formulas

For any list of receipt rows, parsing `ledger_csv` gives one data row per ledger line, the header equals `LEDGER_COLUMNS`, numeric cells equal the original values, and every text cell either equals the original text or is the original text with one leading `'` when the text starts with a formula trigger.

**Validates: Requirements 7.5, 7.6**

### Property 7: The ledger route shows only the visitor's own records of the chosen source

For any set of records saved by two visitors in both sources, `GET /api/erp/ledger` returns lines whose `record_id` values are exactly the ids of the requesting visitor's records of the requested source that parse, and no id of the other visitor or the other source.

**Validates: Requirements 2.1, 8.2, 8.3**

## Error Handling

### Unknown source

**Condition**: `source` is neither `real` nor `demo`.
**Response**: 422 from `pack_for` (existing behavior, "Unknown source.").
**Recovery**: The page only sends `real` or `demo`.

### Unreadable stored claims

**Condition**: a Record's claims do not parse as `ReceiptClaims`.
**Response**: the Record is skipped and counted in `skipped`. The sheet shows a line "N records could not be read."
**Recovery**: none needed. The other rows stay correct.

### Too many records

**Condition**: more than `ERP_RECORD_LIMIT` (500) records.
**Response**: the newest 500 are used and `truncated` is true. The sheet shows "Only the newest 500 receipts are shown."

### Ledger fetch fails (network or server)

**Condition**: `fetch` rejects or answers a non-2xx status.
**Response**: the live region says "The ledger could not be refreshed." (role alert). Existing rows stay on screen.
**Recovery**: the next Approve or page load fetches again.

### Receipt checker not enabled

**Condition**: `/api/erp/ledger` answers 404 on load.
**Response**: `ledger.js` keeps `#ledger-section` hidden. No message is shown.

## Testing Strategy

### Unit testing approach

Example tests for each new function: empty input, one receipt, two receipts in two currencies, a receipt with no date (estimated flag), same approval time with different ids, names with HTML and formula characters. Route examples: records of two visitors, source separation, 422 for an unknown source, non-GET gives 405, headers (`no-store`, CSP). Static-page examples: caption, scoped headers, focusable scroll region, no inline script or style, every id used by `ledger.js` exists, every new control is wired. Node harness examples (skipped when `node` is missing): approve event triggers one fetch and renders rows, new rows are highlighted, the live message is `Added 3 rows from <store>`, the demo button posts once and switches to demo with the banner, hostile text stays text, a failed fetch keeps old rows.

### Property-based testing approach

Properties 1 to 7 run as Hypothesis tests, at least 100 examples each. Shared strategies come from `apps/receipt_checker/tests/erp_strategies.py`. Each test carries the tag `Feature: ledger-sheet, Property N: <title>`. The browser script is tested with example scenarios, not properties.

**Property Test Library**: Hypothesis

### Integration testing approach

An end-to-end test approves samples through the real pipeline routes (as `test_erp_integration.py` does), then reads `/api/erp/ledger`. It checks that a pending or rejected review adds no row, that the approved receipt appears after Approve with one row per item, that an edited total or item is reflected, that a second visitor sees nothing, and that the CSV export matches the JSON.

### Existing tests to update (only where necessary)

- `adapters/web/tests/test_erp_structure.py`: add `ledger_route` to the expected routes and `ledger_view` to `ALLOWED_CALLS`.
- `adapters/web/tests/test_page.py`: the check that every button is wired by the script must read `app.js` and `ledger.js`; the served-files list gains the two new files; the static-folder test keeps rejecting every other path.
- `adapters/web/tests/page_harness.js`: the fake document gets `dispatchEvent`, and `CustomEvent` is defined, so the dispatch in `app.js` does not fail.
- `adapters/web/tests/test_erp_page.py` and `erp_harness.js`: only if the fake `location` lacks `hash`.
- `adapters/web/pages.py` docstring and `.kiro/steering/structure.md`: update the file list.

## Performance Considerations

The route reads at most 501 records through the existing `Storage.list` and aggregates in memory, like `/api/erp/records`. A receipt with n items adds n rows, so the response is bounded by about 500 receipts. The page redraws the whole table with a `DocumentFragment`. This is fast enough for the limit. No pagination in this version.

## Security Considerations

- The owner always comes from `visitor(request)`. The query string and body never choose an owner.
- The route is `GET` only, sends `Cache-Control: no-store`, and the CSP stays `script-src 'self'; style-src 'self'`. `ledger.js` and `ledger.css` are served from the fixed table in `pages.py`, so no request becomes a file path.
- All server text (store, item name, record id) is shown with `textContent` or `setAttribute`. The audit link is built from a fixed path and `encodeURIComponent(record_id)`.
- The CSV export neutralizes formulas with `csv_cell`.
- The demo POST is the existing route and writes only demo records of the visitor.

## Dependencies

No new dependency. Python: FastAPI, Pydantic v2, Hypothesis (dev), existing `apps.receipt_checker.erp` modules and `core.storage.base.Storage` (read only). Browser: no library. Node is optional and only used by the existing page harness tests.
