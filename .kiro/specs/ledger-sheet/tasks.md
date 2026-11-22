# Implementation Plan: Ledger Sheet

## Overview

Build the ledger bottom-up: pure code in `apps/receipt_checker/erp/` first (rows, ledger, views, export), then the read-only route, then the page files and their small hooks in `app.js` and `erp.js`, then the serving table, then page and browser-script tests, then docs. `core/` is not changed and no dependency is added.

The user wants the complete feature built, so every test sub-task is required and none is marked optional. Each pure function gets an example test and a Hypothesis property test, as the code-style steering file demands. Property tests run at least 100 examples and carry the tag `Feature: ledger-sheet, Property N: <title>` in a comment or docstring.

Conventions for all tasks:
- Python 3.11+, type hints on every function, Pydantic v2 models, money as `Decimal`, English text, no `float`, no I/O or clock in `apps/receipt_checker/erp/`.
- Browser code builds DOM with `createElement` and `textContent` only. No inline script or style, no `innerHTML`.
- Tests for `apps/receipt_checker/erp/` live in `apps/receipt_checker/tests/` (files named `test_erp_*.py`) and reuse `erp_strategies.py`. Tests for the adapter live in `adapters/web/tests/`.
- Run tests with `.venv/bin/pytest -q` (all) or `.venv/bin/pytest apps/receipt_checker -q`. The Node-based page tests are skipped when `node` is missing.
- Update an existing test only where this feature makes it necessary.

## Tasks

- [x] 1. Pure ledger layer
  - [x] 1.1 Extend `rows.py` and expose `exact_sum`
    - In `apps/receipt_checker/erp/rows.py` add `line_total: Decimal` and `position: int` to `LineRow`. Fill them in `_lines` from `item.line_total` and the item index.
    - In `apps/receipt_checker/erp/products.py` rename `_sum` to the public `exact_sum` and update its callers in that file. Keep the behavior identical.
    - Add an example assertion to `apps/receipt_checker/tests/test_erp_rows.py` that `line_total` and `position` are filled from the claims. Existing tests must still pass.
    - _Requirements: 2.2, 2.3, 3.4_
  - [x] 1.2 Implement `ledger.py`
    - Create `apps/receipt_checker/erp/ledger.py` with `LedgerLine`, `LedgerTotal`, `ledger_lines(rows)` and `ledger_totals(lines)` exactly as in the design.
    - Sort receipts by `(approved_at, record_id)`, keep each receipt's lines in `position` order, number rows from 1, set `first_of_receipt` on the first line of each receipt.
    - Group totals by currency, sum with `exact_sum`, count distinct record ids and lines, sort by currency code.
    - Keep the module free of I/O, clock calls and `float`.
    - _Requirements: 2.2, 2.3, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5, 9.2_
  - [x] 1.3 Write tests for the ledger layer
    - Create `apps/receipt_checker/tests/test_erp_ledger.py`.
    - Example tests: empty input; one receipt with three items (rows 1 to 3, one `first_of_receipt`); two receipts where the newer approval comes first in the input; same approval time ordered by record id; a receipt without a date (estimated flag, date equals approval time); IDR and USD totals kept apart; names with HTML and formula characters pass through unchanged.
    - **Property 1: Ledger lines are complete, numbered and ordered**
    - **Property 2: Ledger totals are exact and never mix currencies** (compare with an independent `Decimal` sum)
    - **Property 3: Ledger output is independent of input order** (lines and totals; the view part is added in task 2.2)
    - **Validates: Requirements 2.2, 2.3, 2.5, 3.1, 3.2, 3.3, 3.4, 3.5**

