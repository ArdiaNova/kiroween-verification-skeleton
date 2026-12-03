# Design Document

## Overview

Add one planted USD sample through the existing generator, render its PNG, test the fix, then record a USD-led video. No change to `core/`, rules, or the web adapter is planned. Language: Python 3.11 (video scripts are Node.js and Python).

## Architecture

```
generate.py  --> planted_..._usd.txt/.json
render_images.py (system /usr/bin/python3, Pillow) --> images/usd/planted_..._usd.png
test_samples.py (existing loop) --> planted sample trips exactly its rule
new test --> apply Finding.fix --> re-run rules --> no findings
record.js (Playwright) --> build.py (ffmpeg) --> ~/Videos/kiroween-demo-usd.mp4
```

## Components and Interfaces

- **generate.py**: add a `SUBTOTAL_TAX_USD` receipt dict and `Sample("planted_subtotal_plus_tax_equals_total_usd", SUBTOTAL_TAX_USD, ("subtotal_plus_tax_equals_total",))` to the sample list, next to the IDR entry. Line items sum to the subtotal, tax is consistent, and only `total` is wrong. The expected-evidence entry in `test_samples.py` (as for the IDR sample) gets a USD row with `currency`, `expected_total`, `total`, `difference`.
- **render_images.py**: run with `/usr/bin/python3` because Pillow is not in `.venv`. Output goes to `images/usd/`.
- **images/README.md**: add a table row for the new PNG, in the style of the IDR row.
- **app.js `sampleCurrency`**: matches `usd` in the sample name, so the sample appears under USD without code changes. A web test confirms it.
- **Fix test**: in `apps/receipt_checker/tests/`, load the sample, take the finding's `fix`, apply it with the existing edit mechanism (`core/edits.py`), re-run verification, assert zero findings.
- **Video**: copy `record.js` and `build.py` to `/tmp/video`, edit scene 2 and the captions, save as `record-usd.js` and `build-usd.py` in `~/Videos/kiroween-video-src/`. Server runs on port 8130 with `DATABASE_URL=sqlite:////tmp/video/demo.db`.

## Data Models

No new models. The USD_Sample is a `.txt` plus `.json` pair in the existing receipt JSON shape, and the fix is the existing `Finding.fix` value.

## Error Handling

- Tracked Downloaded_Images: stop and report.
- `generate --check` mismatch: rerun `generate` and review the diff before committing.
- Missing Pillow in venv: use `/usr/bin/python3` for rendering only.

## Testing Strategy

Example-based tests only. Rules are already covered by existing example and Hypothesis tests, and this feature adds data, not rule logic. The existing planted-sample loop checks the exact-rule trip. The new test checks the fix leaves zero findings. The video task is manual and verified with ffprobe and frame extraction.

## Follow-up Fixes (Tasks 6-9)

- **CSV round trip**: reproduce with the failing Hypothesis example. A store name such as `"000000000"` suggests that the exporter or parser treats a zero-only field as empty or numeric (for example a truthiness check, a numeric cast, or a row filter that skips rows whose first field is falsy or zero-like). Fix the exporter or parser in `apps/receipt_checker/erp/` so that any string survives write then parse. Change the test strategy only if the generated name is invalid by the receipt model's own rules, and then record the reason in the test.
- **Captions**: pad the recorded frame in `build-usd.py` with a caption bar (for example 96 px below a 1280x624 capture, final 1280x720), or scroll the page in `record-usd.js` so content sits above the band. Captions are limited to 2 lines.
- **Re-record**: same server setup as task 4. Verification is frame extraction with ffmpeg, then viewing each image.
- **Commit**: stage named files only, never `samples/own/`.

## Retry on Invalid Output (Task 11)

**What the code does today.** `core/extract.py` already retries on a `ValidationError`, but with a hardcoded `MAX_RETRIES = 2` (3 attempts). Each retry prompt carries the field errors. `core/llm_fallback.py` `FallbackClient` tries the primary, then the backup on `LLMProviderError`, and rests the primary for 60 s. Gemini calls time out at 30 s (`core/llm_gemini.py`). Provider errors in `_ask` become `StageError("extract", ...)` at once, with no retry. `adapters/web/app.py` maps every `StageError` except limit and not-found to 422 with the message. In `app.js`, `api()` throws `Error(message)` and `guarded()` shows it in `#notice` with no action.

