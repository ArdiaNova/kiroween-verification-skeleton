# Tester checklist

A manual test script for the Verification Skeleton. Work through it top to bottom. Tick a box when the result matches. When it does not, write what you saw on a new line under the step and keep going. Section 13 lists known problems, so you can tell new findings from known ones.

## How to read a step

Every step starts with **where** you look or act:

| Tag | Meaning |
|---|---|
| **[Terminal 1]** | The terminal where the server (or bot) runs. You read its output there. |
| **[Terminal 2]** | A second terminal in the project folder, for `curl` and other commands. |
| **[Browser]** | The web page, `http://127.0.0.1:8000` unless the step says otherwise. |
| **[Telegram]** | The Telegram app, chatting with your bot. |
| **[Files]** | Your file manager or editor. |

Then: **Do** is what you do, **Expect** is what must happen. Text in quotes is the exact text on screen.

Ids (W = web, L = ledger sheet, E = `/erp` page, M = model, R = RepoNecromancer, T = Telegram, S = safety, U = look and feel, P = publish, K = known problem) are for bug reports.

Before you start, turn off browser translation (Chrome: right-click the page > "Translate to..." > "Never translate this site"). A translated page changes labels and sample text, so they will not match this list.

## How to start the server

Run every command from the project folder:

```bash
cd /home/nino/Documents/project/hackathon/kiroween
```

**Start A, samples only (no model).** Used by sections 2, 3, 4, 4A and 4B.

```bash
.venv/bin/python -m adapters.web
```

**Start B, live (Gemini).** Used by sections 5 to 8 and 10. Load the keys in the same terminal first:

```bash
set -a; source .env; set +a
.venv/bin/python -m adapters.web
```

Some steps add a setting in front of the start command, for example `RATE_LIMIT_PER_VISITOR=2 .venv/bin/python -m adapters.web`. That setting applies to that run only.

To stop a server, press Ctrl+C in Terminal 1. Restart it after every change of start mode or setting. If Terminal 1 says "address already in use", another server is still running: stop it, or start with `WEB_PORT=8001` in front and use port 8001 everywhere in this list.

**Where approved receipts are saved**

- Start A saves approved receipts in a temporary database. It is empty at every start and is deleted when the server stops. `data.db` is not used.
- Start B and the Telegram bot save approved receipts in `data.db` in the project folder. The data stays until you delete the file (step 0.5).

There is no `sqlite3` program on this machine. To count saved receipts in `data.db`, run this in Terminal 2:

```bash
.venv/bin/python -c "import sqlite3; print(sqlite3.connect('data.db').execute('select count(*) from records').fetchone()[0])"
```

## 0. Before you start

- [x] **0.1** [Terminal 2] Do: `.venv/bin/pip install -e ".[dev]"`. Expect: it finishes without errors.
- [x] **0.2** [Files] Open `.env`. Expect: it has `LLM_API_KEY` (Gemini) and `LLM_FALLBACK_API_KEY` (DeepSeek). `TELEGRAM_TOKEN` is needed only for sections 9 and 9A. `AUDIO_TRANSCRIPTION=true` is needed only for section 9A.
- [x] **0.3** [Terminal 2] Do: `docker run --rm hello-world`. Expect: "Hello from Docker!". If it says "permission denied", log out and back in so the `docker` group applies.
- [x] **0.4** [Terminal 2] Do: `docker build -t repo-necromancer-sandbox:1 apps/repo_necromancer/sandbox`. Expect: "Successfully tagged repo-necromancer-sandbox:1". A "DEPRECATED: The legacy builder" warning is harmless.
- [x] **0.5** [Terminal 2] Start from clean data. Do: stop every server (Ctrl+C), then `rm -f data.db`. Expect: no `data.db` in the project folder.
- [x] **0.6** Open two terminals in the project folder: Terminal 1 for the server, Terminal 2 for commands.

## 1. Automated checks

All in [Terminal 2], with no server needed.

- [x] **1.1** Do: `.venv/bin/pytest -q`. Expect: no failures. With Docker working there is 1 skip ("uvicorn is installed, so the server would start").
- [x] **1.2** Do: `.venv/bin/pytest apps/receipt_checker -q`. Expect: all pass.
- [x] **1.3** Do: `.venv/bin/pytest apps/repo_necromancer -q -rs`. Expect: all pass, with no Docker skips.
- [x] **1.4** Do: `.venv/bin/python -m apps.receipt_checker.samples.generate --check` and `.venv/bin/python -m apps.repo_necromancer.samples.generate --check`. Expect: neither prints "Out of date".
- [x] **1.5** Do: `git check-ignore .kiro` and `git check-ignore .env`. Expect: the first prints nothing, the second prints `.env`.

## 2. Web page, samples only (start A)

[Terminal 1] Start the server with start A. [Browser] Open `http://127.0.0.1:8000`.

- [x] **W2.1** [Terminal 1] Expect, before the uvicorn lines: "Live extraction is off: LLM_API_KEY is not set. Only the bundled samples run."
- [x] **W2.2** [Terminal 2] Do: `curl localhost:8000/health`. Expect: `{"status":"ok","live_extraction":false,"packs":["receipt_checker"]}`.
- [x] **W2.3** [Browser] Expect, top to bottom: the title "Receipt Checker", the ghost mascot, a "Halloween theme: on" button (Halloween is the default look), a gray notice, "Add a receipt" with a currency choice with USD first and selected, then IDR, a photo input (on a phone or tablet also a "Take a photo" button under it; on a laptop that button is not shown), the box "Or paste the receipt text", a "Read receipt" button, "No receipt at hand?" with a sample list and a "Try with a sample receipt" button, then the section "Your ledger" with "Nothing is saved until you press Approve." under it. Links are bright green in the Halloween theme.
- [ ] **W2.4** [Browser] Expect: the gray notice says "Reading your own receipts is not available on this server. Try a sample receipt below." The "Read receipt" button is grayed out and does nothing when pressed. "Try with a sample receipt" works.
- [x] **W2.5** [Browser] Expect: there is no "What do you want to check?" choice (only one pack is on).
- [ ] **W2.6** [Browser] Expect at first: the sample list says "Choose a sample" and no printed text is shown. Press "Try with a sample receipt": "Choose a sample first." Do: pick a sample. Expect: its printed text appears in the gray box below the list.
- [ ] **W2.6a** [Browser] With "USD" chosen, the sample list has only usd samples and "Unsupported currency eur". Choose "IDR": the list changes at once to only idr samples and the EUR one, back on "Choose a sample" with no printed text shown.
- [x] **W2.7** [Terminal 2] Do: `curl -i localhost:8000/nope/samples`. Expect: `HTTP/1.1 404` and a JSON body, not an HTML page.
- [x] **W2.8** [Terminal 2] Do: `curl -i -X POST localhost:8000/receipt_checker/start -H 'Content-Type: application/json' -d '{"text":"x"}'`. Expect: `HTTP/1.1 503` and "Live extraction is not configured on this server."