- [x] 2. Views and export
  - [x] 2.1 Add the ledger view models to `views.py`
    - In `apps/receipt_checker/erp/views.py` add `LedgerLineView`, `LedgerTotalView`, `LedgerView` and `ledger_view(source, rows, skipped=0, truncated=False)`.
    - Use the existing `Money` type so money serializes as plain decimal text. Map `when` to `date` and `estimated_when` to `date_estimated`.
    - Fill `products` with the existing `products_view(...).products`, so it equals `/api/erp/products`.
    - _Requirements: 2.2, 2.9, 3.1, 4.1_
  - [x] 2.2 Write tests for the ledger view
    - Create `apps/receipt_checker/tests/test_erp_ledger_views.py`.
    - Example tests: empty rows give empty lists; `skipped` and `truncated` pass through; `Decimal("1E+3")` and `Decimal("0.00000001")` serialize without `e` or `E`; totals list both currencies in code order.
    - **Property 3: Ledger output is independent of input order** (the `ledger_view` equality part)
    - **Property 4: The product summary equals the product aggregation**
    - **Property 5: Ledger money strings are plain decimals that round-trip**
    - **Validates: Requirements 2.9, 3.5, 4.1, 4.2, 4.3**
  - [x] 2.3 Add the ledger export to `export.py`
    - In `apps/receipt_checker/erp/export.py` add `LEDGER_COLUMNS`, `ledger_csv(lines, source)` and `ledger_json(lines, source, exported_at)`.
    - Columns: `source, row, record_id, date, date_estimated, store, item, quantity, unit_price, line_total, currency`. `date_estimated` is written as `true` or `false`. Reuse `_csv`, `_json`, `_money`, `_when` and the `csv_cell` guard.
    - _Requirements: 7.5, 7.6_
  - [x] 2.4 Write tests for the ledger export
    - Create `apps/receipt_checker/tests/test_erp_ledger_export.py`.
    - Example tests: header equals `LEDGER_COLUMNS`; a store named `=1+1` is written as `'=1+1`; a name with a comma and a quote is quoted correctly; JSON money values are strings; every row carries the `source`.
    - **Property 6: The ledger CSV round-trips and guards formulas** (parse with `csv.reader`, compare numbers exactly, undo the guard with `unguard_cell`)
    - **Validates: Requirements 7.5, 7.6**

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Ledger route
  - [x] 4.1 Add `ledger_route` and the ledger export kind
    - In `adapters/web/erp.py` add `GET /api/erp/ledger` (`ledger_route`) before the `/api/erp/{rest:path}` fallback. It calls `load_rows` with the owner from `visitor(request)` and returns `private_json(ledger_view(...))`.
    - Add `"ledger"` to `EXPORT_KINDS` and a branch in `export_body` that returns `ledger_csv(ledger_lines(rows), source)` or `ledger_json(...)`. Keep every route under 12 statements.
    - Update the module docstring to mention the ledger route.
    - _Requirements: 2.1, 2.6, 2.7, 2.8, 2.10, 2.11, 7.5, 8.2, 9.3, 10.1, 10.3_
  - [x] 4.2 Write route and structure tests
    - Create `adapters/web/tests/test_erp_ledger_routes.py`, modelled on `test_erp_routes.py`.
    - Example tests: empty source gives 200 with empty lists; unknown source gives 422; `no-store` and CSP headers; POST, PUT and DELETE give 405; the ledger export gives the fixed filename `erp-ledger-real.csv`; an unknown export kind still gives 404; ledger is 404 when `receipt_checker` is not enabled; a stored Record with broken claims is counted in `skipped`; more than 500 Records sets `truncated`.
    - **Property 7: The ledger route shows only the visitor's own records of the chosen source**
    - Update `adapters/web/tests/test_erp_structure.py`: add `ledger_route` to the expected routes and `ledger_view`, `ledger_lines` to `ALLOWED_CALLS`.
    - **Validates: Requirements 2.1, 2.6, 2.7, 2.8, 2.10, 2.11, 8.2, 8.3, 9.3, 10.3**
  - [x] 4.3 Write the end-to-end ledger test
    - Create `adapters/web/tests/test_ledger_integration.py`, modelled on `test_erp_integration.py` (`make_app(None)`, sample mode, `approve_sample`).
    - Check: a pending review adds no row; a rejected review adds no row; after Approve the ledger has one row per item with the right store, currency and totals; an edited total or item name is reflected after approval; a second visitor sees an empty ledger; the CSV export matches the JSON; `/api/erp/records` and `/api/erp/products` answers are unchanged for the same data.
    - _Requirements: 2.4, 8.3, 10.1, 10.2_

