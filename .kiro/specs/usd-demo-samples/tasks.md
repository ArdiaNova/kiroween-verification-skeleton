# Implementation Plan: USD Demo Samples

## Overview

Remove unlicensed images, add the USD planted sample with a fix test, commit and push, then record a USD-led demo video.

## Tasks

- [x] 1. Remove unlicensed downloaded images
  - Run `git status` and confirm `sample-US-receipt-1.png`, `sample-US-receipt-2png` and `sampe-US-receipt-3.jpg` in `apps/receipt_checker/samples/images/usd/` are untracked. If any is tracked, stop and report.
  - Delete the three files. Delete `/tmp/video/receipt2.png` if it exists.
  - _Requirements: 1.1, 1.2, 1.3_

- [x] 2. Add the USD planted sample and its tests
  - [x] 2.1 Add the sample to the generator and render the image
    - Add a realistic US receipt to `generate.py` with only the total wrong, following the IDR pattern. Run `python -m apps.receipt_checker.samples.generate`.
    - Render the PNG with `/usr/bin/python3 -m apps.receipt_checker.samples.render_images` into `images/usd/`.
    - Add the README row in `samples/images/README.md` and any sample index entry (for example the tester checklist).
    - _Requirements: 2.1, 2.2, 2.4, 3.1, 3.2_
  - [x] 2.2 Add tests for the sample and the fix
    - Add the USD evidence row to `test_samples.py` so the sample trips exactly its own rule.
    - Add a test that applies `Finding.fix` and asserts zero findings.
    - Add a web test that the sample list shows it under USD.
    - Run `.venv/bin/pytest apps/receipt_checker adapters/web -q` and `.venv/bin/python -m apps.receipt_checker.samples.generate --check`.
    - _Requirements: 2.2, 2.3, 2.4, 3.3_

- [x] 3. Commit and push
  - Stage the specific files only (generator, sample files, PNG, README, tests, deletions). Do not stage `apps/receipt_checker/samples/own/`.
  - Commit with a clear message and push to `origin main`.
  - _Requirements: 4.1, 4.2, 4.3_

- [x] 4. Record the USD-led demo video (manual/ops task, no code tests)
  - Create `/tmp/video`. Copy `~/Videos/kiroween-video-src/record.js` and `build.py` there. Save the edited versions as `record-usd.js` and `build-usd.py` in `~/Videos/kiroween-video-src/`.
  - Start the server: `(set -a; . ./.env; set +a; DATABASE_URL=sqlite:////tmp/video/demo.db ENABLED_PACKS=receipt_checker,repo_necromancer PYTHONUNBUFFERED=1 WEB_PORT=8130 nohup .venv/bin/python -m adapters.web > /tmp/video/server.log 2>&1 &)`. Never use Neon.
  - Scene 2: select USD, choose `planted_subtotal_plus_tax_equals_total_usd`, click fix, approve. Keep scene 3 (`samples/own/nota_3.jpg`), scene 4 (`/erp`) and scene 5 (`planted_rounding`).
  - Update captions to `$` amounts and say the ledger keeps separate USD and IDR totals.
  - Tools: Node `/home/nino/.nvm/versions/node/v24.22.2/bin/node`, playwright-core under `/home/nino/.nvm/versions/node/v24.22.2/lib/node_modules/n8n/node_modules/playwright-core`, Chromium `/home/nino/.cache/ms-playwright/chromium-1194/chrome-linux/chrome`, ffmpeg 6.1.1, Noto fonts.
  - Output `~/Videos/kiroween-demo-usd.mp4` (at most 180 s, 1280x720). Do not delete or overwrite `~/Videos/kiroween-demo.mp4`.
  - Verify with `ffprobe` (duration, resolution) and extract a few frames to check scene 2. Then stop the server.
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

- [x] 5. Final check
  - Confirm `git status` is clean apart from `samples/own/`, the push succeeded, and `kiroween-demo.mp4` is unchanged.
  - _Requirements: 1.1, 4.3, 5.6_

- [x] 6. Fix the failing `test_property_14_csv_round_trip`
  - Reproduce with `.venv/bin/pytest apps/receipt_checker/tests/test_erp_export.py -q`. The failure occurs when Hypothesis generates a store name made of long runs of zeros, and `parse_records` then returns no rows.
  - Find the root cause in the ERP export or parse code under `apps/receipt_checker/erp/`. Fix the real bug. Narrow the test strategy only if the input is genuinely invalid, and explain the choice in the final report.
  - Run `.venv/bin/pytest apps/receipt_checker adapters/web -q`. All tests must pass.
  - _Requirements: 6.1, 6.2, 6.3, 6.4_

