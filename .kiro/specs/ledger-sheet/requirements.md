# Requirements Document

## Introduction

The Ledger Sheet shows the approved receipts of a visitor as a spreadsheet at the bottom of the main Receipt Checker page. One row is shown per item. Rows appear only after the visitor presses Approve, so nothing pending is ever shown. Per-currency totals and a per-product summary sit below the table and recalculate after every Approve and on page load, with no button.

The requirements follow the technical approach in `design.md`: pure code in `apps/receipt_checker/erp/`, one new read-only route in `adapters/web/erp.py`, two new static files, two small hooks in existing scripts, and no change to `core/`. The existing `/erp` page and its routes keep working.

## Glossary

- **Ledger_Section**: The part of the main page (`index.html`) that holds the sheet, its totals, its product summary and its controls.
- **Ledger_Script**: The browser script `ledger.js`, served at `/static/ledger.js`.
- **Ledger_API**: The route `GET /api/erp/ledger`.
- **Ledger_Line**: One row of the sheet: one item of one approved receipt.
- **Ledger_Total**: The footer figures of one currency: sum of line totals, number of receipts, number of items.
- **Product_Summary**: The footer table of Product_Rows (quantity, average price, last price, purchases) of one currency.
- **Review_Page_Script**: The existing script `app.js` of the main page.
- **Visitor**: A person using the web adapter, identified by the visitor id that `visitor_id_from` returns.
- **Record**: An approved item saved by `core.pipeline.approve`.
- **Receipt_Row**: The typed view of one Record whose claims validate against `ReceiptClaims`.
- **Source**: Either `real` (Records of pack `receipt_checker`) or `demo` (Records of pack `receipt_checker_demo`).
- **Money_Value**: An amount or quantity held as `Decimal` in Python and written as a plain decimal string in JSON.
- **Ledger_Export**: The download `/api/erp/export/ledger.csv` or `/api/erp/export/ledger.json`.
- **CSV_Guard**: The rule that stops a spreadsheet from running a CSV cell as a formula (`csv_cell`).
- **Live_Region**: The element with `role="status"` and `aria-live="polite"` that announces changes to screen readers.
- **Record_Limit**: The most Records one request reads, 500.

## Requirements

### Requirement 1: Ledger section on the main page

**User Story:** As a user, I want the saved data shown as a spreadsheet below the review window, so that I can see the result of my approval on the same page.

#### Acceptance Criteria

1. THE main page SHALL contain the Ledger_Section after the review section and the done section.
2. THE Ledger_Section SHALL contain a heading, a note stating that rows appear only after Approve, and a link to `/erp`.
3. WHILE the selected pack is `receipt_checker`, THE Ledger_Script SHALL show the Ledger_Section.
4. WHILE the selected pack is not `receipt_checker`, THE Ledger_Script SHALL hide the Ledger_Section.
5. IF the Ledger_API answers 404 on page load, THEN THE Ledger_Script SHALL keep the Ledger_Section hidden.

### Requirement 2: Ledger API

**User Story:** As a user, I want one row per approved item in a stable order, so that the sheet reads like a ledger that grows downward.

#### Acceptance Criteria

1. WHEN a Visitor requests the Ledger_API for a Source, THE Ledger_API SHALL return the Ledger_Lines of that Visitor's Receipt_Rows of that Source.
2. THE Ledger_API SHALL return exactly one Ledger_Line per item of every Receipt_Row, with row number, record id, receipt date, store, item name, quantity, unit price, line total and currency.
3. THE Ledger_API SHALL order Ledger_Lines by approval time ascending, then record id ascending, keep the items of one receipt together in printed order, and number the rows from 1 without gaps.
4. THE Ledger_API SHALL read only stored Records, so a review that is pending, edited but not approved, or rejected SHALL not produce a Ledger_Line.
5. WHEN a receipt has no date, THE Ledger_API SHALL use the approval time as the date of its Ledger_Lines and SHALL mark the date as estimated.
6. IF a stored Record's claims do not validate against `ReceiptClaims`, THEN THE Ledger_API SHALL leave that Record out and SHALL report the number of omitted Records in a `skipped` field.
7. IF the Visitor has more Records in the Source than the Record_Limit, THEN THE Ledger_API SHALL use the newest Records up to the Record_Limit and SHALL set `truncated` to true.
8. WHEN the Source has no Records, THE Ledger_API SHALL return empty lists with HTTP status 200.
9. THE Ledger_API SHALL write every Money_Value as a plain decimal string without exponent notation.
10. IF the source is neither `real` nor `demo`, THEN THE Ledger_API SHALL answer 422.
11. THE Ledger_API SHALL send the headers of the other `/api/erp` routes, including `Cache-Control: no-store`, and SHALL answer 405 to any method other than GET and HEAD.

