# Requirements Document

## Introduction

The ERP Dashboard is a read-only page and JSON API in the existing web adapter. It shows what the system receives after a human approves a receipt: approved receipts, products with price statistics, price movement over time, the audit trail of each receipt, and downloadable exports. It also offers clearly labeled demo data so the dashboard is not empty. It is titled "What your system receives" and does not present itself as a real ERP.

The requirements follow the technical approach in `design.md`: pure aggregation in `apps/receipt_checker/erp/`, HTTP routes in `adapters/web/erp.py`, three new page files, reuse of `Storage.list` and `Storage.get`, and no change to `core/`.

## Glossary

- **Dashboard_Page**: The HTML page served at `/erp`, with its script `erp.js` and style sheet `erp.css`.
- **Dashboard_API**: The JSON and download routes under `/api/erp`.
- **Dashboard**: The Dashboard_Page and the Dashboard_API together.
- **Visitor**: A person using the web adapter, identified by the visitor id that `visitor_id_from` returns.
- **Record**: An approved item saved by `core.pipeline.approve`, with its claims, findings and audit entries.
- **Receipt_Row**: The Dashboard's typed view of one Record whose claims validate against `ReceiptClaims`.
- **Source**: Either `real` (Records of pack `receipt_checker`) or `demo` (Records of pack `receipt_checker_demo`).
- **Demo_Record**: A Record of pack `receipt_checker_demo`, created by the Demo_Seeder.
- **Demo_Seeder**: The part of the Dashboard that builds and saves Demo_Records for the current Visitor.
- **Line**: One purchased item line of a Receipt_Row.
- **Product_Key**: The normalized item name: Unicode NFKC, outer whitespace removed, inner whitespace runs collapsed to one space, case folded.
- **Product_Row**: The aggregate of all Lines with the same Product_Key and the same currency.
- **Movement**: The list of Lines of one Product_Row, oldest first, each with date, quantity, unit price, store.
- **Chart**: The price-over-time line chart of one Movement, drawn as inline SVG.
- **Chart_Geometry**: The integer coordinates of the Chart points inside the SVG viewBox, computed by the server.
- **Audit_View**: The view of one Record's extraction entry, edit entries, approval time and findings.
- **Export_Service**: The part of the Dashboard that builds JSON and CSV downloads.
- **CSV_Guard**: The rule that stops a spreadsheet from running a CSV cell as a formula.
- **Money_Value**: An amount or quantity held as `Decimal` in Python and written as a string in JSON.
- **Record_Limit**: The most Records one request reads, 500.

## Requirements

### Requirement 1: Read-only dashboard page and honest labeling

**User Story:** As a hackathon judge, I want a page that shows what the system receives after approval, so that I can see the real-life value of the human-approval flow without being misled about what it is.

#### Acceptance Criteria

1. WHEN a Visitor requests `/erp`, THE Dashboard_Page SHALL respond with an HTML page whose main heading is "What your system receives".
2. THE Dashboard_Page SHALL show a note stating that the page is a read-only view of approved records and is not a real ERP.
3. THE Dashboard_Page SHALL provide a link to the receipt checker page at `/`.
4. THE receipt checker page SHALL provide a link to `/erp`.
5. WHERE `receipt_checker` is not in the enabled packs, THE web adapter SHALL not serve the Dashboard routes and SHALL answer 404 for them.

### Requirement 2: Approved records list

**User Story:** As a user, I want to see my approved receipts, so that I know what was saved.

#### Acceptance Criteria

1. WHEN a Visitor requests the records list for a Source, THE Dashboard_API SHALL return that Visitor's Receipt_Rows of that Source, newest approval first.
2. THE Dashboard_API SHALL include in each Receipt_Row the record id, store, receipt date, total, currency, approval time, item count, the number of audit entries, and the number of edit entries.
3. WHEN a Record has no receipt date, THE Dashboard_API SHALL return a null date for that Receipt_Row.
4. THE Dashboard_API SHALL return the sum of totals once per currency, together with the number of Records in that currency.
5. THE Dashboard_API SHALL never add or compare totals of different currencies.
6. IF a stored Record's claims do not validate against `ReceiptClaims`, THEN THE Dashboard_API SHALL leave that Record out of the list and SHALL report the number of omitted Records in a `skipped` field.
7. IF the Visitor has more Records in the Source than the Record_Limit, THEN THE Dashboard_API SHALL use the newest Records up to the Record_Limit and SHALL set `truncated` to true.
8. WHEN the Source has no Records, THE Dashboard_API SHALL return an empty list with HTTP status 200.