- [x] 7. Fix the demo video captions
  - In `~/Videos/kiroween-video-src/build-usd.py` and/or `record-usd.js`, shorten captions to at most 2 lines.
  - Place captions in a band that covers no content, by scrolling the page or reserving a caption bar by padding the frame. Scene 2 must not cover the "What was read" panel or the Store field. The ledger frame must show its top rows.
  - _Requirements: 7.1, 7.2, 7.3_

- [x] 8. Re-record and verify `~/Videos/kiroween-demo-usd.mp4` (manual/ops task, no code tests)
  - Start the server on port 8130 with `DATABASE_URL=sqlite:////tmp/video/demo.db` as in task 4. Never use Neon. Overwrite only the USD file, never `~/Videos/kiroween-demo.mp4`.
  - Extract and view frames for: the intro card; USD scene 2 before the fix, after the fix, and the approve step; the IDR nota_3 photo scene (whether the photo read succeeded or showed an error); the ledger; the `/erp` audit; the RepoNecromancer run result; the end card.
  - Any visible error, toast, failed read, or covered content is a failure. Fix the cause and re-record.
  - Check duration (at most 180 s) and 1280x720 with `ffprobe`. Stop the server afterwards.
  - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5_

- [x] 9. Commit and push the fixes
  - Stage specific files only: the ERP code fix, any test change, `.kiro/specs/usd-demo-samples/tasks.md` and `tasks.meta.json`. Do not stage `apps/receipt_checker/samples/own/`.
  - Commit with a clear message and push to `origin main`.
  - _Requirements: 9.1, 9.2, 9.3_

- [x] 10. Restore the IDR demo video (manual/ops task, no code tests)
  - Record `sha256sum ~/Videos/kiroween-demo-usd.mp4` before starting. Do NOT touch that file.
  - First find out how the overwrite happened. Inspect `~/Videos/kiroween-video-src/build-usd.py`, `record-usd.js`, `/tmp/video/build*.py` and any output-path constants. Fix any wrong output path and report the cause.
  - Rebuild `~/Videos/kiroween-demo.mp4` from the ORIGINAL `~/Videos/kiroween-video-src/record.js` and `build.py` (IDR-led: scene 2 selects IDR and `planted_subtotal_plus_tax_equals_total_idr`). Use the caption-bar layout from `build-usd.py` so captions do not cover content, and save that change into `build.py`.
  - Work in `/tmp/video-idr` with a fresh SQLite DB, and run the local server on port 8130. Never use Neon.
  - Verify every scene by viewing extracted frames, with no errors or covered content. Check duration (at most 180 s) and 1280x720 with `ffprobe`.
  - Stop the server. Confirm the sha256 of `kiroween-demo-usd.mp4` is unchanged.
  - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8_

- [x] 11. Retry invalid model output, and add a "Try again" action
  - In `core/extract.py` replace `MAX_RETRIES = 2` with `DEFAULT_RETRIES = 2` (unchanged) and a limit of 3. Add `retries` and `monotonic` arguments to `extract`. An out-of-range value raises `StageError("extract", ...)`. Log each rejected attempt (field paths only). Start no new attempt after `RETRY_START_LIMIT = 120` s. The final message reports the real attempt count.
  - In `core/llm_fallback.py` add `FallbackClient.answer_rejected()`: when the backup's answer was invalid, the retry goes to the primary again instead of staying on the backup for the cooldown. `extract` calls it when the client has it. Keep `core/` generic.
  - Add `extract_retries` to `PipelineContext` and `PipelineContext.build` in `core/pipeline.py`, and pass it from `start()`. Add `retries_from_env` to `core/config.py` (env `EXTRACT_MAX_RETRIES`, ValueError naming the variable if it is not an integer 0..3) and use it in `context_from_env`. Document the variable in `README.md`.
  - In `adapters/web/static/app.js`, show a plain message and a "Try again" button in `#notice` when a live read fails (no status, 5xx, or 422 from stage `extract`). The button calls `guarded(readReceipt)` on the same input. Build it with `make()`, with no inline handlers (strict CSP).
  - Tests: update `tests/test_extract.py` (constants, attempt count, `retries=0`, out-of-range, time limit, Hypothesis over `retries` 0..3); add `answer_rejected` and root-cause scenario tests in `tests/test_llm_fallback.py`; add env parser tests in `tests/test_config.py`; add page tests with `page_harness.js` scenarios in `adapters/web/tests/test_page_script.py`.
  - Run `.venv/bin/pytest tests adapters/web apps/receipt_checker -q`.
  - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7_