## 3. Receipt samples (start A)

[Browser] The sample list shows only the samples of the chosen currency (plus the EUR one): keep "USD" for the usd rows and switch to "IDR" for the idr rows. For each row: pick the sample in the list, press "Try with a sample receipt", read the findings box above the values, then press "Reject" and accept the question, so the next sample starts clean.

"None" means a green line "✔ No problems found. Check the values below, then approve." and the smiling mascot.

| # | Sample | Expect |
|---|---|---|
| [x] **W3.1** | Clean usd | None |
| [x] **W3.2** | Clean idr | None |
| [x] **W3.3** | Clean usd discount | None. The discount is in "Other charges" as -4.75 |
| [x] **W3.4** | Clean idr service charge | None. The service charge is in "Other charges" |
| [x] **W3.5** | Null tax idr | None. Tax is empty, so the total check is skipped |
| [x] **W3.6** | Planted line sum matches subtotal usd | Error: "The line totals add up to 19.99 USD, but the subtotal is 21.99 USD." |
| [x] **W3.7** | Planted subtotal plus tax equals total idr | Error: subtotal plus tax plus other charges does not equal the total |
| [x] **W3.8** | Planted qty times price equals line usd | Error: quantity times unit price does not equal the line total |
| [x] **W3.9** | Planted possible duplicate idr | Warning: "... is already saved. This may be a duplicate." |
| [x] **W3.10** | Planted unusual price usd | Warning: an item price is far from its usual price |
| [x] **W3.11** | Planted implausible date future usd | Warning: the date is in the future |
| [x] **W3.12** | Planted implausible date past idr | Warning: the date is more than five years in the past |
| [x] **W3.13** | Unsupported currency eur | A red notice at the top that the model output did not match the schema. No review opens, and the page still works. (This sample replays a fixed answer. W6B.9 tests the real model.) |
| [x] **W3.13a** | No date idr | None. The Date box is empty and shows "(none)" |
| [x] **W3.13b** | Included tax idr | None. Tax is empty, Other charges is -9200, and the total is 42400 |

While doing section 3, also check:

- [x] **W3.14** [Browser] Each finding has a badge ("✖ Error", "Warning" or "Info"), a message, and an "Evidence" line. Click "Evidence": it opens and shows the numbers.
- [ ] **W3.15** [Browser] The mascot is alarmed when there is any finding, smiling when there is none, and waiting before a sample is loaded.
- [ ] **W3.16** [Browser] Press "Halloween theme: on" so it says "off", then press it again. In both looks the error badge keeps the same red color and cross icon.
- [x] **W3.17** [Browser] Press "Try with a sample receipt" 25 times in a row (Reject between presses is not needed). Expect: you are never blocked. Samples do not count toward the limit of 20 live requests.

## 4. Review, edit, approve, reject (start A)

Samples with earlier receipts (Planted possible duplicate idr, Planted unusual price usd) show their warning without saving those earlier receipts: the ledger stays empty until you press Approve.

[Browser] Use the sample "Planted line sum matches subtotal usd" unless a step says otherwise. The review is the form under the heading "Review", with the buttons "Save changes", "Approve" and "Reject".

- [x] **W4.1** Expect: one text box per value, in groups (Items > Item 1 > Name, Quantity, Unit price, Line total). Empty values show the gray placeholder "(none)".
- [x] **W4.2** Do: change Subtotal to 19.99 and Total to 21.75 (the planted total was built on the wrong subtotal), press "Save changes". Expect: the error disappears, the mascot smiles, and a notice says "Changes saved. The checks ran again."
- [ ] **W4.3** Do: press "Save changes" again without changing anything. Expect: "There are no changes to save." [Terminal 1] shows no new request line.
- [x] **W4.4** Do: clear the Tax box and save. Expect: Tax shows "(none)" and the findings are updated.
- [ ] **W4.5** Do: change a value and press "Approve" without saving. Expect: "Your changes were saved and checked again. Look at the result, then press Approve." It is not approved yet. Press "Approve" again: now it is approved.
- [x] **W4.6** Do: load a sample and press "Approve" with no edits. Expect: "Saved as record ... The audit trail has 1 entry." After edits (as in W4.5) the number of entries is higher.
- [x] **W4.7** Do: press "Reject", then "Cancel" on the question "Discard this receipt? Nothing will be saved.". Expect: the review stays. Press "Reject" again and "OK". Expect: "Discarded. Nothing was saved."
- [ ] **W4.8** Do: press "Add another receipt". Expect: back at "Add a receipt" with an empty form and the waiting mascot.
- [x] **W4.9** Do: type `<b>bold</b><script>alert(1)</script>` into the Store box and save. Expect: the text shows exactly as typed. No pop-up, no bold text.
- [x] **W4.10** Nothing is saved before Approve. Do: load a sample and reject it. Expect: the ledger at the bottom (section 4A) gets no new row. Then load one and approve it. Expect: its rows appear in the ledger. (Start A does not use `data.db`. W5.13 checks `data.db` in start B.)
- [x] **W4.11** Do: approve "Clean usd", load it again and approve it again. Expect: both approvals succeed, and the second review shows a possible-duplicate warning before you approve.
- [ ] **W4.12** Do: load a sample, wait more than 30 minutes, press "Approve". Expect: a red notice that the review was not found. The page still works. (Do this one last or skip it.)
- [x] **W4.13** Date in the future. Do: type `2099-05-30T10:15:00Z` in the Date box, press "Save changes". Expect: a warning that the date is in the future.
- [ ] **W4.14** Date without time. Do: type `2099-05-30` and save. Expect: it is read as midnight UTC (`2099-05-30T00:00:00Z`) and a warning says the date is in the future.
- [ ] **W4.15** Year only and text date. Do: type `2099` and save, then `30 May 2099` and save. **Known (K13.15):** `2099` is read as 2099 seconds after 1 Jan 1970 (a "more than five years in the past" warning), and `30 May 2099` gives a red "invalid" notice.
- [ ] **W4.16** In the review of "Clean usd", press "Remove item 1". Expect: the item is gone and the line-sum error appears. Press "Add item": an empty item is added at the end. Clear the Store box and save: no error, Store stays empty.
- [ ] **W4.17** [Browser] Read a receipt live. Expect: a notice counting seconds ("Reading your receipt… 3 s") while it runs, and under the Review heading "Read by <model> in N s. The numbers were checked by rules, not by the model."
- [ ] **W4.18** [Browser] Load "Planted line sum matches subtotal usd". Expect: "What was read" shows the printed receipt (beside the form on a wide window), the Subtotal box has a red border, the finding says "Look at: Subtotal" and has a button "Use Subtotal 19.99". Press it: the error is gone. For a photo, "What was read" shows the photo.

