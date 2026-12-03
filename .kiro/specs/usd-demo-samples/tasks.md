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

- [-] 9. Commit and push the fixes
  - Stage specific files only: the ERP code fix, any test change, `.kiro/specs/usd-demo-samples/tasks.md` and `tasks.meta.json`. Do not stage `apps/receipt_checker/samples/own/`.
  - Commit with a clear message and push to `origin main`.
  - _Requirements: 9.1, 9.2, 9.3_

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
    { "id": 9, "tasks": ["9"] }
  ]
}
```
