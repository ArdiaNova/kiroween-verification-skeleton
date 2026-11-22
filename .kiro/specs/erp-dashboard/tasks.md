# Implementation Plan: ERP Dashboard

## Overview

Build the read-only ERP Dashboard bottom-up: pure functions in `apps/receipt_checker/erp/` first (rows, products and chart, audit, export, demo, views), then the static page files, then the HTTP routes and wiring in `adapters/web/`, then structure, route, page and end-to-end tests. `core/` is not changed and no dependency is added.

The user wants the complete module built, so every test sub-task in this plan is required and none is marked optional. Each pure function gets an example test and a Hypothesis property test, as the code-style steering file demands. Property tests run at least 100 examples and carry the tag `Feature: erp-dashboard, Property N: <title>` in a comment or docstring.

Conventions for all tasks:
- Python 3.11+, type hints on every function, Pydantic v2 models, money as `Decimal`, English text.
- Tests for `apps/receipt_checker/erp/` live in `apps/receipt_checker/tests/` (files named `test_erp_*.py`). Tests for the adapter live in `adapters/web/tests/`.
- Run tests with `.venv/bin/pytest -q` (all) or `.venv/bin/pytest apps/receipt_checker -q`.

## Tasks

- [x] 1. Rows layer: product name normalization and record parsing
  - [x] 1.1 Create the `erp` package with `rows.py`
    - Create `apps/receipt_checker/erp/__init__.py` (empty docstring) and `apps/receipt_checker/erp/rows.py`.
    - Define `REAL_PACK = "receipt_checker"`, `DEMO_PACK = "receipt_checker_demo"`, and the models `LineRow` and `ReceiptRow` as in the design.
    - Implement `normalize_name(name)` (NFKC, `split()` and join with one space, `casefold()`).
    - Implement `parse_records(records) -> (rows, skipped)`: validate `record.claims` with `ReceiptClaims`, skip and count `ValidationError`, set `when` to the receipt date or `approved_at` with `estimated_when=True`, count `audit_entries` and `edits`.
    - Keep the module free of I/O and clock calls.
    - _Requirements: 2.2, 2.3, 2.6, 3.2, 3.6, 13.1, 13.3_

  - [x] 1.2 Write tests for the rows layer and shared Hypothesis strategies
    - Create `apps/receipt_checker/tests/erp_strategies.py` with strategies for `ReceiptClaims` (IDR and USD, `Decimal` prices, names with case variants, whitespace, HTML and formula characters, optional date) and for `Record` (owner, pack, audit entries of kind `extraction` and `edit`, aware `approved_at`).
    - Create `apps/receipt_checker/tests/test_erp_rows.py` with example tests: valid Record, Record with `date=None`, Record with broken claims, full-width and mixed-case names.
    - **Property 3: Receipt rows are faithful and accounted for** (the `len(rows) + skipped` and count fields part)
    - **Property 5: Name normalization is idempotent and variant-insensitive**
    - **Validates: Requirements 2.2, 2.3, 2.6, 3.2**