## 4A. Ledger sheet (start A)

The ledger is the section "Your ledger" at the bottom of the main page. It shows one row per item of every **approved** receipt, oldest at the top. Start A begins with an empty ledger at every server start.

- [x] **L4A.1** [Terminal 1] Restart the server (start A). [Browser] Reload the page. Expect: "No approved receipts yet." and a "Load demo data" button. Do: load a sample (do not approve). Expect: no row. Reject it. Expect: still no row.
- [x] **L4A.2** [Browser] Do: approve "Clean usd". Expect: three rows appear at the bottom of the ledger, each with a "New" marker and a highlight. The page scrolls to the first new row.
- [x] **L4A.3** Do: approve "Clean idr", then "Clean usd" again. Expect: new rows always go to the bottom, the "#" column runs 1, 2, 3 ... without gaps, and only the rows just added are marked "New".
- [x] **L4A.4** Expect, under the table: "Totals per currency" with one line each for USD and IDR (listed by currency code, so IDR is shown first), each with its own total, receipt count and item count. USD and IDR are never added together. The product tables ("Products in USD", "Products in IDR") are separate too.
- [x] **L4A.5** Do: load a sample, change the Store and one item name, press "Save changes", then "Approve". Expect: the ledger shows your edited values, not the original ones.
- [x] **L4A.6** Do: press "Load demo data". Expect: the ledger fills with demo rows, a notice says "Demo data. These are not your receipts.", and a "Show my receipts" button appears. Press "Show my receipts". Expect: your own rows return and the notice is gone. Press "Load demo data" again. Expect: the same demo rows, no doubles.
- [x] **L4A.7** Do: press "Download CSV" (with your own rows, then with demo data). Expect: files `erp-ledger-real.csv` and `erp-ledger-demo.csv`. Open one: the first line is `source,row,record_id,date,date_estimated,store,item,quantity,unit_price,line_total,currency`. If you set a Store to `=1+1` before approving, the CSV shows `'=1+1`.
- [x] **L4A.8** [Terminal 2] Do: `curl -i localhost:8000/api/erp/ledger`. Expect: `HTTP/1.1 200`, a `cache-control: no-store` header, and JSON with `lines`, `totals`, `products`, `skipped`, `truncated`. Do: `curl -i -X POST localhost:8000/api/erp/ledger`. Expect: `HTTP/1.1 405`.
- [x] **L4A.9** [Browser] Do: click "Audit" on the first row of a receipt. Expect: the `/erp` page opens in a new window (the main page stays open) and shows that receipt's audit trail (section 4B). The "See what your system receives" link in the ledger also opens a new window. It is the only one; the page has no footer.
- [ ] **L4A.10** [Browser] Wide window (1024 px or more, a normal laptop window). Expect: the ledger is wider than the form above it and centered. All columns fit with no sideways scroll, and the table has no scroll box of its own: the whole page scrolls. Load demo data: the table grows with its rows.
- [ ] **L4A.11** [Browser] Narrow window (under 1024 px; open dev tools with F12, press Ctrl+Shift+M and pick 375 px). Expect: the page does not scroll sideways, the table scrolls inside its own box, and buttons and links are at least 44 px high.
- [ ] **L4A.12** [Browser] Slowly resize the window across 1024 px, both ways. Expect: it switches between the wide sheet and the scroll box with no overlap or cut-off text.
- [ ] **L4A.13** [Browser] Narrow window, keyboard only. Expect: Tab reaches the table box (a visible outline), then the buttons and links. Arrow keys scroll the table. The header row stays visible while you scroll.
- [ ] **L4A.14** [Browser] In the Halloween theme (the default) and with it turned off. Expect: the table, striped rows, totals and the "New" marker stay readable. "New" is written as text, not shown by color alone.
- [ ] **L4A.15** [Browser] With rows on screen, [Terminal 1] stop the server, then [Browser] load a sample or press "Load demo data". Expect: a red notice. When the ledger tries to reload it says "The ledger could not be refreshed." and the old rows stay on screen.
- [ ] **L4A.16** Do in section 8 (both packs on). [Browser] Choose RepoNecromancer. Expect: the ledger section disappears. Choose Receipt Checker again: it comes back.
- [x] **L4A.17** Do in section 10 (with S10.4). Receipts approved as visitor `1.1.1.1` do not show in the ledger or CSV of visitor `2.2.2.2`:
  ```bash
  curl -s localhost:8000/api/erp/ledger -H 'X-Forwarded-For: 2.2.2.2'
  ```

## 4B. The /erp page (start A)

[Browser] Open `http://127.0.0.1:8000/erp`, or click "See what your system receives" on the main page. It is a separate, read-only page that shows what was saved after approval.