### Requirement 3: Product list

**User Story:** As a user, I want items grouped by product with price statistics, so that I can see what I buy and what it costs.

#### Acceptance Criteria

1. THE Dashboard_API SHALL group Lines by Product_Key and currency into Product_Rows.
2. THE Dashboard_API SHALL compute the Product_Key by Unicode NFKC normalization, removing outer whitespace, collapsing inner whitespace runs to one space, and case folding.
3. THE Dashboard_API SHALL include in each Product_Row the display name of the latest purchase, the currency, the average unit price, the last unit price, the total quantity, the number of purchases, and the date of the last purchase.
4. THE Dashboard_API SHALL compute the average unit price as the mean of the unit prices of all Lines in the Product_Row, rounded half up to the minor unit of the currency (IDR 0 decimals, USD 2 decimals).
5. THE Dashboard_API SHALL set the last unit price to the unit price of the Line with the latest date in the Product_Row.
6. WHEN a Line's receipt has no date, THE Dashboard_API SHALL use the approval time of its Record as the date of that Line and SHALL mark the Line's date as estimated.
7. THE Dashboard_API SHALL return the same Product_Rows for any order of the same Records.
8. THE Dashboard_API SHALL compute every Money_Value with `Decimal` and SHALL never use binary floating point.
9. THE Dashboard_API SHALL keep Product_Rows of different currencies separate, even when their Product_Keys are equal.

### Requirement 4: Product movement and price chart

**User Story:** As a user, I want a timeline and a price chart for one product, so that I can see how its price changed.

#### Acceptance Criteria

1. WHEN a Visitor requests the movement of a Product_Key and a currency, THE Dashboard_API SHALL return every Line of that Product_Key and currency for that Visitor and Source, oldest first.
2. THE Dashboard_API SHALL include in each movement entry the date, quantity, unit price, store, and record id.
3. THE Dashboard_API SHALL return Chart_Geometry as integer coordinates inside the viewBox, with x increasing with time and y decreasing with price.
4. WHEN all points of a Movement have the same date, THE Dashboard_API SHALL place the points at the horizontal centre of the viewBox.
5. WHEN all points of a Movement have the same price, THE Dashboard_API SHALL place the points at the vertical centre of the viewBox.
6. IF no Line matches the requested Product_Key and currency, THEN THE Dashboard_API SHALL answer 404 with the message "Product not found."
7. IF the requested currency is not IDR or USD, or the requested name is empty or longer than 200 characters, THEN THE Dashboard_API SHALL answer 422.
8. THE Dashboard_Page SHALL draw the Chart as inline SVG made with `createElementNS`, with no chart library and no image file.
9. THE Dashboard_Page SHALL give the Chart `role="img"` and an accessible label that states the first and last price and their dates.
10. THE Dashboard_Page SHALL show the Movement entries as a table next to the Chart, so that the data does not depend on the drawing.
11. THE Dashboard_Page SHALL draw one Chart per currency and SHALL label the currency on the Chart.

### Requirement 5: Audit view

**User Story:** As an auditor, I want to see what the model read, what the human changed and when, and the approval, so that I can trust the saved record.

#### Acceptance Criteria

1. WHEN a Visitor requests the audit of a Record id they own, THE Dashboard_API SHALL return the extraction entry and all edit entries in stored order.
2. THE Dashboard_API SHALL include in each audit entry the time, the kind, the field path, and the old and new values as text.
3. THE Dashboard_API SHALL return what the model read, taken from the extraction entry, and what was approved, taken from the Record's claims.
4. THE Dashboard_API SHALL return the approval time, the model name, the prompt version, and the findings stored with the Record.
5. WHEN a value text is longer than 1000 characters, THE Dashboard_API SHALL truncate it and mark the truncation.
6. IF the record id does not exist, belongs to another Visitor, or belongs to the other Source, THEN THE Dashboard_API SHALL answer 404 with the message "Record not found." in all three cases.
7. THE Dashboard_Page SHALL show the Audit_View without any control to change or delete a Record.