- [x] 12. Make long values in the `/erp` audit table wrap or scroll inside their cell
  - In `adapters/web/static/erp.js` `renderAuditEntries`, put the Old value and New value text in a `div.value-box`. In `adapters/web/static/erp.css` add `.value-box` with `white-space: pre-wrap`, `overflow-wrap: anywhere`, `max-height: 10rem`, `overflow: auto` and a `max-width`. Keep the time, kind and field cells on one line. Check the 64rem rule that sets `.table-scroll` to `overflow-x: visible`.
  - Add static checks in `adapters/web/tests/test_erp_page.py` for the CSS rule and the markup, and extend the Node harness check for the two value columns.
  - Run `.venv/bin/pytest adapters/web -q`.
  - _Requirements: 12.1, 12.2, 12.3_

- [-] 13. Commit, push and smoke check production
  - Stage the files of tasks 11 and 12 and `.kiro/specs/usd-demo-samples/*` by name. Never stage `apps/receipt_checker/samples/own/`. Commit with a clear message and `git push origin main`.
  - Check that `https://kiroween-verification-skeleton-tau.vercel.app/` returns 200 (retry for a few minutes while Vercel deploys).
  - Read `planted_subtotal_plus_tax_equals_total_usd` with `POST /receipt_checker/sample/<name>` and a cookie jar. Do NOT call approve, so nothing is saved to Neon.
  - _Requirements: 13.1, 13.2, 13.3, 13.4_

- [~] 14. Record the final combined demo video (manual/ops task, no code tests)
  - Record `sha256sum` of `~/Videos/kiroween-demo.mp4` and `~/Videos/kiroween-demo-usd.mp4`. Do not touch either file.
  - Check `curl http://127.0.0.1:8130/health`. If the server is not up, stop and report this command for the user: `mkdir -p /tmp/video-final && (set -a; . ./.env; set +a; DATABASE_URL=sqlite:////tmp/video-final/demo.db ENABLED_PACKS=receipt_checker,repo_necromancer PYTHONUNBUFFERED=1 WEB_PORT=8130 nohup .venv/bin/python -m adapters.web > /tmp/video-final/server.log 2>&1 &)`
  - Copy `record-usd.js` and `build-usd.py` from `~/Videos/kiroween-video-src/` to `record-final.js` and `build-final.py`. Set the output to `~/Videos/kiroween-demo-final.mp4` before anything else. Work in `/tmp/video-final`.
  - Scene order: intro, USD planted total (find, fix, approve), a 10 to 15 s IDR moment, the ledger with separate USD and IDR totals, `/erp` audit of the USD record, RepoNecromancer, kiro card, end card. For the IDR moment use the `planted_subtotal_plus_tax_equals_total_idr` replay, or the nota_3 photo read heavily sped up if that is shorter and reliable. Caption it on one line, for example "Rupiah works too…". Keep the caption-bar layout.
  - Verify with `ffprobe` (at most 180 s, 1280x720). View frames of every scene: no errors, no covered content, no overflowing text on `/erp`. Check `/tmp/video-final/server.log`.
  - Stop the port 8130 server (or tell the user to stop it if the agent cannot). Confirm both original sha256 values are unchanged.
  - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7_

## Notes

- Task 4 is manual/ops work with no code tests. Its verification is ffprobe and frame inspection.
- No optional tasks. Run only the targeted tests, not the full suite.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["3"] },
    { "id": 4, "tasks": ["4"] },
    { "id": 5, "tasks": ["5"] },
    { "id": 6, "tasks": ["6"] },
    { "id": 7, "tasks": ["7"] },
    { "id": 8, "tasks": ["8"] },
    { "id": 9, "tasks": ["9"] },
    { "id": 10, "tasks": ["10"] },
    { "id": 11, "tasks": ["11"] },
    { "id": 12, "tasks": ["12"] },
    { "id": 13, "tasks": ["13"] },
    { "id": 14, "tasks": ["14"] }
  ]
}
```