- [x] **E4B.1** Expect: the title "What your system receives", a line saying it is read-only and not a real ERP, and a link "Back to the receipt checker" that works.
- [x] **E4B.2** [Terminal 1] Restart the server first (empty data). [Browser] Expect: "My approved receipts" is selected, and the page says "No approved receipts yet. ..." with a "View demo data" button.
- [x] **E4B.3** Do: press "Load demo data". Expect: a notice "Demo data ready: 10 added, 10 in total.", "Demo data" becomes selected, and a dashed box says "Demo data. These receipts are made up from the bundled samples...". Press it again. Expect: "0 added, 10 in total."
- [x] **E4B.4** Expect: the receipts table lists 10 receipts (4 USD, 6 IDR) with store, date, total, currency and number of audit entries. USD and IDR have separate totals.
- [x] **E4B.5** Expect: the products table shows each item per currency with average price, last price, total quantity and purchases. "Nasi goreng" (IDR) has 6 purchases.
- [x] **E4B.6** Do: press "View movement" on Nasi goreng. Expect: a line chart going up and a table (date, quantity, unit price, store), oldest first.
- [x] **E4B.7** Do: press "View audit" on the IDR receipts one by one. Expect: one of them shows an edit of `total` from a number 10 times too big to the right one, with the time of the edit. The others show only the extraction.
- [x] **E4B.8** Do: click each of the four download links. Expect: files named with the source, for example `erp-records-demo.json` and `erp-products-demo.csv`.
- [x] **E4B.9** Do: select "My approved receipts". Expect: only receipts you approved on the main page. No demo receipts.
- [x] **E4B.10** [Terminal 2] Do: `curl -i -X DELETE localhost:8000/api/erp/records` and `curl -i localhost:8000/api/erp/nope`. Expect: `405` and `404`, both with `cache-control: no-store`. [Browser] The page has no edit or delete button anywhere.
- [ ] **E4B.11** [Browser] The page opens in the Halloween theme. With it on and off it is readable. At 375 px (see L4A.11) the tables scroll inside their own boxes.
- [ ] **E4B.13** [Browser] Wide window (1024 px or more): the `/erp` page uses most of the window width and every table shows all its columns with no sideways scroll. Narrow window (under 1024 px): the page is a narrow column and each table scrolls inside its own box.
- [x] **E4B.12** Do in section 10 (with S10.4): visitor `2.2.2.2` sees none of visitor `1.1.1.1`'s receipts. `curl -s localhost:8000/api/erp/records/<id of a 1.1.1.1 record>/audit -H 'X-Forwarded-For: 2.2.2.2'` says "Record not found."

## 5. Live reading, text and options (start B)

[Terminal 1] Stop the server and start it with start B. [Browser] Reload the page.

- [x] **W5.1** [Terminal 1] Expect, before the uvicorn lines: "Live extraction is on with Gemini model <name>." [Browser] Expect: the gray notice "Reading your own receipts is not available..." is gone, and "Read receipt" is no longer grayed out.
- [x] **W5.2** [Files] Open `apps/receipt_checker/samples/clean_idr.txt` and copy all its text. [Browser] Do: choose "IDR", paste into "Or paste the receipt text", press "Read receipt". Expect: the Review appears within about 10 seconds, and the values match the text (Warung Kelindra, 3 items, total 101200, IDR).
- [x] **W5.3** [Browser] Do: paste this text (no currency symbol) with "IDR" selected, then again with "USD" selected:
  ```
  TOKO MAJU
  Roti 2 x 7500 = 15000
  TOTAL 15000
  ```
  Expect: the Currency value in the review follows your choice each time.
- [ ] **W5.4** [Browser] Do: clear the text box and the photo, press "Read receipt". Expect: a red notice "Add a photo or paste the receipt text." [Terminal 1] shows no new request.
- [ ] **W5.5** [Browser] Do: paste some text **and** choose a photo, press "Read receipt". Expect: "Use either a photo or text, not both."
- [ ] **W5.6** [Browser] Do: choose a `.gif` or `.pdf` file as the photo. Expect: at once "Use a PNG, JPEG or WebP photo." and the file is cleared.
- [ ] **W5.7** [Browser] Do: choose a JPEG or PNG photo larger than 5 MB. Expect: no error. The preview appears, and "Read receipt" sends a smaller JPEG (at most 2000 px on the long side). [Terminal 1] shows the `POST /receipt_checker/start` line.
- [x] **W5.8** [Browser] Do: choose `apps/receipt_checker/samples/images/usd/clean_usd.png`. Expect: a preview of the picture appears. Press "Read receipt": the review appears.
- [ ] **W5.8a** [Browser, on a phone] Do: press "Take a photo". Expect: the back camera opens. Take a picture of a receipt. Expect: a preview appears, and "Read receipt" opens the review. Large camera photos and HEIC photos (iPhone) are made into a smaller JPEG first, so there is no size error. On a laptop the "Take a photo" button is not shown.
- [ ] **W5.9** [Browser] Do: paste more than 20,000 characters into the text box. Expect: the box stops at 20,000.
- [ ] **W5.10** [Browser] Do: press "Read receipt" twice quickly. Expect: the buttons are grayed out while it runs, and [Terminal 1] shows only one `POST /receipt_checker/start` line.
- [ ] **W5.11** [Terminal 1] Stop the server (keep the page open). [Browser] Press "Try with a sample receipt". Expect: "Could not reach the server. Check your connection and try again." [Terminal 1] Start it again (start B). [Browser] The buttons work again.
- [x] **W5.12** [Browser] Do: paste `hello` and press "Read receipt". Expect: either a review with empty values and findings, or a red notice that extraction failed. Do not approve.
- [x] **W5.13** `data.db` saves only on Approve. [Terminal 2] Count records (command under "Where approved receipts are saved"). [Browser] Read a receipt and reject it. [Terminal 2] Expect: the same count. [Browser] Read one and approve it. [Terminal 2] Expect: the count is one higher.

## 6. Your own nota photos (start B)

[Browser] For each photo in `apps/receipt_checker/samples/own/`: choose currency "IDR", choose the photo, press "Read receipt", and compare the review with the paper. The "Earlier reading" column is what Gemini read before. Write down what you see.