### Requirement 6: Exports

**User Story:** As a user, I want to download records and products as JSON and CSV, so that I can use the data in other tools.

#### Acceptance Criteria

1. WHEN a Visitor requests an export of `records` or `products` in `json` or `csv`, THE Export_Service SHALL return a download of that Visitor's data for the chosen Source.
2. THE Export_Service SHALL set a fixed download filename that contains the kind, the Source, and the format.
3. THE Export_Service SHALL include a `source` value in every JSON export and in every CSV row.
4. THE Export_Service SHALL write every Money_Value in JSON as a string.
5. THE Export_Service SHALL use the columns listed in the design for `records.csv` and `products.csv`.
6. THE Export_Service SHALL apply the CSV_Guard to every text cell of the CSV exports.
7. THE CSV_Guard SHALL prefix a cell with a single quote when the cell, after optional leading spaces, starts with `=`, `+`, `-`, `@`, a tab, a carriage return, or a line feed, unless the whole cell is a plain number.
8. THE Export_Service SHALL quote CSV cells that contain a comma, a double quote, or a line break, so that a CSV reader returns the original cell text.
9. IF the export kind or format is not one of the listed values, THEN THE Dashboard_API SHALL answer 404.
10. THE Dashboard_API SHALL send exports through the same Record_Limit and the same owner filter as the lists.

### Requirement 7: Demo data

**User Story:** As a hackathon judge, I want demo data I can load with one click, so that the dashboard shows something meaningful without my own receipts.

#### Acceptance Criteria

1. WHEN a Visitor starts the demo seed, THE Demo_Seeder SHALL save Demo_Records for that Visitor with the pack name `receipt_checker_demo`.
2. THE Demo_Seeder SHALL build the Demo_Records from the bundled `clean_idr` and `clean_usd` samples, with prices changing over several weeks so that the Movement and the Chart show a trend.
3. THE Demo_Seeder SHALL derive each Demo_Record's id from the Visitor id and a fixed series position, so that the same Visitor always gets the same ids.
4. WHEN the demo seed runs again for the same Visitor, THE Demo_Seeder SHALL save no Record that already exists and SHALL return the number of Records added as zero.
5. THE Demo_Seeder SHALL produce Demo_Records whose claims validate against `ReceiptClaims` and produce no findings from the Receipt Checker rules.
6. THE Demo_Seeder SHALL include at least one Demo_Record that has an extraction entry with a misread value and an edit entry that corrects it.
7. WHILE the Source is `demo`, THE Dashboard_Page SHALL show a banner stating that the data is demo data and not the Visitor's records.
8. WHILE the Source is `real`, THE Dashboard_API SHALL return no Demo_Record, and WHILE the Source is `demo`, THE Dashboard_API SHALL return no Record of pack `receipt_checker`.
9. WHEN the Source is `real` and has no Records, THE Dashboard_Page SHALL explain that approving a receipt adds records and SHALL offer a control to view the demo data.
10. THE Demo_Seeder SHALL write only Records of pack `receipt_checker_demo`.
11. THE Demo_Seeder SHALL save Demo_Records without calling a model, without using the rate limiter, and without creating a review.

### Requirement 8: Per-visitor data separation

**User Story:** As a visitor, I want my records to stay private, so that nobody else can see what I approved.

#### Acceptance Criteria

1. THE Dashboard_API SHALL take the owner of every query only from the Visitor id of the request.
2. THE Dashboard_API SHALL read Records through `Storage.list`, which filters by pack and owner in SQL.
3. WHEN two Visitors have Records, THE Dashboard_API SHALL return to each Visitor only that Visitor's Records on every route, including the audit route and the exports.
4. THE Dashboard_API SHALL ignore any owner or visitor value in the query string or the body.
5. THE Dashboard_API SHALL send `Cache-Control: no-store` on every API answer.

### Requirement 9: Read-only behavior