### Requirement 3: Per-currency totals

**User Story:** As a user, I want totals under the sheet that update by themselves, so that I always see the current figures without pressing a button.

#### Acceptance Criteria

1. THE Ledger_API SHALL return one Ledger_Total per currency present in the Ledger_Lines.
2. THE Ledger_API SHALL compute the line total sum, the number of receipts and the number of items of a currency from the Ledger_Lines of that currency only.
3. THE Ledger_API SHALL sort the Ledger_Totals by currency code.
4. THE Ledger_API SHALL compute every sum with `Decimal` and SHALL never use binary floating point.
5. THE Ledger_API SHALL return the same Ledger_Lines and Ledger_Totals for any order of the same Receipt_Rows.
6. THE Ledger_Section SHALL show every Ledger_Total with its currency code and SHALL never add amounts of different currencies.

### Requirement 4: Product summary

**User Story:** As a user, I want a compact per-product summary under the sheet, so that I see what I buy and what it costs without leaving the page.

#### Acceptance Criteria

1. THE Ledger_API SHALL return the Product_Rows of the Visitor's Receipt_Rows of the Source, equal to the products returned by `/api/erp/products` for the same data.
2. THE Ledger_Section SHALL show for each Product_Row the name, currency, total quantity, average unit price, last unit price and number of purchases.
3. THE Ledger_Section SHALL show one Product_Summary table per currency.

### Requirement 5: Spreadsheet appearance and accessibility

**User Story:** As a user on a phone or a keyboard, I want the sheet to look and behave like a spreadsheet and stay readable, so that I can scan many rows.

#### Acceptance Criteria

1. THE Ledger_Section SHALL show the Ledger_Lines in a table with a caption and with `scope="col"` on every column header.
2. THE Ledger_Section SHALL keep the table header visible while the table body scrolls.
3. THE Ledger_Section SHALL give alternate body rows a different background taken from the existing surface variables.
4. THE Ledger_Section SHALL right-align quantity, unit price and line total cells.
5. THE Ledger_Section SHALL place the table in a keyboard-focusable container that scrolls horizontally on narrow screens.
6. THE Ledger_Section SHALL show the row number, date, store, item, quantity, unit price, line total and currency code in separate columns.
7. WHEN a date is estimated, THE Ledger_Section SHALL mark it with the text "est." next to the date.
8. THE Ledger_Section SHALL show an "Audit" link in the first row of each receipt that opens `/erp` on that receipt's audit view.
9. THE Ledger_Section SHALL use only the existing theme variables, so that the Halloween theme applies without a new theme variable.
10. THE Ledger_Section SHALL give every button and link a touch target of at least the existing `--touch-target` size.

### Requirement 6: Automatic updates after Approve

**User Story:** As a user, I want the new rows to appear and the figures to recalculate right after I approve, so that I can see the effect without any extra step.

#### Acceptance Criteria

1. WHEN the Review_Page_Script reports a successful approval of a `receipt_checker` record, THE Ledger_Script SHALL fetch the Ledger_API and redraw the rows, the Ledger_Totals and the Product_Summary without any button press.
2. WHEN the page loads and the selected pack is `receipt_checker`, THE Ledger_Script SHALL fetch the Ledger_API and draw the sheet.
3. WHEN the redraw after an approval finishes, THE Ledger_Script SHALL highlight the Ledger_Lines of the approved record with a visible "New" text marker and a style class.
4. WHEN the redraw after an approval finishes, THE Ledger_Script SHALL scroll the first new row into view.
5. WHEN the redraw after an approval finishes, THE Ledger_Script SHALL write "Added N rows from STORE" into the Live_Region, with "row" in the singular when N is 1.
6. WHEN the next redraw happens, THE Ledger_Script SHALL remove the highlight of the previous redraw.
7. WHEN a review is edited, saved or rejected, THE Ledger_Script SHALL not fetch the Ledger_API and SHALL not change the sheet.
8. IF the Ledger_API request fails, THEN THE Ledger_Script SHALL keep the rows on screen and SHALL write "The ledger could not be refreshed." into an alert message.