**Why the 422.** The server log shows one "Primary model failed ... Using the backup" line and then the 422, with no second provider line. So the primary failed once, the backup model answered, and every later attempt was pinned to the backup for the 60 s cooldown. The retries therefore went only to the backup, which returned invalid output each time (the log did not record the field errors, so the exact error is unknown). The retry prompt already carried the errors, so feeding them back was not the gap. The gaps: a bad backup answer never gave the primary another chance, nothing was logged, and the chain's worst case per pass is about 128 s (primary 30 s plus 4 s of 429/503 waits, backup the same, DeepSeek 60 s), so three passes could pass the 300 s limit.
**Core.**
- `core/extract.py`: `DEFAULT_RETRIES = 2` (unchanged behaviour), `MAX_RETRIES_LIMIT = 3`, `RETRY_START_LIMIT = 120.0`. `extract(..., retries=DEFAULT_RETRIES, monotonic=time.monotonic)`. A count outside 0..3 raises `StageError("extract", ...)`. Every rejected attempt is logged (field paths and messages only, never values). After a rejection, if the client has `answer_rejected()`, it is called. No new attempt starts once 120 s have passed. The final message reports the real number of attempts.
- `core/llm_fallback.py`: `FallbackClient.answer_rejected()` clears the primary's rest when the last answer came from the backup (and passes the call on to a nested backup), so the retry goes to the primary again.
- `core/pipeline.py`: `extract_retries: int = DEFAULT_RETRIES` on `PipelineContext` and `PipelineContext.build`, passed from `start()`.
- `core/config.py`: `retries_from_env(environ) -> int` reads `EXTRACT_MAX_RETRIES` (unset or blank means the default; not an integer 0..3 raises `ValueError` naming the variable). `context_from_env` passes it to `build`. README lists the variable.
- Provider errors stay a single immediate `StageError`, because `FallbackClient` already tried the backup.
**Worst case.** One pass over the chain is at most 34 + 34 + 60 = 128 s. A retry starts only if less than 120 s have passed, so a read ends within 120 + 128 = 248 s, and 282 s with a 34 s audio transcription first. Both are under 300 s.
**Web.** `api()` puts `status` and `stage` on the error it throws. In `app.js`, `readReceipt` catches a failed start call when it is retryable (no status, a status of 500 or more, or a 422 from stage `extract`) and shows a plain message ("The receipt could not be read this time. Nothing was saved." for a 422, else the host message) with a "Try again" button inside `#notice`. `showNotice` gets an optional action argument. The button is built with `make()`, with no inline handler (CSP), and calls `guarded(readReceipt)`, which reads the same form again. Input errors (422 from stage `start`), rate limits and oversize photos show only the message. No server route changes.
**Tests.** `tests/test_extract.py`: retry prompt carries the field errors, attempt count in the message, `retries=0`, out-of-range counts, the time limit (fake clock), and a Hypothesis test over `retries` 0..3. `tests/test_llm_fallback.py`: `answer_rejected` behaviour and the root-cause scenario (primary busy once, backup invalid, retry reaches the primary). `tests/test_config.py`: env parser (example plus Hypothesis). `adapters/web/tests/test_page_script.py` with `page_harness.js`: a failed read shows the message and the button, the button sends the same body again, input errors show no button.
## ERP Audit Overflow (Task 12)

**Cause.** In `adapters/web/static/erp.css`, `th, td` set `white-space: nowrap`, and at 64rem and wider `.table-scroll` sets `overflow-x: visible`. The audit table (`#audit-body`, filled by `renderAuditEntries` in `erp.js`) puts the extraction JSON in `old_text` and `new_text`, so one long line pushes past the right edge. On mobile the wrapper scrolls, so the page itself is not wider, but the cell is unreadable.

**Fix (CSS only).** Add a class `value-cell` to the Old value and New value cells (`cell(row, text, "value-cell")`, which the existing `cell` helper already supports through its class argument). In `erp.css`:

```css
td.value-cell {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  min-width: 12rem;
  max-width: 28rem;
  max-height: 10rem;
  overflow: auto;
}
```

`td` max-height only works with `display: block` on an inner element, so the cell content is wrapped in a `div.value-box` with these limits instead (`max-height: 10rem; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere`). The time, kind and field cells keep `nowrap`. Tests: static checks in `test_erp_page.py` that `erp.css` defines `.value-box` with `overflow-wrap:anywhere`, `pre-wrap` and a `max-height`, and that `erp.js` uses the class. A node harness test (the file already has one) checks the new markup for the two value columns.

## Deploy Check (Task 13)

Stage files by name, commit, `git push origin main`. Vercel deploys from main. Check `curl -s -o /dev/null -w '%{http_code}'` on the site root. For the sample read, call `POST /receipt_checker/sample/planted_subtotal_plus_tax_equals_total_usd` with a cookie jar and check the review JSON has one finding. Do not call approve. Sample reads use no model and no rate-limit slot, and an unapproved review stores nothing in Neon.

## Final Video (Task 14)

Copy `record-usd.js` and `build-usd.py` to `record-final.js` and `build-final.py`, change the output constant to `kiroween-demo-final.mp4` first (the cause of the task 10 overwrite). Scene order: intro, USD scene 2 as in the USD video, a new short IDR scene, ledger, `/erp` audit of the USD record, RepoNecromancer, kiro card, end card. The IDR scene replays `planted_subtotal_plus_tax_equals_total_idr` (no model, about 10 to 15 s) with the caption "Rupiah works too…". If the replay does not fit, use the sped-up nota_3 photo read instead. The server on port 8130 must be started by the user. The task probes `curl http://127.0.0.1:8130/health`, and if it fails, stops and prints the command from the task text. Frame checks include the `/erp` audit cells from task 12. Stop the server at the end and compare both sha256 values.

## Video Restore (Task 10)

The Original_Video was replaced by the first USD build (127.2 s, mtime 10:22) instead of the IDR build (125.6 s, mtime 09:32). The likely cause is that the USD scripts copied from `build.py` kept its output constant (`kiroween-demo.mp4`) rather than `kiroween-demo-usd.mp4`. Task 10 confirms this by inspecting `build-usd.py`, `record-usd.js` and `/tmp/video/build*.py`, fixes the path, and reports the actual cause.

Rebuild from the original `record.js` and `build.py` in `/tmp/video-idr` with a fresh SQLite DB on port 8130. Port the caption-bar layout (reserved padding band, captions of at most 2 lines) from `build-usd.py` into `build.py`. Scene 2 stays IDR. Record the sha256 of `kiroween-demo-usd.mp4` first and compare at the end. This is an ops task verified by `ffprobe` and frame inspection, with no code tests.