- [x] 2. Products, movement, chart and views
  - [x] 2.1 Implement product aggregation in `products.py`
    - Create `apps/receipt_checker/erp/products.py` with `ProductRow`, `MovementPoint`, `product_rows`, `movement`, `totals_by_currency`.
    - Group by `(key, currency)`. Sort lines by `(when, record_id, unit_price)` so the result does not depend on input order.
    - Use `decimal.Context(prec=60, rounding=ROUND_HALF_UP)` and `MINOR_UNIT_DIGITS` from `apps.receipt_checker.rules` for the average. Never use `float`.
    - Sort products by `(currency, key)` and totals by currency code.
    - _Requirements: 2.4, 2.5, 3.1, 3.3, 3.4, 3.5, 3.7, 3.8, 3.9, 4.1, 4.2, 10.1, 10.3_

  - [x] 2.2 Write tests for product aggregation
    - Create `apps/receipt_checker/tests/test_erp_products.py`.
    - Example tests: same product name in IDR and USD gives two rows; IDR average rounds to 0 decimals and USD to 2; last price follows the latest date; a Line without receipt date uses `approved_at`; movement of an unknown key is empty.
    - **Property 4: Totals are per currency only**
    - **Property 6: Product aggregation is exact and per currency**
    - **Property 7: Aggregation is independent of input order**
    - **Property 8: Movement is complete and ordered**
    - **Validates: Requirements 2.4, 2.5, 3.1, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 4.1, 10.1, 10.3**

  - [x] 2.3 Implement `chart_geometry` in `products.py`
    - Add `ChartPoint`, `Chart` and `chart_geometry(points, width=320, height=160)` using `Decimal` arithmetic and integer results.
    - Padding 24. Equal dates give the centre `x`. Equal prices give the centre `y`. Empty input returns `None`. `y` decreases as price rises.
    - _Requirements: 4.3, 4.4, 4.5_

  - [x] 2.4 Write tests for chart geometry
    - Create `apps/receipt_checker/tests/test_erp_chart.py`.
    - Example tests: empty, one point, two points with equal price, two points with equal date, three points with rising price.
    - **Property 9: Chart geometry stays inside the viewBox and preserves order**
    - **Validates: Requirements 4.3, 4.4, 4.5**

  - [x] 2.5 Implement the view models in `views.py`
    - Create `apps/receipt_checker/erp/views.py` with `ReceiptRowView`, `CurrencyTotal`, `RecordsView`, `ProductsView`, `MovementView` and the builders `records_view`, `products_view`, `movement_view`.
    - `records_view` sorts rows by `approved_at` descending, then `record_id` descending, and fills `totals` with `totals_by_currency`.
    - `movement_view` fills `chart` with `chart_geometry` (or `None` when there are no points).
    - Money fields serialize as plain decimal strings: add one helper `decimal_text(value) -> str` using `format(value, "f")`, and use it through a Pydantic serializer so no exponent notation appears.
    - _Requirements: 2.1, 2.2, 2.4, 2.8, 3.3, 4.1, 4.2, 4.3, 10.1, 10.2_

  - [x] 2.6 Write tests for the view models
    - Create `apps/receipt_checker/tests/test_erp_views.py`.
    - Example tests: empty input gives empty lists; `truncated` and `skipped` pass through; a `Decimal("1E+3")` and a `Decimal("0.00000001")` serialize without `e` or `E`.
    - **Property 3: Receipt rows are faithful and accounted for** (the newest-approval-first ordering part)
    - Property test: for any rows, every money string in `model_dump(mode="json")` matches `^-?[0-9]+(\.[0-9]+)?$` and `Decimal(text)` equals the original value.
    - **Validates: Requirements 2.1, 2.8, 10.2**

- [x] 3. Audit view
  - [x] 3.1 Implement `audit.py`
    - Create `apps/receipt_checker/erp/audit.py` with `AuditLine`, `FindingView`, `ReceiptSummary`, `AuditView`, `audit_view(record)` and `value_text(value, limit=1000)`.
    - `value_text` returns `None` for `None`, compact JSON with `ensure_ascii=False` and sorted keys otherwise, and truncates with a marker (`"…"` plus a `truncated` flag on the line).
    - `model_read` comes from the `extraction` entry's `new` claims when they validate against `ReceiptClaims`, otherwise `None`. `final` comes from `record.claims` the same way.
    - Entries keep the stored order. The module does no I/O.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 3.2 Write tests for the audit view
    - Create `apps/receipt_checker/tests/test_erp_audit.py`.
    - Example tests: a Record with one extraction entry and two edits; a Record whose extraction claims do not parse (`model_read` is `None`); a value of 5000 characters is truncated and marked.
    - **Property 10: Audit view mirrors the Record**
    - **Property 12: Value text is bounded**
    - **Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.5**

- [x] 4. Export
  - [x] 4.1 Implement `export.py`
    - Create `apps/receipt_checker/erp/export.py` with `FORMULA_TRIGGERS`, `csv_cell`, `unguard_cell` (the inverse, used by tests and documented as such), `records_csv`, `products_csv`, `records_json`, `products_json`.
    - `csv_cell`: plain numbers (`^-?[0-9]+(\.[0-9]+)?$`) are returned unchanged. A cell whose first non-space character is a trigger gets a leading `'`.
    - CSV uses `csv.writer` with `QUOTE_MINIMAL` and `lineterminator="\r\n"`. Every text cell passes `csv_cell`. Column order is exactly the one in the design. Every row carries `source`.
    - JSON exports hold `source`, `exported_at` (argument, not read from a clock) and the same rows as the views, with money as plain strings.
    - _Requirements: 6.1, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 10.2_

  - [x] 4.2 Write tests for export
    - Create `apps/receipt_checker/tests/test_erp_export.py`.
    - Example tests: each trigger character, a leading space before `=`, `-12500` unchanged, `-abc` guarded, a store name with comma, quote and newline, header row equals the designed columns.
    - **Property 13: CSV guard blocks formulas and keeps numbers**
    - **Property 14: CSV round trip**
    - **Property 15: JSON export keeps money exact**
    - **Validates: Requirements 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 10.2**