| Photo | Earlier reading | Check |
|---|---|---|
| [x] nota_1.jpg | beras 5 x 14000, minyak goreng 2 x 18000, gula 1 x 17000, total 123000, store empty, date 2026-11-01 | item names, quantities. Is the date on the paper? Earlier the store read "Toko Bu Ani" |
| [x] nota_2.jpg | TOKO SUMBER REJEKI, Indomie goreng 2 x 115000, Teh Celup 3 x 12500, total 267500, **date empty** | the paper has no date, so Date must be empty |
| [x] nota_3.jpg | store empty, date empty, daging ayam 2.5 x 38000, bawang merah 1.2 x ?, cabe 0.2 x 60000, total about 130000 to 131000 | decimals in quantity and price (readings differ between runs). The buyer name next to "Tuan Toko" must not be the store |
| [x] nota_4.jpg | store empty, date empty, kopi hitam 9 x 8000, teh tarik 4 x 9000, gorengan 15 x 1500, total 130500 | rotated photo. The first item may say "kopi hijau" |
| [x] nota_5.jpg | AGEN JAYA JAKARTA, Susu UHT 6 x 18500, gula pasir 5 x 16500, kopi bubuk 1 x 95000, total 288500, date empty | does the paper really have no date? |
| [x] nota_6.jpg | JUVENALIS MOTOR, five spare parts, total 285000, date 28 May 2026 | handwriting, date |
| [x] nota_7.jpg | ALFAMART KUSUMA INDAH, 2 items, subtotal 51600, other charges -9200, **tax empty**, total 42400, date 2026-11-15 06:10 | no tax error. Is the year 2025 or 2026 on the paper? |

For each photo, also check:

- [x] **W6.1** The review appears and the page does not break.
- [x] **W6.1a** nota_2, 3, 4 and 5 have an empty Date and no date warning. Do: type `2026-11-01T10:00:00+07:00` in Date and save. Expect: accepted, and no date warning (the date is plausible).
- [x] **W6.1b** nota_7 has no "subtotal plus tax" error and Tax is empty.
- [x] **W6.2** Do: correct every wrong value, press "Save changes". Expect: the findings update.
  - **Result 2026-12-01 (Kiro): failed, then fixed.** Without a subtotal, tax and other charges, the line totals are now checked against the total. nota_3 now shows \"The line totals add up to 155000 IDR, but the total is 130000 IDR.\"; nota_1 and nota_2 still show no problems.
- [ ] **W6.3** Write down which fields the model got wrong (store, date, names, numbers). This is your accuracy record for the demo.
- [x] **W6.4** Reject each one so test data does not pile up. Approve one, and check that it appears in the ledger.
- [x] **W6.5** Read the same photo twice. Expect: the same totals (small differences in item names are fine).

## 6A. USD sample pictures (start B)

[Browser] Pictures are in `apps/receipt_checker/samples/images/usd/`. The expected findings are also in `apps/receipt_checker/samples/images/README.md`. Keep currency "USD" (the default), choose the picture, press "Read receipt".

- [x] **W6A.1** `clean_usd.png`: Velmora Cafe, three items, total 33.89. No findings.
- [x] **W6A.2** `clean_usd_discount.png`: Other charges -4.75, total 48.87. No findings.
- [x] **W6A.3** `planted_line_sum_matches_subtotal_usd.png`: an error about the line sum and the subtotal.
- [x] **W6A.4** `planted_qty_times_price_equals_line_usd.png`: an error about quantity times price.
- [ ] **W6A.4b** `planted_subtotal_plus_tax_equals_total_usd.png`: an error that 30.75 plus 2.46 does not equal 35.21. "Use 33.21" clears it.
- [x] **W6A.5** `planted_implausible_date_future_usd.png`: a warning that the date is in the future.
- [x] **W6A.6** `planted_unusual_price_usd.png`, before you approve any history: no findings. Reject it.
- [x] **W6A.7** Read the four `planted_unusual_price_usd_history_N.png` pictures, 1 to 4, and approve each. Then read `planted_unusual_price_usd.png` again. Expect: a warning that Cold brew at 12.00 is far from its usual price.
- [x] **W6A.8** Read `clean_usd.png` and approve it, then read it again. Expect: a possible-duplicate warning. (The other-visitor part is S10.5.)
- [x] **W6A.9** Read one picture with the currency set to "IDR". Write down what comes back (the choice is only a hint).
- [ ] **W6A.10** Take a phone photo of one picture on your screen (a little tilted, with reflections) and read it. Write down which values are still right.

## 6B. IDR and EUR sample pictures (start B)

[Browser] Pictures are in `apps/receipt_checker/samples/images/idr/` and `apps/receipt_checker/samples/images/eur/`.

- [x] **W6B.1** `clean_idr.png`: Warung Kelindra, three items, tax 9200, total 101200. No findings.
- [x] **W6B.2** `null_tax_idr.png`: Tax empty, no findings.
- [x] **W6B.3** `clean_idr_service_charge.png`: Other charges 5000, tax 10500, total 115500. No findings.
- [x] **W6B.4** `no_date_idr.png`: Date empty, no date warning.
- [x] **W6B.5** `included_tax_idr.png`: Tax empty, Other charges -9200, total 42400. No "subtotal plus tax" error.
- [x] **W6B.6** `planted_subtotal_plus_tax_equals_total_idr.png`: an error that 75000 plus 8250 does not equal 85250.
- [x] **W6B.7** `planted_implausible_date_past_idr.png`: a warning that the date is more than five years in the past.
- [x] **W6B.8** Read `planted_possible_duplicate_idr.png` first: no warning, reject it. Read `planted_possible_duplicate_idr_history_1.png` and approve it. Read the first picture again: a possible-duplicate warning.
- [x] **W6B.9** `eur/unsupported_currency_eur.png` with "USD" (the default): a red notice that the output did not match, and no review.
- [x] **W6B.10** The same EUR picture with "IDR": still rejected. It is never relabeled to your choice.
- [x] **W6B.11** `usd/clean_usd.png` with "IDR": the page does not break. Write down the currency and amounts that come back.

## 7. Model backup, DeepSeek (start B with one setting changed)

[Terminal 1] Load the keys as in start B, then put the override in front of the start command. Do not edit `.env`.

