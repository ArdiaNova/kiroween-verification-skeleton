# Tester checklist

A manual test script for the Verification Skeleton. Work through it top to bottom. Tick each box when the result matches. When it does not, write what you saw next to the step and keep going. Section 13 lists problems we already know about, so you can tell new findings from known ones.

Turn off browser translation (Chrome: right-click > "Never translate") before testing. A translated page changes button labels and sample text, so they will not match this list.

Ids (W = web, L = ledger sheet, E = /erp dashboard, T = Telegram, R = RepoNecromancer, M = model) are there so you can refer to a step in a bug report.

## 0. Before you start

- [ ] **0.1** In the project folder: `.venv/bin/pip install -e ".[dev]"` finishes without errors.
- [ ] **0.2** `.env` has `LLM_API_KEY` (Gemini) and `LLM_FALLBACK_API_KEY` (DeepSeek). `TELEGRAM_TOKEN` is needed only for sections 9 and 9A. `AUDIO_TRANSCRIPTION=true` is needed only for section 9A.
- [ ] **0.3** Docker works in your terminal: `docker run --rm hello-world`. If it says "permission denied", log out and back in so the `docker` group applies.
- [ ] **0.4** Build the sandbox image once: `docker build -t repo-necromancer-sandbox:1 apps/repo_necromancer/sandbox`.
- [ ] **0.5** Start from clean data: stop any running server, then delete `data.db` in the project folder if it exists.
- [ ] **0.6** Two terminals are handy: one for the server, one for `curl` commands.

Two ways to start the web server. Use the one the section asks for.

```bash
# A. Samples only (no model key)
.venv/bin/python -m adapters.web

# B. Live (keys loaded). Add ENABLED_PACKS=receipt_checker,repo_necromancer for section 8
set -a; source .env; set +a
.venv/bin/python -m adapters.web
```

Stop a server with Ctrl+C. If the port is busy, run `WEB_PORT=8001 ...` or stop the old process. Every `localhost:8000` and `127.0.0.1:8000` in this list means your web port: use 8001 if you moved it. To keep your own `data.db` safe, add `DATABASE_URL=sqlite:////tmp/test.db` in front of the command.

## 1. Automated checks

- [ ] **1.1** `.venv/bin/pytest -q` shows no failures. Skips are fine only for Docker tests (with Docker working there should be 1 skip, the uvicorn one).
- [ ] **1.2** `.venv/bin/pytest apps/receipt_checker -q` passes.
- [ ] **1.3** `.venv/bin/pytest apps/repo_necromancer -q -rs` passes. With working Docker there are no Docker skips.
- [ ] **1.4** `.venv/bin/python -m apps.receipt_checker.samples.generate --check` and `.venv/bin/python -m apps.repo_necromancer.samples.generate --check` both exit with no "Out of date" message.
- [ ] **1.5** `git check-ignore .kiro` prints nothing, and `git check-ignore .env` prints `.env`.

## 2. Web page, samples-only mode (start A)

Open `http://127.0.0.1:8000`.

- [ ] **W2.1** The terminal says "Live extraction is off: LLM_API_KEY is not set."
- [ ] **W2.2** `curl localhost:8000/health` returns `{"status":"ok","live_extraction":false,"packs":["receipt_checker"]}`.
- [ ] **W2.3** The page shows the title "Receipt Checker", a ghost mascot, a currency choice (Not sure, IDR, USD), a photo input, a text box, "Read receipt", a sample list, and at the bottom the section "Your ledger" (section 4A) with a link "See what your system receives" (section 4B).
- [ ] **W2.4** A gray notice says reading your own receipts is not available. "Read receipt" is disabled. "Try with a sample receipt" is enabled.
- [ ] **W2.5** There is no pack chooser (only one pack is enabled).
- [ ] **W2.6** Choosing a sample in the list shows its printed text below the list.
- [ ] **W2.7** `curl localhost:8000/nope/samples` returns a JSON error with status 404.
- [ ] **W2.8** `curl -X POST localhost:8000/receipt_checker/start -H 'Content-Type: application/json' -d '{"text":"x"}'` returns status 503 with "Live extraction is not configured on this server."

## 3. Receipt samples

For each sample: choose it, press "Try with a sample receipt", and compare the findings. "None" means the page says "No problems found" and the mascot is happy.