- [x] 5. Demo data
  - [x] 5.1 Implement `demo.py`
    - Create `apps/receipt_checker/erp/demo.py` with `DEMO_SCHEDULE` (six weekly IDR entries from `clean_idr`, four weekly USD entries from `clean_usd`, a price factor and a store name for each) and `demo_records(owner, now) -> list[Record]`.
    - Read the two sample JSON files once at import with `Path(__file__)`-relative paths (`apps/receipt_checker/samples/clean_idr.json`, `clean_usd.json`). `demo_records` itself does no I/O and does not read the clock.
    - `scale_receipt` recomputes `unit_price` (rounded to the minor unit), `line_total = quantity * unit_price`, `subtotal`, `tax` (10 percent, rounded half up) and `total` with `Decimal`, so the receipt rules find no mismatch. Dates are `now` minus the weekly offset.
    - Ids are `"demo-" + sha256(f"{owner}:{series}:{index}").hexdigest()[:16]`. Pack is `DEMO_PACK`, model and prompt version are `"demo-data"`, `findings=[]`, `approved_at` is the receipt date plus five minutes.
    - One IDR entry has an `extraction` audit entry with a misread `total` and an `edit` entry for field path `total` with the old misread value and the corrected value. Other entries have only the extraction entry.
    - _Requirements: 7.1, 7.2, 7.3, 7.5, 7.6, 7.10_

  - [x] 5.2 Write tests for demo data
    - Create `apps/receipt_checker/tests/test_erp_demo.py`.
    - Example tests: ten Records; at least one Record has an `edit` audit entry whose old value differs from its new value; IDR and USD both appear; the Nasi goreng movement has six points and at least two distinct prices.
    - **Property 16: Demo records are deterministic and valid**
    - Use `RULES` from `apps.receipt_checker.rules` with a `RuleContext(now=now, history=())` to check "no findings".
    - **Validates: Requirements 7.2, 7.3, 7.5, 7.6, 7.10**

- [x] 6. Checkpoint - Pure layer complete
  - Ensure all tests pass, ask the user if questions arise.
  - Run `.venv/bin/pytest apps/receipt_checker tests -q`. `tests/test_core_generic.py` must still pass.