### Requirement 7: Demo data and export

**User Story:** As a judge on a server without a model, I want one-click demo data and a CSV download, so that I can see a filled sheet and take the data away.

#### Acceptance Criteria

1. WHEN the Source `real` has no Ledger_Lines, THE Ledger_Section SHALL show the text "No approved receipts yet." and a "Load demo data" button.
2. WHEN the Visitor presses "Load demo data", THE Ledger_Script SHALL send one POST to `/api/erp/demo`, switch to the Source `demo` and draw the sheet.
3. WHILE the Source is `demo`, THE Ledger_Section SHALL show a banner stating that the data is demo data and not the Visitor's receipts, and a "Show my receipts" button.
4. WHEN the Visitor presses "Show my receipts", THE Ledger_Script SHALL switch to the Source `real` and draw the sheet.
5. THE Ledger_Export SHALL return the Ledger_Lines of the Visitor and the chosen Source as CSV or JSON, with the columns `source`, `row`, `record_id`, `date`, `date_estimated`, `store`, `item`, `quantity`, `unit_price`, `line_total`, `currency` and a fixed download filename.
6. THE Ledger_Export SHALL apply the CSV_Guard to every text cell of the CSV and SHALL write every Money_Value as plain decimal text.
7. THE Ledger_Section SHALL provide a download link to the Ledger_Export of the current Source.

### Requirement 8: Privacy and safe rendering

**User Story:** As a user, I want my ledger to stay private and safe to display, so that other visitors and hostile receipt text cannot affect me.

#### Acceptance Criteria

1. THE Ledger_Script SHALL show every text from the server with `textContent` or `setAttribute` and SHALL never build markup from it.
2. THE Ledger_API SHALL take the owner only from the visitor id of the request, never from the query string or body.
3. THE Ledger_API SHALL return no Record of another Visitor and no Record of the other Source.
4. THE main page, the Ledger_Script and the Ledger_Section SHALL use no inline script, no inline style, no event-handler attribute and no address outside this server, so that the content security policy blocks nothing the page needs.

### Requirement 9: Structure and reuse

**User Story:** As a maintainer, I want the feature to reuse the existing code and keep the layers apart, so that the core stays generic and the code stays easy to read.

#### Acceptance Criteria

1. THE Ledger_Sheet SHALL leave every file under `core/` unchanged and SHALL add no dependency.
2. THE ledger logic in `apps/receipt_checker/erp/` SHALL do no I/O, SHALL not read the clock and SHALL not use `float`.
3. THE Ledger_API route SHALL call only the `erp` package functions and adapter helpers that the structure test allows, and SHALL contain no logic of its own.
4. THE web adapter SHALL serve `/static/ledger.js` and `/static/ledger.css` from the fixed file table, and SHALL answer 404 for every other path under `/static/`.
5. THE Review_Page_Script SHALL tell the Ledger_Script about approvals and pack changes only through the DOM events `receipt-approved` and `pack-selected`.
6. WHEN the `/erp` page is opened with a hash of the form `#source=<real|demo>&record=<id>`, THE Dashboard_Page SHALL select that Source and open the audit view of that record.

### Requirement 10: Existing behavior stays

**User Story:** As a maintainer, I want the review flow and the dashboard to behave as before, so that the new sheet adds nothing risky.

#### Acceptance Criteria

1. THE web adapter SHALL keep serving `/erp` and every existing `/api/erp` route with unchanged answers.
2. THE web adapter SHALL keep saving a Record only after Approve.
3. WHERE `receipt_checker` is not in the enabled packs, THE web adapter SHALL not serve the Ledger_API and SHALL answer 404 for it.