| # | Sample | Expected findings |
|---|---|---|
| [ ] **W3.1** | clean_usd | None |
| [ ] **W3.2** | clean_idr | None |
| [ ] **W3.3** | clean_usd_discount | None (a discount is an "other charge") |
| [ ] **W3.4** | clean_idr_service_charge | None (a service charge is an "other charge") |
| [ ] **W3.5** | null_tax_idr | None (tax is empty, so the total check is skipped) |
| [ ] **W3.6** | planted_line_sum_matches_subtotal_usd | Error: line totals do not add up to the subtotal |
| [ ] **W3.7** | planted_subtotal_plus_tax_equals_total_idr | Error: subtotal plus tax plus other charges does not equal the total |
| [ ] **W3.8** | planted_qty_times_price_equals_line_usd | Error: quantity times unit price does not equal the line total |
| [ ] **W3.9** | planted_possible_duplicate_idr | Warning: "... is already saved. This may be a duplicate." |
| [ ] **W3.10** | planted_unusual_price_usd | Warning: an item price is far from its usual price |
| [ ] **W3.11** | planted_implausible_date_future_usd | Warning: the date is in the future |
| [ ] **W3.12** | planted_implausible_date_past_idr | Warning: the date is more than five years in the past |
| [ ] **W3.13** | unsupported_currency_eur | Red notice at the extract stage saying the output did not match. The page stays usable. Nothing to review. (This sample replays a fixed answer. W6B.9 tests the real model.) |
| [ ] **W3.13a** | no_date_idr | None. The receipt prints no date, so the Date field is empty ("(none)") and no date warning appears |
| [ ] **W3.13b** | included_tax_idr | None. The PPN is printed after the total as information, so Tax is empty. 51600 minus 9200 equals the total 42400 |

For every error finding, also check:
- [ ] **W3.14** Each finding has a badge ("Error" with the fixed cross icon, "Warning", "Info"), a message, and an "Evidence" section that opens.
- [ ] **W3.15** With any finding the mascot is the alarmed one. With none it is the smiling one. Before a result it is the waiting one.
- [ ] **W3.16** The error icon and its red color stay the same in the Halloween theme.
- [ ] **W3.17** Pressing a sample twice does not use up request slots: after 25 sample presses you are not blocked (the default limit is 20 live requests).

## 4. Review, edit, approve, reject

Use `planted_line_sum_matches_subtotal_usd` unless a step says otherwise.

- [ ] **W4.1** The review shows one text box per value, grouped (Items > Item 1 > Name, Quantity, Unit price, Line total). Empty values show the placeholder "(none)".
- [ ] **W4.2** Change Subtotal to the correct sum and press "Save changes". The error finding disappears, the mascot turns happy, and a notice says the changes were saved.
- [ ] **W4.3** Press "Save changes" with no changes. The notice says there are no changes to save. No request is sent (watch the server log).
- [ ] **W4.4** Clear a value (for example Tax) and save. The field is empty afterwards and the checks ran again.
- [ ] **W4.5** Change a value and press "Approve" without saving. The page saves and re-checks first, shows a notice, and does **not** approve yet. A second press approves.
- [ ] **W4.6** Approve an unchanged review. The page says "Saved as record ... The audit trail has N entries." After edits, the number of entries is higher.
- [ ] **W4.7** Press "Reject", then "Cancel" on the question. The review stays. Press "Reject" again and accept. The page says "Discarded. Nothing was saved."
- [ ] **W4.8** "Add another receipt" returns to the input page with an empty form and the waiting mascot.
- [ ] **W4.9** Type `<b>bold</b><script>alert(1)</script>` into the Store field and save. The text appears as plain text, no alert pops up, no bold text.
- [ ] **W4.10** Nothing is stored before approval: open `data.db` (for example `sqlite3 data.db "select count(*) from records;"`) after a reject and check the count did not grow. After an approve it grew by one.
- [ ] **W4.11** Approve the same sample twice in a row (open it again, approve). Both succeed. Then repeat `planted_possible_duplicate_idr` and check W3.9 still behaves.
- [ ] **W4.13** Date in the future. Set Date to the full form `2099-05-30T10:15:00Z` and press "Save changes". A warning says the date is in the future.
- [ ] **W4.14** Date with no time. Set Date to `2099-05-30` and save. **Known:** it is rejected with a red notice ("... should have timezone info") and no check runs. Note what you see.
- [ ] **W4.15** Date as a year only (`2099`) and as text (`30 May 2099`). **Known:** `2099` is read as a number of seconds after 1970 and you get the "more than five years in the past" warning (wrong reason). `30 May 2099` is rejected as an invalid date. Note what you see.
- [ ] **W4.12** Leave a review open for more than 30 minutes, then press "Approve". The page shows an error that the review was not found. The page stays usable.

## 4A. Ledger sheet

Use start A (samples only) unless a step says otherwise. The ledger is the table "Your ledger" below the review window. The older `/erp` dashboard is separate and is checked in step L4A.9.