- [x] 5. Page files and hooks
  - [x] 5.1 Add the ledger section and style sheet
    - In `adapters/web/static/index.html` add `<link rel="stylesheet" href="/static/ledger.css">`, `<script src="/static/ledger.js" defer></script>` and the `#ledger-section` markup from the design after `#done-section`. The section starts with `hidden`.
    - Create `adapters/web/static/ledger.css`: `.ledger-scroll` (max height, `overflow: auto`, visible focus outline), sticky `thead th`, zebra rows with `--color-surface` and `--color-on-surface`, right-aligned `.num` with tabular figures, `.ledger-new` row style (border), `.visually-hidden` for the live region, touch-target sizes with `--touch-target`.
    - Define no theme variable and no color literal for severity. Load nothing from outside.
    - _Requirements: 1.1, 1.2, 5.1, 5.2, 5.3, 5.4, 5.5, 5.9, 5.10, 8.4_
  - [x] 5.2 Implement `ledger.js`
    - Create `adapters/web/static/ledger.js` with the functions in the design: `load`, `render` (rows, totals, products, export link, empty state, demo banner), `addedMessage`, `onApproved`, `onPackSelected`, `loadDemo`, source switching and error handling.
    - Show the date as `YYYY-MM-DD` with " est." when estimated, the "Audit" link only on `first_of_receipt` rows with `href` `/erp#source=<source>&record=<encodeURIComponent(id)>`, and a "New" text marker in the `#` cell of highlighted rows.
    - Fetch on load only when the pack is unknown or `receipt_checker`. Hide the section on a 404 answer and when `pack-selected` names another pack. After an approval, scroll the first new row into view and write the message into `#ledger-live`. On a failed fetch keep the rows and show "The ledger could not be refreshed." with `role="alert"`.
    - Show `skipped` and `truncated` in words. Never use `innerHTML`, `eval` or inline handlers. Every server text goes through `textContent` or `setAttribute`.
    - _Requirements: 1.3, 1.4, 1.5, 3.6, 4.2, 4.3, 5.6, 5.7, 5.8, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 7.1, 7.2, 7.3, 7.4, 7.7, 8.1, 9.5_
  - [x] 5.3 Add the event hooks to `app.js` and the hash handling to `erp.js`
    - In `adapters/web/static/app.js` dispatch `receipt-approved` after a successful approve with `{ recordId, pack, store }` (store from `record.claims.store`, pack from `record.pack`), and `pack-selected` with `{ pack }` in `loadPack`. Guard both with `typeof CustomEvent === "function"`. Add no other ledger code.
    - In `adapters/web/static/erp.js` read `location.hash` at start (`#source=real|demo&record=<id>`), select that source, and call `showAudit(record)` after the first load. Ignore unknown values. Guard for a missing `location`.
    - _Requirements: 6.1, 6.7, 9.5, 9.6_