- [x] 7. Page files
  - [x] 7.1 Create `adapters/web/static/erp.html`
    - Same shell as `index.html`: `lang="en"`, charset, viewport meta, `<link rel="stylesheet" href="/static/style.css">` and `<link rel="stylesheet" href="/static/erp.css">`, `<script src="/static/erp.js" defer>`.
    - Header: `<h1>What your system receives</h1>`, intro stating it is a read-only view of what was saved after approval and not a real ERP, link to `/`, theme button (`id="theme-button"`, `aria-pressed`).
    - `<noscript>` notice. Live region `<div id="notice" role="status" aria-live="polite" hidden>`.
    - Source switch: a `fieldset` with legend and two radios (`name="source"`, values `real` and `demo`). Demo banner `<div id="demo-banner" role="note" hidden>` and a `Load demo data` button.
    - Sections with `aria-labelledby` and focusable headings (`tabindex="-1"`): receipts (`id="records-section"`), products, movement (hidden until chosen), audit (hidden until chosen). Empty-state container and a truncation/skipped message container.
    - Each table sits in a `<div class="table-scroll" tabindex="0" role="region" aria-label="...">` with `<caption>` and `<th scope>` cells. Tables have empty `<tbody>` elements that the script fills.
    - Export links as `<a>` elements with ids and `download` attributes (hrefs set by the script).
    - No inline script, no `style` attribute, no `on*` attribute.
    - _Requirements: 1.1, 1.2, 1.3, 5.7, 7.7, 7.9, 9.2, 11.2, 12.1, 12.2, 12.3, 12.4, 12.5, 12.7_

  - [x] 7.2 Create `adapters/web/static/erp.css`
    - Mobile-first rules using only the existing CSS variables from `style.css` (`--color-*`, `--severity-*`, `--touch-target`, `--font-body`), so plain and Halloween themes both work.
    - `.table-scroll` with `overflow-x: auto`, visible `:focus-visible` outline, cards-like spacing at 320px, controls at least `var(--touch-target)` high.
    - Chart classes: `.chart` (width 100%, height auto), `.chart-line`, `.chart-dot`, `.chart-axis`, `.chart-label` using `stroke`, `fill` and `font-size` from variables. Demo banner class with a border and a text label, not color alone.
    - No `@import`, no `url()` to other origins.
    - _Requirements: 4.8, 11.7, 12.1, 12.2, 12.4, 12.7, 12.8_

  - [x] 7.3 Create `adapters/web/static/erp.js`
    - One IIFE with `"use strict"`, following the style of `app.js`. Helpers: `el(tag, text, className)` (creates elements, sets `textContent`), `svgEl(tag, attrs)` (uses `createElementNS("http://www.w3.org/2000/svg", tag)` and `setAttribute`), `announce(message, isError)` for the live region, `getJson(url)` using `fetch` with the same-origin path.
    - Load flow: read the selected source, call `/api/erp/records` and `/api/erp/products`, render both tables, per-currency totals (one heading and one total per currency), the empty state (with a button that switches to the demo source), `skipped` and `truncated` messages, and set the four export link `href`s with `?source=`.
    - Product row button "View movement" calls `/api/erp/movement` with `encodeURIComponent` values, renders the movement table and the SVG chart (`<svg viewBox="0 0 W H" role="img" aria-label="...">` with a `<title>`, one `<polyline>`, one `<circle>` per point, min and max price labels, first and last date labels, and the currency label), then focuses the section heading.
    - Record row button "View audit" calls `/api/erp/records/{id}/audit`, renders what the model read, each audit entry (time, kind, field path, old, new), the approval line, and findings with a text severity label and symbol, then focuses the section heading.
    - "Load demo data" button posts to `/api/erp/demo`, announces the result, switches to the demo source and reloads.
    - Source radio change reloads and shows or hides the demo banner. Theme button toggles `data-theme` like `app.js`.
    - Error answers (`{stage, message}`) are announced with `textContent`. No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `style` attribute writes or `element.style` writes.
    - _Requirements: 2.1, 2.4, 3.3, 4.8, 4.9, 4.10, 4.11, 5.7, 7.7, 7.9, 10.4, 10.5, 11.1, 11.3, 11.6, 11.7, 12.5, 12.6, 12.7, 12.8_

  - [x] 7.4 Link the receipt checker page to the dashboard
    - Edit `adapters/web/static/index.html`: add a link with text "See what your system receives" and `href="/erp"` in the footer (outside the review form).
    - Run `.venv/bin/pytest adapters/web/tests/test_page.py adapters/web/tests/test_page_script.py -q` and fix any existing page test that counts links or elements, without weakening its checks.
    - _Requirements: 1.4_