- [ ] **L4A.1** On a fresh start (`data.db` deleted) the section shows "No approved receipts yet." and a "Load demo data" button. A pending review (before Approve) adds no row. After Reject there is still no row.
- [ ] **L4A.2** Approve `clean_usd`. The new rows appear at the bottom, one per item, with a "New" marker and a highlight. The page scrolls to the first new row. A screen reader (or the `#ledger-live` text) says "Added 3 rows from Velmora Cafe".
- [ ] **L4A.3** Approve `clean_idr`, then `clean_usd` again. New rows always go to the bottom, row numbers run 1, 2, 3 and so on without gaps, and only the latest rows are highlighted.
- [ ] **L4A.4** Totals: IDR and USD each have their own total, receipt count and item count. The two are never added together. The product summary also lists each currency separately.
- [ ] **L4A.5** Edit a total or an item name in the review, save, approve. The ledger shows the edited value, not the extracted one.
- [ ] **L4A.6** Press "Load demo data". The sheet fills, a banner says these are not your receipts, and "Show my receipts" appears. Press it: your own rows return and the banner goes away. Pressing "Load demo data" twice does not create duplicates.
- [ ] **L4A.7** Press "Download CSV". The file is `erp-ledger-real.csv` (or `erp-ledger-demo.csv` for demo data). It has the columns `source, row, record_id, date, date_estimated, store, item, quantity, unit_price, line_total, currency`. A store name that starts with `=` is saved with a leading `'`.
- [ ] **L4A.8** `curl localhost:8000/api/erp/ledger` returns JSON with `lines`, `totals`, `products`, `skipped`, `truncated`, and a `Cache-Control: no-store` header. `curl -X POST localhost:8000/api/erp/ledger` returns 405.
- [ ] **L4A.9** Press "Audit" on the first row of a receipt. The `/erp` dashboard opens on the same source with that record's audit trail. Check that `/erp` itself still loads, lists the records, and offers exports.
- [ ] **L4A.10** Keyboard (window narrower than 1024 px): Tab reaches the scroll area of the table (visible focus outline), then the buttons and links. Arrow keys scroll the table. The header row stays visible while you scroll. Every control has a clear label.
- [ ] **L4A.11** Mobile and tablet (under 1024 px wide, for example 375 px): the page does not scroll sideways, the table scrolls inside its own box (maximum height about 24 rem), and buttons and links are at least 44 px high.
- [ ] **L4A.12** Halloween theme on: the table, zebra rows, totals and the "New" marker stay readable. The "New" marker is text, not only color.
- [ ] **L4A.13** Switch to RepoNecromancer (start B with both packs). The ledger section hides. Switch back to Receipt Checker: it returns.
- [ ] **L4A.14** Visitor separation (as S10.4, with `TRUSTED_PROXY_HEADER`): receipts approved as `1.1.1.1` do not show in the ledger or the CSV of `2.2.2.2`.
- [ ] **L4A.16** Laptop or desktop (window 1024 px or wider): the ledger section is wider than the form above it (up to 90 rem and 96% of the window), centered, and the table shows all columns with no sideways scroll and no inner scroll box. The page scrolls instead. Approve 10 or more receipts (or load the demo data): the table grows with its rows.
- [ ] **L4A.17** Resize the window from wide to narrow and back across 1024 px. The layout switches between the wide sheet and the scrolling box with no overlap or cut-off text.
- [ ] **L4A.15** Stop the server after the page loads, then approve or reload. A red notice says "The ledger could not be refreshed." and the old rows stay on screen.

## 4B. /erp dashboard (read-only view)

Open `http://127.0.0.1:8000/erp` (start A). It is a separate page that shows what the system received after approval. It is not a real ERP.

- [ ] **E4B.1** The page title is "What your system receives", it says it is read-only and not a real ERP, and a link "Back to the receipt checker" works.
- [ ] **E4B.2** With no approved receipts and "My approved receipts" selected, the page shows "No approved receipts yet..." and a "View demo data" button.
- [ ] **E4B.3** Press "Load demo data". 10 receipts are added (6 IDR, 4 USD). The page switches to demo data and a banner says it is demo data. Pressing it again adds nothing.
- [ ] **E4B.4** The receipts table lists each receipt with store, date, total, currency and number of audit entries. IDR and USD have separate totals and are never added together.
- [ ] **E4B.5** The products table groups items by name and currency (average price, last price, total quantity, purchases). "Nasi goreng" has 6 purchases with rising prices.
- [ ] **E4B.6** Press "View movement" on "Nasi goreng". A line chart and a table (date, quantity, unit price, store) appear, oldest first. Focus moves to the movement heading.
- [ ] **E4B.7** Press "View audit" on a receipt. You see what the model read, each edit with its time, and the final approved values. One IDR demo receipt shows a total that was 10 times too big and then corrected.
- [ ] **E4B.8** The four download links (receipts and products, JSON and CSV) download files named with the source (for example `erp-products-demo.csv`). A product name starting with `=` is saved with a leading `'` in the CSV.
- [ ] **E4B.9** Switching to "My approved receipts" shows only receipts you approved (demo data is never mixed in).
- [ ] **E4B.10** The page has no edit or delete control. `curl -X DELETE localhost:8000/api/erp/records` returns 405, and `curl localhost:8000/api/erp/nope` returns 404. Both carry `Cache-Control: no-store`.
- [ ] **E4B.11** Halloween theme toggles and stays readable. At 375 px width the tables scroll inside their own boxes.
- [ ] **E4B.12** A second visitor (as S10.4) sees none of the first visitor's receipts, products or audit trails. Another visitor's audit URL gives "Record not found."