**User Story:** As an operator, I want the dashboard to be unable to change data, so that approving stays the only way to add real records.

#### Acceptance Criteria

1. THE Dashboard_API SHALL expose only GET routes, plus `POST /api/erp/demo`.
2. THE Dashboard_Page SHALL contain no control that edits or deletes a Record.
3. THE Dashboard_API SHALL write to storage only in the demo seed route.
4. THE Dashboard_API SHALL answer 405 for a PUT, PATCH, or DELETE request to any `/api/erp` path.

### Requirement 10: Money and currency handling

**User Story:** As a finance-minded user, I want amounts to be exact and currencies never mixed, so that the numbers can be trusted.

#### Acceptance Criteria

1. THE Dashboard_API SHALL hold every Money_Value as `Decimal`.
2. THE Dashboard_API SHALL write every Money_Value in JSON as a plain decimal string without exponent notation.
3. THE Dashboard_API SHALL group every sum, average, and count of money by currency.
4. THE Dashboard_Page SHALL show every amount together with its currency code.
5. THE Dashboard_Page SHALL show a separate table section or a separate currency heading for each currency.

### Requirement 11: Safe rendering and strict content security policy

**User Story:** As a security reviewer, I want the page to render all data as plain text under the strict CSP, so that a hostile receipt cannot run script.

#### Acceptance Criteria

1. THE Dashboard_Page SHALL set text from the API only with `textContent` or `setAttribute`.
2. THE Dashboard_Page SHALL contain no inline script, no inline style, no `style` attribute, and no inline event handler.
3. THE `erp.js` file SHALL not use `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, or `eval`.
4. WHEN the web adapter serves `/erp`, `/static/erp.js`, or `/static/erp.css`, THE web adapter SHALL send the existing security headers, including the content security policy.
5. THE web adapter SHALL serve the three new page files only from the fixed asset table, so that a request path never becomes a file path.
6. WHEN the API returns a text containing HTML characters, THE Dashboard_Page SHALL show the characters as text.
7. THE Dashboard_Page SHALL draw the Chart with CSS classes, not with `style` attributes.

### Requirement 12: Accessible, mobile-first, themed page

**User Story:** As a user on a phone or with assistive technology, I want a page that works for me, so that I can read the dashboard anywhere.

#### Acceptance Criteria

1. THE Dashboard_Page SHALL include a viewport meta tag and a layout that works at a width of 320 CSS pixels without horizontal scrolling of the page body.
2. THE Dashboard_Page SHALL wrap each wide table in a container that scrolls horizontally and can be focused with the keyboard.
3. THE Dashboard_Page SHALL give each table a caption and header cells with `scope`.
4. THE Dashboard_Page SHALL give every interactive control an accessible name and a touch target of at least the existing `--touch-target` size.
5. WHEN data finishes loading or an error occurs, THE Dashboard_Page SHALL announce it in a live region.
6. WHEN a Visitor opens the audit or the movement, THE Dashboard_Page SHALL move keyboard focus to the heading of that section.
7. THE Dashboard_Page SHALL provide the same Halloween theme toggle as the receipt checker page and SHALL use only the existing CSS color variables.
8. THE Dashboard_Page SHALL not use color as the only way to show a finding's severity.

### Requirement 13: Structure and code rules

**User Story:** As a maintainer, I want the dashboard to follow the project's structure rules, so that the core stays generic and the code stays easy to read.

#### Acceptance Criteria

1. THE Dashboard SHALL keep all receipt-specific logic in `apps/receipt_checker/erp/` and `adapters/web/`.
2. THE Dashboard SHALL leave every file under `core/` unchanged.
3. THE erp package SHALL contain only pure functions: no network, no model call, no database access, no file access at call time, and no call to the current time.
4. WHEN a function needs the current time, THE Dashboard SHALL receive it as an argument from the injected clock.
5. THE Dashboard SHALL add no new dependency.
6. THE Dashboard's route functions SHALL each call only erp package functions and adapter helpers, and SHALL each have at most 12 statements.
7. THE Dashboard SHALL put each pure function under an example test and a Hypothesis property test.
8. THE Dashboard SHALL write all code, comments, page text and documentation in English.