- [x] 8. HTTP routes and wiring
  - [x] 8.1 Implement `adapters/web/erp.py`
    - Create `install_erp(app, *, store, clock, visitor, assets)` with the routes from the design. Define `ERP_RECORD_LIMIT = 500`, `PRIVATE_HEADERS` (existing security headers plus `Cache-Control: no-store`), `pack_for(source)` (422 `WebError` for an unknown source), and `private_json(model)`.
    - Routes: `GET /erp` and the two static files (through `page_response`), `GET /api/erp/records`, `/api/erp/products`, `/api/erp/movement`, `/api/erp/records/{record_id}/audit`, `/api/erp/export/{kind}.{fmt}`, and `POST /api/erp/demo`.
    - Each read route calls `store.list(pack_for(source), visitor(request), ERP_RECORD_LIMIT + 1)` through a small helper `load_rows(store, source, owner)` that returns `(rows, skipped, truncated)` and uses `parse_records`. Routes never accept an owner from the request.
    - The audit route uses `store.get(record_id)` inside the helper `owned_record(store, record_id, source, owner)`, which raises `WebError(404, "erp", "Record not found.")` for a missing id (catching `KeyError`), another owner, or another pack.
    - The movement route validates `currency` in `{IDR, USD}` and `name` length 1 to 200 (`WebError` 422), normalizes the name with `normalize_name`, and answers `WebError(404, "erp", "Product not found.")` when there are no points.
    - The export route returns `Response` with `text/csv; charset=utf-8` or `application/json`, `Content-Disposition: attachment; filename="erp-{kind}-{source}.{fmt}"`, and the private headers. Unknown `kind` or `fmt` gives `WebError(404, "erp", "Not Found")`.
    - The demo route calls the helper `seed_demo(store, owner, now) -> (added, total)`, which builds `demo_records(owner, now)`, skips ids that `store.get` already finds, saves the rest with `store.save`, and returns the counts. Routes call no `.save(` and no `.store` directly; the helper does.
    - Every route stays at 12 statements or fewer. All answers are JSON or downloads with the private headers.
    - _Requirements: 1.1, 2.1, 2.7, 2.8, 4.1, 4.6, 4.7, 5.1, 5.6, 6.1, 6.2, 6.9, 6.10, 7.1, 7.4, 7.8, 7.10, 7.11, 8.1, 8.2, 8.4, 8.5, 9.1, 9.3, 11.4, 13.1, 13.4, 13.6_

  - [x] 8.2 Register the page files and wire the routes into `create_app`
    - Edit `adapters/web/pages.py`: add `/erp` (`erp.html`, `text/html`), `/static/erp.js` (`text/javascript`) and `/static/erp.css` (`text/css`) to `FILES`. Update the module docstring from "six fixed files" to "nine fixed files".
    - Edit `adapters/web/app.py`: when `"receipt_checker"` is in `packs`, call `install_erp(app, store=work.store, clock=work.clock, visitor=visitor, assets=assets)`. Update the module docstring with one paragraph about the dashboard routes.
    - Update existing tests that assert the number or names of fixed files (search `adapters/web/tests` for the six-file assertions and `FILES`) so they expect nine, and keep every other check unchanged.
    - Check `GET /{pack}/samples` and `POST /{pack}/start` still work (route order must not shadow them).
    - _Requirements: 1.5, 11.4, 11.5_

  - [x] 8.3 Write route tests
    - Create `adapters/web/tests/test_erp_routes.py` using the helpers of `test_routes.py` (`make_app`, `browser`, `build_ctx`) and saving Records straight into `ctx.store` with `Record` objects from the strategies or from sample claims.
    - Example tests: empty source answers 200 with empty lists; records list fields and per-currency totals; products list; movement 404 and 422 cases; audit for own id; exports for each kind and format with the filename, content type and CSV header; `Cache-Control: no-store` and the CSP header on every API answer; PUT, PATCH and DELETE on `/api/erp/records` answer 405; the only non-GET route under `/api/erp` is `POST /api/erp/demo`; routes absent (404) when the app is built with a pack list that has no `receipt_checker` (use a minimal second pack or the `repo_necromancer` pack, as `test_multipack.py` does); `?owner=` and `?visitor=` in the query string change nothing; `truncated` is true when `ERP_RECORD_LIMIT` is patched to 2 and three Records exist.
    - Demo example tests: first seed adds ten and a second adds zero; after seeding, `source=real` is still empty; Records of `source=demo` are not visible to another visitor IP; seeding does not touch `request_log` or `reviews` row counts and the fake model client has no calls.
    - **Property 1: Owner isolation on every route** (Hypothesis over small generated Record sets for two visitors, calling every route for each visitor with a shared in-memory store; limit `max_examples` to keep the suite fast)
    - **Property 2: Source separation**
    - **Property 11: Foreign and missing audit ids are indistinguishable**
    - **Property 17: Demo seed is idempotent**
    - **Validates: Requirements 1.5, 2.1, 2.7, 2.8, 4.6, 4.7, 5.6, 6.1, 6.2, 6.9, 6.10, 7.1, 7.4, 7.8, 7.10, 7.11, 8.1, 8.3, 8.4, 8.5, 9.1, 9.3, 9.4, 11.4**

  - [x] 8.4 Write structure tests
    - Create `adapters/web/tests/test_erp_structure.py` in the style of `test_structure.py`.
    - Route functions in `adapters/web/erp.py`: each has at most 12 statements and calls only an allowlist (erp package functions, `load_rows`, `owned_record`, `seed_demo`, `pack_for`, `private_json`, `page_response`, `visitor`, `WebError`, `Response`, string and dict helpers).
    - No route body contains `.store`, `.save(`, `.delete(`, `.update(` or `model_validate`.
    - AST scan of every file in `apps/receipt_checker/erp/`: no imports of `os`, `io` open helpers, `sqlite3`, `sqlalchemy`, `requests`, `urllib`, `socket`, `time`, `core.storage`, `core.llm*`; no call to `open`, `now`, `utcnow`, `today`; no `float(` and no `float` annotation; the only `Path` use is in `demo.py` at import time.
    - `git diff --stat` is not testable here, so assert instead that `tests/test_core_generic.py` still passes (it runs in the full suite).
    - _Requirements: 3.8, 9.3, 13.1, 13.3, 13.4, 13.6_

  - [x] 8.5 Write page tests and a script harness
    - Create `adapters/web/tests/test_erp_page.py` in the style of `test_page.py`.
    - Static example tests on `erp.html`, `erp.js`, `erp.css`: heading text "What your system receives"; the "not a real ERP" note; link to `/`; viewport meta; no inline script, no `style` attribute, no `on*` attribute; every `getElementById` id used in `erp.js` exists in `erp.html`; `erp.js` contains none of `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval(`, `.style`; `erp.js` uses `createElementNS`; every `table` has a `caption` and every `th` has `scope`; every table is inside a focusable `table-scroll` container; the demo banner has `role="note"`; the live region has `aria-live`; the chart code sets `role="img"`; `erp.css` uses only `var(--...)` colors from `style.css`; there are no edit, delete, save or approve controls on the page; `index.html` links to `/erp`.
    - Response tests with `TestClient`: `/erp`, `/static/erp.js`, `/static/erp.css` answer 200 with the strict CSP and `nosniff`.
    - Create `adapters/web/tests/erp_harness.js`, a small fake-DOM runner (same approach as `page_harness.js`, skipped by the test when `node` is missing) that loads `erp.html` and `erp.js`, answers `fetch` from fixture JSON, and prints what the page rendered. Fixtures include a store name `<img src=x onerror=alert(1)>`, a product name `<script>alert(1)</script>` and a CSV-like name `=1+1`.
    - Harness assertions: the hostile strings appear as text and no element is created from them (the fake DOM throws if `innerHTML` is set); the demo banner is visible only for the demo source; the empty real source shows the explanation and the demo control; one SVG with one `circle` per movement point and one `polyline`; the SVG has `role="img"` and a label with first and last price; IDR and USD totals render as two separate currency sections; every amount cell text includes its currency code; focus moves to the movement heading and to the audit heading.
    - **Validates: Requirements 1.1, 1.2, 1.3, 1.4, 4.8, 4.9, 4.10, 4.11, 5.7, 7.7, 7.9, 9.2, 10.4, 10.5, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8**