## 5. Live reading, text and options (start B)

- [ ] **W5.1** The terminal says "Live extraction is on with Gemini model ..." and the gray notice is gone. "Read receipt" is enabled.
- [ ] **W5.2** Paste the text of `apps/receipt_checker/samples/clean_idr.txt` with currency "Not sure" and press "Read receipt". A review appears within about 10 seconds. The values match the printed receipt.
- [ ] **W5.3** Repeat with currency "IDR" and then "USD" on a receipt that shows no currency symbol. The chosen currency is used.
- [ ] **W5.4** Press "Read receipt" with nothing entered. A red notice asks for a photo or text. No request is sent.
- [ ] **W5.5** Enter text **and** choose a photo. A red notice says to use one or the other.
- [ ] **W5.6** Choose a `.gif` or `.pdf` file. It is refused at once and cleared.
- [ ] **W5.7** Choose a photo over 5 MB. It is refused at once and cleared.
- [ ] **W5.8** Choose a valid photo. A preview appears. Reading it works.
- [ ] **W5.9** Paste more than 20,000 characters. The box stops accepting text at 20,000.
- [ ] **W5.10** Press "Read receipt" twice quickly. Only one request goes out and the buttons are disabled while it runs.
- [ ] **W5.11** Stop the server while the page is open, then press a button. A red notice says it could not reach the server, and the buttons work again once the server is back.
- [ ] **W5.12** Paste text that is not a receipt ("hello"). Either the review has empty fields and findings, or a red notice says extraction failed. Nothing is saved either way.

## 6. Your own nota photos

Photos are in `apps/receipt_checker/samples/own/`. Upload each in start B with currency "IDR". Compare against the paper. The values below are what Gemini read in earlier runs. Record what you see.

| Photo | Earlier reading | Check |
|---|---|---|
| [ ] nota_1.jpg | beras 5 x 14000, minyak goreng 2 x 18000, gula 1 x 17000, total 123000, store empty, date 2026-11-01 | item names, quantities. Is the date on the paper? Earlier the store read "Toko Bu Ani" |
| [ ] nota_2.jpg | TOKO SUMBER REJEKI, Indomie goreng 2 x 115000, Teh Celup 3 x 12500, total 267500, **date empty** | the paper has no date, so Date must be empty |
| [ ] nota_3.jpg | store empty, date empty, daging ayam 2.5 x 38000, bawang merah 1.2 x ?, cabe 0.2 x 60000, total about 130000 to 131000 | decimals in quantity and unit prices (readings differ between runs). The buyer name next to "Tuan Toko" must not be the store |
| [ ] nota_4.jpg | store empty, date empty, kopi hitam 9 x 8000, teh tarik 4 x 9000, gorengan 15 x 1500, total 130500 | rotated photo. First item probably says "kopi hijau" |
| [ ] nota_5.jpg | AGEN JAYA JAKARTA, Susu UHT 6 x 18500, gula pasir 5 x 16500, kopi bubuk 1 x 95000, total 288500, date empty | check whether the paper really has no date |
| [ ] nota_6.jpg | JUVENALIS MOTOR, five spare parts, total 285000, date 28 May 2026 | handwriting, date |
| [ ] nota_7.jpg | ALFAMART KUSUMA INDAH, 2 items, subtotal 51600, other charges -9200, **tax empty**, total 42400, date 2026-11-15 06:10 | no tax error should appear. The year: is it 2025 or 2026 on the paper? |

For each photo:
- [ ] **W6.1** The review appears and the page shows no crash.
- [ ] **W6.1a** Photos with no printed date (nota_2, 3, 4, 5) show an empty Date field and no date warning. Type a date and save: it is accepted and the date rule runs.
- [ ] **W6.1b** `nota_7` shows no "subtotal plus tax" error and Tax is empty.
- [ ] **W6.2** Fix every wrong value in the form, press "Save changes", and confirm the checks ran again.
- [ ] **W6.3** Note which fields the model got wrong (store, date, names, numbers). This is the accuracy record for your demo.
- [ ] **W6.4** Reject each one (so test data does not pile up), or approve one and check that its record is saved.
- [ ] **W6.5** The same photo read twice gives the same totals (small wording differences in item names are acceptable).