- [x] **M7.1** [Terminal 1] Start with `LLM_API_KEY=wrong .venv/bin/python -m adapters.web`. [Browser] Read a pasted **text** receipt. Expect: the review appears (DeepSeek answered). [Terminal 1] shows "Primary model failed (...). Using the backup."
- [ ] **M7.2** Same server. [Browser] Read a **photo**. Expect: a red notice "The model could not answer right now (...)". DeepSeek cannot read images. With `LLM_BACKUP_MODEL` set, the second Gemini model reads the photo instead.
- [ ] **M7.3** [Terminal 1] Start with `LLM_API_KEY=wrong LLM_FALLBACK_API_KEY= .venv/bin/python -m adapters.web`. [Browser] Read a text receipt. Expect: a red notice "The model could not answer right now (GeminiError). Try again in a minute."
- [x] **M7.4** [Terminal 1] Start with `LLM_FALLBACK_API_KEY=wrong .venv/bin/python -m adapters.web`. [Browser] Read a text receipt. Expect: it works normally, and [Terminal 1] shows no "Primary model failed".
- [x] **M7.5** After approving one receipt in M7.1 and one in M7.4, [Terminal 2] run:
  ```bash
  .venv/bin/python -c "import sqlite3; [print(r) for r in sqlite3.connect('data.db').execute('select approved_at, model from records order by approved_at desc limit 2')]"
  ```
  Expect: the M7.1 record shows a DeepSeek model, the M7.4 record a Gemini model.
- [x] **M7.6** During any live test, if a red notice names `GeminiOverloadedError`, write down the time. It means Gemini was busy three times in a row.
  - **Result 2026-12-01 (Kiro):** one GeminiOverloadedError while reading nota_3. It passed on retry.
- [x] **M7.7** Expect: your keys never appear on the page, in `curl localhost:8000/health`, in red notices, or in Terminal 1. Search Terminal 1 for the first 6 characters of each key.

## 8. RepoNecromancer on the web (start B, both packs)

[Terminal 1] Start with `ENABLED_PACKS=receipt_checker,repo_necromancer .venv/bin/python -m adapters.web` (keys loaded).

- [x] **R8.1** [Terminal 2] `curl localhost:8000/health`. Expect: `"packs":["receipt_checker","repo_necromancer"]`.
- [x] **R8.2** [Browser] Expect: "What do you want to check?" with two choices.
- [ ] **R8.3** [Browser] Choose RepoNecromancer. Expect: the title "RepoNecromancer", "Add a function", "Check function", "Try with a sample function". The photo input and currency choice are gone, and the word "receipt" no longer appears. The ledger section is gone too (L4A.16).
- [x] **R8.4** Expect: the sample list has planted_empty_input, planted_rounding and planted_timezone. Picking one shows its description and code.
- [x] **R8.5** `planted_rounding`: an error with "Smallest counterexample: x=-1.0". Alarmed mascot.
- [x] **R8.6** `planted_timezone`: an error with "x=0".
- [x] **R8.7** `planted_empty_input`: an error with `x=''`.
- [x] **R8.8** Open "Evidence" on a finding. Expect: the claim id, the statement, the counterexample and the error name.
- [x] **R8.9** Expect: the values show Source, Description, and per claim Id, Statement, Kind and Params.
- [x] **R8.10** Do: change a claim's Kind to `sorted` and save. Expect: an "unsupported kind" error, and no sandbox test for that claim.
- [x] **R8.11** Do: clear the Function param and save. Expect: a "missing params" error.
  - **Result 2026-12-01 (Kiro): failed, then fixed.** A cleared param is now read as blank, so the page shows \"Claim c1 (non_negative) is missing: function.\"
- [x] **R8.12** Do: change the Source to another function and save. Expect: red "The checks could not be completed." [Terminal 1] says "Only the bundled sample functions can run."
- [x] **R8.13** [Terminal 1] Restart with `ALLOW_FREEFORM_CODE=true` added in front. Repeat R8.12. Expect: the edited code runs and the findings match it.
- [x] **R8.14** Free-form on. Do: enter a function with an endless loop (`while True: pass`). Expect: after about 20 seconds an error, and the page still works.
- [x] **R8.15** Free-form on. Do: enter a function that opens a network connection or writes a file. Expect: it fails inside the sandbox. No new file in the project folder.
- [ ] **R8.16** [Terminal 2] `docker rmi repo-necromancer-sandbox:1`. [Browser] Press a RepoNecromancer sample. Expect: the recorded result with "(Recorded run: this server has no Docker sandbox.)". Edit a claim and save: "The checks could not be completed." and [Terminal 1] says Docker is not available. Then rebuild the image (step 0.4).
- [x] **R8.17** Free-form on. Do: Source `def f(x): return abs(x)` with a claim of kind `non_negative` on `int`. Expect: "no counterexample found in 200 examples". It never says "proved".
- [ ] **R8.18** Choose Receipt Checker again. Expect: the receipt words, photo input, currency choice and ledger return, and the text box is empty.
- [x] **R8.19** Do: paste a description and a function in the RepoNecromancer box, press "Check function". Expect: with free-form off it is refused (as R8.12). With free-form on, claims are extracted and tested.
- [x] **R8.20** [Terminal 2] `curl -i -X POST localhost:8000/other_pack/sample/x`. Expect: 404. [Terminal 1] Start with `ENABLED_PACKS=../x`. Expect: "Configuration error: ..." and the server does not start.

## 9. Telegram bot

Needs `TELEGRAM_TOKEN` in `.env`. Stop the web server first. [Terminal 1] Run `set -a; source .env; set +a; .venv/bin/python -m adapters.telegram.bot`. The bot saves to `data.db`.