- [x] 9. End-to-end test with the real pipeline
  - [x] 9.1 Write the integration test
    - Create `adapters/web/tests/test_erp_integration.py`.
    - With `create_app(None, ...)` (sample mode), run two clean samples for visitor Alice through `POST /receipt_checker/sample/{name}` and `POST /review/{id}/approve`, including one `POST /review/{id}/edit` before approving. Then call the dashboard routes as Alice and check: the records list matches the approved claims, the audit view shows the extraction entry and the edit with old and new values, the product list matches the approved items, and a second visitor (different IP) sees empty lists on every route and 404 on Alice's audit id.
    - Check that a pending (not yet approved) review does not appear in any dashboard route.
    - **Validates: Requirements 2.1, 2.2, 3.1, 5.1, 5.3, 8.3, 9.3**

- [x] 10. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.
  - Run `.venv/bin/pytest -q`. Confirm `git status` shows no change under `core/` and no change to `pyproject.toml`.

## Notes

- Every test sub-task is required because the user wants the complete module built. No sub-task is marked optional.
- Each task references the requirements it satisfies. Property tasks name the property in `design.md`.
- Properties 1, 2, 11 and 17 run through the HTTP routes with an in-memory SQLite store. Keep their `max_examples` modest (for example 25) so the suite stays fast, and keep the pure-function properties at 100 examples or more.
- The dashboard needs no change to `core/`. If a task seems to need one, stop and ask the user.
- Documentation files (README, tester checklist) are not part of this plan.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3", "3.1", "4.1", "5.1"] },
    { "id": 3, "tasks": ["2.4", "2.5", "3.2", "4.2", "5.2"] },
    { "id": 4, "tasks": ["2.6"] },
    { "id": 5, "tasks": ["6"] },
    { "id": 6, "tasks": ["7.1", "7.2", "8.1"] },
    { "id": 7, "tasks": ["7.3", "7.4"] },
    { "id": 8, "tasks": ["8.2"] },
    { "id": 9, "tasks": ["8.3", "8.4", "8.5"] },
    { "id": 10, "tasks": ["9.1"] },
    { "id": 11, "tasks": ["10"] }
  ]
}
```