## 6A. USD sample pictures

Pictures are in `apps/receipt_checker/samples/images/usd/`. See the `README.md` in `apps/receipt_checker/samples/images/` for the table of expected findings. Use start B. Currency "Not sure" or "USD".

- [ ] **W6A.1** `clean_usd.png`: values match the picture (Velmora Cafe, three items, total 33.89). No findings.
- [ ] **W6A.2** `clean_usd_discount.png`: Other charges is -4.75 and the total is 48.87. No findings.
- [ ] **W6A.3** `planted_line_sum_matches_subtotal_usd.png`: an error about the line sum and the subtotal.
- [ ] **W6A.4** `planted_qty_times_price_equals_line_usd.png`: an error about quantity times price.
- [ ] **W6A.5** `planted_implausible_date_future_usd.png`: a warning that the date is in the future.
- [ ] **W6A.6** `planted_unusual_price_usd.png` **before** any history: no findings.
- [ ] **W6A.7** Read the four `planted_unusual_price_usd_history_N.png` pictures, oldest first, and press Approve on each. Then read `planted_unusual_price_usd.png` again: a warning that Cold brew at 12.00 is far from its usual price.
- [ ] **W6A.8** Read `clean_usd.png`, approve it, and read it again. The second review shows a possible-duplicate warning. Then try with a different visitor (S10.4): no warning.
- [ ] **W6A.9** Upload one of the pictures with the currency set to IDR. The reading follows your choice (it is a hint) or the values look wrong. Write down what happens.
- [ ] **W6A.10** Take a phone photo of one of the pictures on your screen (slightly tilted, with reflections). The values still match, or you see which fields are wrong.

## 6B. IDR and EUR sample pictures

Pictures are in `apps/receipt_checker/samples/images/idr/` and `.../eur/`. The expected results are in the `README.md` next to them. Use start B.

- [ ] **W6B.1** `clean_idr.png`: Warung Kelindra, three items, tax 9200, total 101200. No findings.
- [ ] **W6B.2** `null_tax_idr.png`: Tax is empty and there are no findings.
- [ ] **W6B.3** `clean_idr_service_charge.png`: Other charges 5000, tax 10500, total 115500. No findings.
- [ ] **W6B.4** `no_date_idr.png`: Date is empty. No date warning.
- [ ] **W6B.5** `included_tax_idr.png`: Tax is empty, other charges -9200, total 42400. No "subtotal plus tax" error.
- [ ] **W6B.6** `planted_subtotal_plus_tax_equals_total_idr.png`: an error that 75000 plus 8250 does not equal 85250.
- [ ] **W6B.7** `planted_implausible_date_past_idr.png`: a warning that the date is more than five years in the past.
- [ ] **W6B.8** Read `planted_possible_duplicate_idr.png` first without history: no warning. Then read `planted_possible_duplicate_idr_history_1.png` and approve it, and read the first picture again: a possible-duplicate warning.
- [ ] **W6B.9** `unsupported_currency_eur.png` with "Not sure": a red notice that the output did not match, no review.
- [ ] **W6B.10** `unsupported_currency_eur.png` with the choice set to USD and then to IDR: still rejected. The receipt is never relabeled to the chosen currency.
- [ ] **W6B.11** A USD picture (`clean_usd.png`) with the choice set to IDR: the page does not crash. Note what currency and amounts come back.
- [ ] **W6B.12** In the Telegram bot, send `unsupported_currency_eur.png` as a photo: the bot answers with the extract error and no buttons.

## 7. Model backup (DeepSeek)

Run these with the keys loaded, then override one variable. Do not edit `.env`.

- [ ] **M7.1** Start the server with a deliberately wrong Gemini key: `LLM_API_KEY=wrong .venv/bin/python -m adapters.web` (after loading `.env`). Read a **text** receipt. It still works, because DeepSeek answers. The terminal log shows "Primary model failed".
- [ ] **M7.2** Same setup, read a **photo**. A red notice says the model call failed. DeepSeek does not read images, so there is no switch.
- [ ] **M7.3** Without `LLM_FALLBACK_API_KEY` and with the wrong Gemini key, a text receipt fails with "The model call failed (GeminiError)."
- [ ] **M7.4** With a wrong DeepSeek key and a working Gemini key, everything works normally (the backup is not used).
- [ ] **M7.5** Look at the saved record's model (for example `sqlite3 data.db "select model from records order by approved_at desc limit 1;"`). With the backup it shows the DeepSeek model, otherwise the Gemini model.
- [ ] **M7.6** Gemini busy case: when you see "GeminiOverloadedError" in a red notice during normal use, note the time. It means Gemini answered 429, 500 or 503 three times in a row.
- [ ] **M7.7** The keys never appear in the page, in `/health`, in error notices or in the server log. Search the terminal output for your key's first characters.