- [x] **T9.1** [Terminal 1] Expect: "Live extraction is on." (Without `LLM_API_KEY`: "No model is configured (LLM_API_KEY): the bot will say so.")
- [ ] **T9.2** [Telegram] Send `/start`, then `/help`. Expect: both reply with the instructions.
- [ ] **T9.3** [Telegram] Send the text of `clean_idr.txt`. Expect: "No problems found" (or findings), a list of `path = value` lines, and **Approve** and **Reject** buttons.
- [ ] **T9.4** [Telegram] Send `nota_6.jpg` as a photo (not as a file). Expect: the same kind of reply.
- [ ] **T9.5** [Telegram] Reply to the result message with `total = 285000`. Expect: a new result message with the checks run again.
- [ ] **T9.6** Reply with `tax =`. Expect: Tax is cleared.
- [ ] **T9.7** Reply with text that has no `=`. Expect: the bot explains the format and changes nothing.
- [ ] **T9.8** Reply with `currency = EUR`. Expect: an error, and the currency stays IDR.
- [ ] **T9.9** Press **Approve**. Expect: "Saved as record ..." and the buttons disappear. [Terminal 2] The record count went up by one.
- [ ] **T9.10** On another result, press **Reject**. Expect: "Discarded. Nothing was saved." and the count stays the same.
- [ ] **T9.11** Press an old Approve button again. Expect: the bot says the review is not found, and no second record is saved.
- [ ] **T9.12** From a second Telegram account, forward a result message from the first account and press its buttons. Expect: an error, and nothing is approved.
- [ ] **T9.13** Send a photo larger than 5 MB as a photo. Expect: the bot refuses it.
- [ ] **T9.14** [Terminal 1] Restart the bot. [Telegram] Reply to an old result message. Expect: the bot treats it as a new receipt (known, K13.10).
- [ ] **T9.15** Send a very long text. Expect: a reply, no crash. The result message is cut at 4000 characters.
- [ ] **T9.16** Send a sticker. Expect: no reply and no crash in [Terminal 1].
- [ ] **T9.17** Send `apps/receipt_checker/samples/images/eur/unsupported_currency_eur.png` as a photo. Expect: the extract error and no buttons.

## 9A. Telegram voice messages

Needs section 9 working.

- [ ] **T9A.1** Without `AUDIO_TRANSCRIPTION` (the default), [Telegram] send a voice message. Expect: "Audio input is turned off on this server. Send text or an image." Nothing saved.
- [ ] **T9A.2** [Terminal 1] Restart with `AUDIO_TRANSCRIPTION=true` in front. [Telegram] Record, for example: "Beli beras lima kilo empat belas ribu, total tujuh puluh ribu." Expect: a result message with Approve and Reject buttons.
- [ ] **T9A.3** Expect: the values match what you said (item, quantity, price, total), with numbers as digits.
- [ ] **T9A.4** Say numbers that do not add up on purpose. Expect: an error finding, as for typed text.
- [ ] **T9A.5** Approve and Reject work as in T9.9 and T9.10.
- [ ] **T9A.6** Send a recording of silence or noise. Expect: the bot says no speech was found. Nothing saved.
- [ ] **T9A.7** Send an MP3, WAV, OGG or FLAC file as audio. Expect: the same as a voice message. An M4A file gets a clear error, not a crash.
- [ ] **T9A.8** Send a recording over 10 MB. Expect: "The recording is larger than 10 MB." before any download.
- [ ] **T9A.9** [Terminal 1] Restart with `AUDIO_TRANSCRIPTION=true RATE_LIMIT_PER_VISITOR=2` in front. Send three voice messages. Expect: the third is refused with the limit.
- [ ] **T9A.10** [Terminal 1] Restart with `AUDIO_TRANSCRIPTION=true LLM_API_KEY=wrong` in front. Send a voice message. Expect: a transcription error that names the error type, and no buttons.
- [ ] **T9A.11** [Browser] The web page has no audio input. This is expected.

## 10. Limits, ownership and safety (start B)

- [x] **S10.1** [Terminal 1] Start with `RATE_LIMIT_PER_VISITOR=2` in front. [Browser] Read three pasted receipts. Expect: the third gives a red notice about the limit. "Try with a sample receipt" still works.
- [x] **S10.2** [Terminal 1] Start with `TRUSTED_PROXY_HEADER=X-Forwarded-For RATE_LIMIT_PER_DAY=2` in front. [Terminal 2] Send two live requests as `1.1.1.1`, then one as `2.2.2.2`:
  ```bash
  curl -s -X POST localhost:8000/receipt_checker/start -H 'Content-Type: application/json' -H 'X-Forwarded-For: 1.1.1.1' -d '{"text":"TOTAL 15000"}'
  ```
  Expect: the third request (`2.2.2.2`) is refused with HTTP 429.
- [x] **S10.3** [Terminal 1] Start with `RATE_LIMIT_PER_VISITOR=0`, then with `RATE_LIMIT_PER_VISITOR=abc`. Expect each time: "Configuration error: ... must be a whole number of 1 or more", no traceback, no server. The Telegram bot does the same.
- [x] **S10.4** Visitor separation. [Terminal 1] Start with `TRUSTED_PROXY_HEADER=X-Forwarded-For` in front. [Terminal 2]:
  ```bash
  curl -s -X POST localhost:8000/receipt_checker/sample/clean_usd -H 'X-Forwarded-For: 1.1.1.1'
  ```
  Copy the `review_id` from the answer. Then:
  ```bash
  curl -s -X POST localhost:8000/review/<review_id>/approve -H 'X-Forwarded-For: 2.2.2.2'
  curl -s -X POST localhost:8000/review/<review_id>/approve -H 'X-Forwarded-For: 1.1.1.1'
  ```
  Expect: the first approve fails (not found), the second succeeds with a `record_id`. Now do L4A.17 and E4B.12.
- [x] **S10.5** Same server. Approve `clean_usd` once as `1.1.1.1` (as in S10.4). Then load it again as `1.1.1.1` and as `2.2.2.2`. Expect: `1.1.1.1` gets a possible-duplicate warning, `2.2.2.2` does not.
- [x] **S10.6** [Terminal 2] `curl -i -X POST localhost:8000/receipt_checker/start -d 'not json'`. Expect: a 4xx status with a JSON body, not a crash page.
- [x] **S10.7** [Terminal 2] `curl -sI localhost:8000/`. Expect: a `content-security-policy` header. [Browser] F12 > Network, reload: every request goes to `127.0.0.1`.
- [x] **S10.8** [Terminal 2] `curl -i localhost:8000/static/anything-else`. Expect: 404. Only these are served: `/`, `/erp`, `/static/app.js`, `/static/style.css`, `/static/ledger.js`, `/static/ledger.css`, `/static/erp.js`, `/static/erp.css` and the three mascot pictures.
- [x] **S10.9** [Terminal 2] Send a broken picture:
  ```bash
  curl -i -X POST localhost:8000/receipt_checker/start -H 'Content-Type: application/json' -d '{"image_base64":"not-a-picture!!"}'
  ```
  Expect: a 4xx status with a clear message, and no model call.