- [x] 6. Serving and page tests
  - [x] 6.1 Serve the new files
    - In `adapters/web/pages.py` add `/static/ledger.js` (`text/javascript`) and `/static/ledger.css` (`text/css`) to `FILES`, and update the module docstring (eleven fixed files).
    - In `adapters/web/app.py` add the two thin routes `ledger_script` and `ledger_style` that call `page_response`, next to `page_script` and `page_style`. They are served for every pack list, like `app.js`.
    - Update `.kiro/steering/structure.md` (static file list) and the `adapters/web/` line in the same file.
    - _Requirements: 9.4_
  - [x] 6.2 Write static page tests and update existing page tests
    - Create `adapters/web/tests/test_ledger_page.py`, modelled on `test_erp_page.py`.
    - Check: the section sits after `#done-section` and starts hidden; the table has a caption, `scope="col"` on every header and sits in a focusable scroll container; the Live_Region has `role="status"` and `aria-live="polite"`; the export link points to `/api/erp/export/ledger.csv`; the page and `ledger.js` have no inline script or style, no event attribute, no external address, no `innerHTML`; every id that `ledger.js` looks up exists and every id is unique; every new button is wired by `ledger.js`; `ledger.css` defines no theme variable, uses sticky headers, zebra rows, right-aligned numbers, and loads nothing from outside; both new files are served with the strict headers and `node --check` accepts `ledger.js`.
    - Update `adapters/web/tests/test_page.py`: the "every button and form is wired by the script" test reads `app.js` and `ledger.js`; the served-file parameter lists include the two new files; other `/static/` paths still give 404.
    - _Requirements: 1.1, 1.2, 5.1, 5.2, 5.3, 5.4, 5.5, 5.9, 5.10, 7.7, 8.1, 8.4, 9.4_
  - [x] 6.3 Write the browser-script tests for `ledger.js`
    - Create `adapters/web/tests/ledger_harness.js` (fake DOM and fake fetch, modelled on `erp_harness.js`) and `adapters/web/tests/test_ledger_script.py` (captures real `/api/erp/ledger` answers, skipped without `node`).
    - Scenarios: first load draws rows, per-currency totals and product tables; empty real source shows "No approved receipts yet." and the demo button; "Load demo data" posts once, switches to demo, shows the banner; "Show my receipts" switches back; a `receipt-approved` event causes one fetch, highlights only the new record's rows with the "New" marker, scrolls and writes `Added 3 rows from Velmora Cafe` (and `Added 1 row from ...` for one row); the next redraw clears the old highlight; `receipt-approved` for another pack and review edit, save or reject cause no ledger request; `pack-selected` with another pack hides the section; a 404 on load keeps it hidden; a failed fetch keeps old rows and shows the alert; hostile store and item text (`<img onerror=...>`) stays text and creates no `img` element; the Audit link appears only on first rows with an encoded id.
    - _Requirements: 1.3, 1.4, 1.5, 3.6, 4.2, 4.3, 5.7, 5.8, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 7.1, 7.2, 7.3, 7.4, 8.1_
  - [x] 6.4 Update the existing harnesses and test the hooks
    - In `adapters/web/tests/page_harness.js` give the fake document `dispatchEvent` and define a minimal `CustomEvent`, and record dispatched events in the report.
    - In `adapters/web/tests/test_page_script.py` add example checks: a successful approve dispatches one `receipt-approved` event with the record id, pack and store; `loadPack` dispatches `pack-selected`; edit, save and reject dispatch nothing; the existing request lists (for example `HEALTH_GETS`) are unchanged because `app.js` makes no ledger request.
    - In `adapters/web/tests/erp_harness.js` and `adapters/web/tests/test_erp_page.py` add a fake `location.hash` and examples: `#source=demo&record=<id>` selects demo and opens that audit; an unknown source or an empty hash is ignored.
    - _Requirements: 6.1, 6.7, 9.5, 9.6_

- [x] 7. Documentation
  - [x] 7.1 Update the README and the tester checklist
    - In `README.md` describe the ledger sheet under the web adapter: where it is, that rows appear only after Approve, the demo button, the CSV export, and `GET /api/erp/ledger`.
    - In `docs/tester-checklist.md` add manual steps: approve a sample receipt and see the new rows highlighted and announced, approve a second receipt in the other currency and check that totals stay separate, load demo data in samples-only mode, download the CSV, open an Audit link, check keyboard and mobile scrolling, and check the Halloween theme.
    - _Requirements: 1.2, 6.1, 7.1, 7.7_

- [x] 8. Final checkpoint - Ensure all tests pass
  - Run `.venv/bin/pytest -q`. Ensure all tests pass, ask the user if questions arise.

## Notes

- All test sub-tasks are required. The user asked for full implementation including tests.
- Each task references specific requirements for traceability.
- Checkpoints ensure incremental validation.
- Property tests validate the universal properties of the design (Properties 1 to 7). Example tests and the Node harness cover the page behavior, which is not suited to property testing.
- `ledger.js` and `ledger.css` must exist before task 6.1, because `load_assets` reads every file in `FILES` at startup.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3", "2.1", "2.3"] },
    { "id": 3, "tasks": ["2.2", "2.4"] },
    { "id": 4, "tasks": ["3"] },
    { "id": 5, "tasks": ["4.1", "5.1"] },
    { "id": 6, "tasks": ["4.2", "4.3", "5.2", "5.3"] },
    { "id": 7, "tasks": ["6.1"] },
    { "id": 8, "tasks": ["6.2", "6.3", "6.4"] },
    { "id": 9, "tasks": ["7.1"] },
    { "id": 10, "tasks": ["8"] }
  ]
}
```