## 8. RepoNecromancer on the web (start B with both packs)

Start with `ENABLED_PACKS=receipt_checker,repo_necromancer`.

- [ ] **R8.1** `curl localhost:8000/health` lists both packs.
- [ ] **R8.2** The page shows "What do you want to check?" with two choices.
- [ ] **R8.3** Choose RepoNecromancer. The words change: title "RepoNecromancer", "Add a function", "Check function", "Try with a sample function". The photo input and currency choice are hidden. The word "receipt" no longer appears on the page.
- [ ] **R8.4** The sample list has three entries: planted_empty_input, planted_rounding, planted_timezone. Choosing one shows the description and the code.
- [ ] **R8.5** `planted_rounding`: Error finding with "Smallest counterexample: x=-1.0". Mascot alarmed.
- [ ] **R8.6** `planted_timezone`: Error finding with "x=0".
- [ ] **R8.7** `planted_empty_input`: Error finding with `x=''`.
- [ ] **R8.8** Each finding's Evidence shows the claim id, the statement, the counterexample and the error name.
- [ ] **R8.9** The values list shows Source, Description and each claim's Id, Statement, Kind and Params.
- [ ] **R8.10** Change a claim's Kind to `sorted` and save. A structural error appears ("unsupported kind") and no sandbox test is run for that claim.
- [ ] **R8.11** Clear the Function param and save. A "missing params" error appears.
- [ ] **R8.12** Change the Source to a different function and save. The sandbox refuses it with the red message "The checks could not be completed." (free-form code is off by default). The server log says "Only the bundled sample functions can run."
- [ ] **R8.13** Restart with `ALLOW_FREEFORM_CODE=true` and repeat R8.12. The edited source now runs and the findings reflect it.
- [ ] **R8.14** With free-form on, enter a function with an infinite loop. The check stops after about 20 seconds with an error and the page stays usable.
- [ ] **R8.15** With free-form on, enter a function that opens a network connection or writes a file. It fails inside the sandbox. Nothing is written to your disk, and no outbound request is made.
- [ ] **R8.16** Remove the sandbox image (`docker rmi repo-necromancer-sandbox:1`) and press a RepoNecromancer sample. The page shows "The checks could not be completed." and the log says Docker is not available. Nothing runs outside Docker. Rebuild the image afterwards (step 0.4).
- [ ] **R8.17** A passing claim says "no counterexample found in 200 examples" and never says "proved". (Write a correct function with free-form on, for example `def f(x): return abs(x)` with claim non_negative on int.)
- [ ] **R8.18** Switch back to Receipt Checker with the chooser. The words, photo input and currency choice return and the old text box is empty.
- [ ] **R8.19** In live mode, paste a description and function into the RepoNecromancer box and press "Check function". With free-form off it is refused (as R8.12). With it on, claims are extracted and tested.
- [ ] **R8.20** `curl -X POST localhost:8000/other_pack/sample/x` returns 404, and `ENABLED_PACKS=../x` stops the server at startup with a configuration error.

## 9. Telegram bot

Needs `TELEGRAM_TOKEN` from BotFather in `.env`. Run `set -a; source .env; set +a; .venv/bin/python -m adapters.telegram.bot`.

- [ ] **T9.1** The terminal says "Live extraction is on." With no `LLM_API_KEY` it says no model is configured.
- [ ] **T9.2** `/start` and `/help` both reply with the instructions.
- [ ] **T9.3** Send the text of a receipt. The bot replies with "No problems found" or findings, a list of `path = value` lines, and **Approve** and **Reject** buttons.
- [ ] **T9.4** Send a photo of `nota_6`. You get the same kind of reply.
- [ ] **T9.5** Reply to the result with `total = 285000` (or another value). A new result message appears with the checks re-run.
- [ ] **T9.6** Reply with `tax =` (empty). The value is cleared.
- [ ] **T9.7** Reply with text that has no `=`. The bot explains the format and changes nothing.
- [ ] **T9.8** Reply with `currency = EUR`. The bot shows an error and the review keeps IDR.
- [ ] **T9.9** Press **Approve**. The bot says "Saved as record ..." and the buttons disappear. Check `data.db` has the new record.
- [ ] **T9.10** Press **Reject** on another result. "Discarded. Nothing was saved." and no new record.
- [ ] **T9.11** Press an old Approve button after the review was approved or rejected. The bot says the review is not found. No second record is saved.
- [ ] **T9.12** With a second Telegram account, forward the first account's result message and press its buttons. The second account gets an error, and nothing is approved for either.
- [ ] **T9.13** Send a photo over 5 MB as a photo (if you can). The bot refuses it.
- [ ] **T9.14** Restart the bot and reply to an old result message. The bot treats the reply as a new receipt (the reply link is kept in memory only). Note this behavior.
- [ ] **T9.15** Send a very long text. The bot answers without crashing. The result message is cut at 4000 characters.
- [ ] **T9.16** Send a sticker or voice message. The bot does not crash. (It ignores it.)