## 11. Look and feel (either start)

- [ ] **U11.1** [Browser] Expect: both pages open in the Halloween theme, and the button says "Halloween theme: on". Press it: it says "off" and the colors change to the plain look. Press again: back to "on". Reloading the page starts in Halloween again. [Terminal 1] shows no request for it.
- [ ] **U11.2** [Browser] In both themes the text is readable, and the error red and icon do not change.
- [ ] **U11.3** [Browser] F12, Ctrl+Shift+M, 375 px wide. Expect: no sideways scrolling, buttons at least 44 px high, and tapping a text box does not zoom the page.
- [ ] **U11.4** On a real phone, open the page (same Wi-Fi, start with `WEB_HOST=0.0.0.0`, use your laptop's address). Expect: the photo input offers both camera and photo library, and "Take a photo" opens the camera directly (W5.8a).
- [ ] **U11.5** [Browser] Keyboard only. Expect: Tab reaches every control in a sensible order with a visible outline. After a review appears, the focus moves to the "Review" heading.
- [ ] **U11.6** [Browser] F12 > Elements: notices have `role="status"` or `role="alert"`, so screen readers announce them.

## 12. Before you publish the repo

- [x] **P12.1** [Files] Look at every photo in `apps/receipt_checker/samples/own/`. Expect: nothing private (personal names, phone numbers, home addresses, cashier names, member or card numbers). The photos are not committed yet. Add only the clean ones with `git add <file>`.
  - **Result 2026-12-01 (Kiro):** names and signatures covered with solid boxes (originals kept outside the repo in `~/kiroween-photo-originals/`). Re-read with Gemini: every total and store name is unchanged.
- [x] **P12.2** [Terminal 2] `git status`. Expect: no `.env`, `data.db` or `.venv`.
- [x] **P12.3** [Terminal 2] `git log -p | grep -E "AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9]{20,}"`. Expect: nothing. (A plain `AIza|sk-` search also finds this line and a test pattern.)
- [ ] **P12.4** Follow `README.md` in a fresh clone. Expect: setup, run and test commands work as written.
- [ ] **P12.5** [Files] `CREDITS.md` is accurate.
- [ ] **P12.6** The `docs/01_*.md` to `docs/06_*.md` Devpost pages are git-ignored. Decide if they should be public.
- [ ] **P12.7** The public demo (Vercel) runs with `ENABLED_PACKS=receipt_checker,repo_necromancer`. RepoNecromancer shows its recorded sample runs there, because Vercel has no Docker.

## 13. Known problems (confirm, do not report as new)

- [x] **K13.1** **Included tax.** A PPN printed as information (Alfamart style) is read as Tax empty. Other layouts can still give a false "subtotal plus tax" error. Fix: clear Tax and save. Report the layout.
- [ ] **K13.2** **Dates on photos.** When no date is printed, Date is empty and no date rule runs. Gemini can misread a printed year on a blurry receipt (nota_7: 2025 or 2026).
- [ ] **K13.3** **Store names.** The store is empty when the seller is not printed. Two receipts with an empty store, the same total and the same date can be flagged as duplicates.
- [ ] **K13.4** **Handwriting.** Names and numbers are sometimes misread and vary between runs. Reviewing before Approve is the safeguard.
- [ ] **K13.5** **No live re-check.** Checks run only on "Save changes" or "Approve", not when you leave a box. A far-future date shows its warning only after saving.
- [ ] **K13.6** **`.env` is not loaded automatically.** Without `set -a; source .env; set +a` in the same terminal, live extraction stays off.
- [ ] **K13.7** **Gemini model names change.** An HTTP 404 from Gemini may mean the model was retired: set `LLM_MODEL`. A busy model gives `GeminiOverloadedError`.
- [ ] **K13.8** **DeepSeek is text only.** No backup for photos or audio.
- [ ] **K13.9** **Property tests can miss bugs.** "No counterexample found" is not proof.
- [ ] **K13.10** **Telegram.** Only photos, text, voice and audio are handled (not pictures sent as files). Reply-to-edit stops working after a bot restart.
- [ ] **K13.11** **Review expiry.** Pending reviews disappear after 30 minutes.
- [ ] **K13.12** **Audio.** Only the Telegram bot takes voice, and it does not show the transcript.
- [ ] **K13.13** **Old records.** Records saved before the date became optional are still compared by the duplicate rule. New receipts without a date are never matched as duplicates.
- [x] **K13.14** **Other currencies.** Only USD and IDR are accepted. EUR, SGD, MYR, GBP and others are rejected. A model can still misread a symbol.
- [ ] **K13.15** **Date entry.** The Date box accepts a full date and time with a zone, or just `YYYY-MM-DD` (read as midnight UTC). `30 May 2099` is rejected, and `2099` is read as seconds after 1970.
- [x] **K13.16** **Start A forgets.** In start A, approved receipts live only until the server stops. The ledger and `/erp` are empty after every restart.
- [ ] **K13.17** **Two views of the same data.** The ledger at the bottom of the main page and the `/erp` page show the same approved receipts. The ledger shows items; `/erp` also shows movement and audit.

## Result log

| Date | Tester | Version or commit | Sections run | Failed steps (ids) | Notes |
|---|---|---|---|---|---|
| 2026-12-01 | Kiro (API and terminal) | 99a4faf | 2, 3, 4, 4A, 4B, 5, 6, 6A, 6B, 7, 8, 10, T9.1, P12.2, P12.3 | W6.2, R8.11 (both fixed the same day) | 129 passed, then 131 after the fixes. Not run (need a browser, phone or Telegram account): W2.4, W3.15, W3.16, W4.3, W4.5, W4.8, W4.12, L4A.10, L4A.11, L4A.12, L4A.13, L4A.14, L4A.15, E4B.11, W5.4, W5.5, W5.6, W5.9, W5.10, W5.11, W5.7, W6.3, W6A.10, M7.6, R8.3, R8.18, all of 9 and 9A except T9.1, 11, P12.1 photo check done by eye (see report). Full report: docs/test-run-2026-12-01.md |