## 9A. Telegram voice messages

Needs section 9 working and `AUDIO_TRANSCRIPTION=true` in the environment (with `LLM_API_KEY`). Voice recordings go to Gemini for transcription, then follow the normal text path.

- [ ] **T9A.1** Without `AUDIO_TRANSCRIPTION`, send a voice message. The bot answers "Audio input is turned off on this server. Send text or an image." Nothing is saved and no request slot is used.
- [ ] **T9A.2** With `AUDIO_TRANSCRIPTION=true`, record a short voice message, for example in Indonesian: "Beli beras lima kilo empat belas ribu, total tujuh puluh ribu." The bot replies with a result message and Approve and Reject buttons.
- [ ] **T9A.3** The values match what you said (item, quantity, price, total). Spoken numbers are written as digits.
- [ ] **T9A.4** The result is checked by the same rules as typed text. Say numbers that do not add up on purpose. An error finding appears.
- [ ] **T9A.5** Approve and Reject work on a voice result the same way as for text (T9.9 and T9.10).
- [ ] **T9A.6** Send a recording with silence or only noise. The bot says no speech was found. Nothing is saved.
- [ ] **T9A.7** Send an audio file (MP3, WAV, OGG, FLAC) as audio. It works the same as a voice message. A file type outside those four (for example M4A) gets a clear error from the bot, not a crash.
- [ ] **T9A.8** A recording over 10 MB is refused before it is downloaded.
- [ ] **T9A.9** Voice messages count toward the visitor's rate limit (set `RATE_LIMIT_PER_VISITOR=2` and send three).
- [ ] **T9A.10** With a wrong `LLM_API_KEY`, a voice message gives a transcription error that names the error type, and no review is created.
- [ ] **T9A.11** The web page has no audio input. This is expected.

## 10. Limits, ownership and safety

- [ ] **S10.1** Start with `RATE_LIMIT_PER_VISITOR=2` and keys loaded. Read three receipts in a row. The third shows an error naming the limit (HTTP 429). Samples still work.
- [ ] **S10.2** Start with `RATE_LIMIT_PER_DAY=2`. A different visitor (see S10.4) is blocked after two total requests.
- [ ] **S10.3** `RATE_LIMIT_PER_VISITOR=0` or `abc` stops the server at startup with "Configuration error: ... must be a whole number of 1 or more" and no traceback. The Telegram bot does the same.
- [ ] **S10.4** Visitor separation. Start with `TRUSTED_PROXY_HEADER=X-Forwarded-For`. Use curl with two addresses:
  ```bash
  curl -s -X POST localhost:8000/receipt_checker/sample/clean_usd -H 'X-Forwarded-For: 1.1.1.1'
  ```
  Copy the `review_id`, then try `POST /review/<id>/approve` with `X-Forwarded-For: 2.2.2.2`. It fails. With `1.1.1.1` it works.
- [ ] **S10.5** Duplicate and unusual-price history is per visitor: run `planted_possible_duplicate_idr` as `1.1.1.1` and as `2.2.2.2`. Each gets their own history and the warning appears for both.
- [ ] **S10.6** `curl -s -X POST localhost:8000/receipt_checker/start -d 'not json'` returns a JSON error, not a crash page.
- [ ] **S10.7** The response headers of `/` include a strict `Content-Security-Policy`. Check with `curl -sI localhost:8000/`. The page loads nothing from other sites (browser dev tools, Network tab).
- [ ] **S10.8** `curl localhost:8000/static/anything-else` returns 404. Only the fixed files are served: the page, `app.js`, `style.css`, `ledger.js`, `ledger.css`, `erp.html` (as `/erp`), `erp.js`, `erp.css` and three mascot files.
- [ ] **S10.9** An invalid base64 image in `image_base64` is rejected with a clear error.

## 11. Look and feel

- [ ] **U11.1** "Halloween theme: off" switches to on and back. Colors change, and the pressed state is announced (`aria-pressed`). No server request is made.
- [ ] **U11.2** In both themes the text is readable and the error red and icon do not change.
- [ ] **U11.3** In the browser's device mode at 375 px width: no sideways scrolling, buttons are easy to tap (at least 44 px), inputs do not zoom the page on focus.
- [ ] **U11.4** On a real phone, the photo input offers both camera and library.
- [ ] **U11.5** Keyboard only: Tab reaches every control in a sensible order, the focus outline is visible, and after a review appears the focus moves to the "Review" heading.
- [ ] **U11.6** A screen reader (or the browser's accessibility tree) announces notices (they use `role=status` or `role=alert`).

## 12. Before you publish the repo

- [ ] **P12.1** Look at every photo in `apps/receipt_checker/samples/own/`. Nothing private is visible: no personal names, phone numbers, addresses of people, cashier names, member or card numbers. Crop or cover anything you do not want public.
- [ ] **P12.2** `git status` shows no `.env`, no `data.db`, no `.venv`.
- [ ] **P12.3** `git log -p | grep -E "AIza|sk-"` finds nothing (no key was ever committed).
- [ ] **P12.4** `README.md`: follow it on a clean machine or a fresh clone. Setup, run and test commands work as written.
- [ ] **P12.5** `CREDITS.md` is accurate. If you add CORD photos, add them to `samples/cord/` and list any changes.
- [ ] **P12.6** The `docs/01_*.md` to `docs/06_*.md` Devpost pages are not in the repo (they are git-ignored). Decide if they should be.
- [ ] **P12.7** The public demo is started without `LLM_API_KEY` (samples only) and with `ENABLED_PACKS=receipt_checker` unless the server has Docker and the sandbox image.

## 13. Known problems (confirm, do not report as new)

These are already known. Confirm each one and note whether it matters to you.

- [ ] **K13.1** **Included tax.** Fixed by a prompt change (`receipt-v5`): a PPN printed as information (Alfamart style) is read as `tax = null`. The model can still get it wrong on other layouts. If a false "subtotal plus tax" error appears, clear the Tax field and save. Report the layout.
- [ ] **K13.2** **Dates.** The date is now optional. When none is printed, the field is empty and no date rule runs. Gemini can still misread a printed year on a blurry receipt (`nota_7`: 2025 or 2026).
- [ ] **K13.14** **Unsupported currencies.** The schema sent to the model accepts any currency code, so the model can write EUR and the receipt is rejected. Before this fix the model relabeled a EUR receipt as USD. Check that receipts in other currencies (EUR, SGD, MYR, GBP) are always rejected. A model could still misread a symbol.
- [ ] **K13.3** **Store names.** Form labels and the buyer name next to "Tuan Toko" are no longer used as the store. The store is empty when the seller is not printed. Two receipts with an empty store, the same total and the same date can still be flagged as duplicates.
- [ ] **K13.4** **Handwriting.** Item names and numbers are sometimes misread, and readings vary a little between runs (for example "kopi hijau" read as "kopi hitam"). Reviewing before approving is the safeguard.
- [ ] **K13.5** **No automatic re-check.** Edits are re-checked only when you press "Save changes" (or approve). It does not happen when you leave a field.
- [ ] **K13.6** **`.env` is not loaded automatically.** You must run `set -a; source .env; set +a` before starting a server, or live extraction stays off.
- [ ] **K13.7** **Gemini model names change.** If you see an HTTP 404 from Gemini, the model name may be retired. Set `LLM_MODEL` to an available model. A busy model returns 503 (you see `GeminiOverloadedError`).
- [ ] **K13.8** **DeepSeek is text only** and does not read photos or audio.
- [ ] **K13.9** **Property tests can miss bugs.** A RepoNecromancer result of "no counterexample found" is not proof.
- [ ] **K13.10** **Telegram:** only photos, text, voice and audio messages are handled (not images sent as files), and reply-to-edit stops working after the bot restarts.
- [ ] **K13.11** **Review expiry:** pending reviews disappear after 30 minutes.
- [ ] **K13.12** **Audio:** only the Telegram bot takes voice input, and it does not show you the transcript. Check the extracted values instead.
- [ ] **K13.13** **Old records.** Records saved before the date became optional still load and are still compared by the duplicate rule. New receipts without a date are never matched as duplicates.

- [ ] **K13.15** **Date entry.** The Date field accepts only a full date and time with a zone (`2026-03-04T14:30:00+07:00` or `...Z`). `2099-05-30` is rejected, `2099` is read as seconds after 1970, and `30 May 2099` is rejected. There is no hint under the field yet.
- [ ] **K13.16** **No live re-check** (also K13.5). A far-future date shows a warning only after "Save changes" or "Approve", not when you leave the field.
- [ ] **K13.17** **Two dashboards.** The ledger at the bottom of the main page and the `/erp` page show the same data. The ledger shows items, `/erp` also shows receipts, movement and audit.

## Result log

| Date | Tester | Version or commit | Sections run | Failed steps (ids) | Notes |
|---|---|---|---|---|---|
| | | | | | |
