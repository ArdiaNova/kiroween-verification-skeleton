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

- [-] 3. Commit and push
  - Stage the specific files only (generator, sample files, PNG, README, tests, deletions). Do not stage `apps/receipt_checker/samples/own/`.
  - Commit with a clear message and push to `origin main`.
  - _Requirements: 4.1, 4.2, 4.3_

- [~] 4. Record the USD-led demo video (manual/ops task, no code tests)
  - Create `/tmp/video`. Copy `~/Videos/kiroween-video-src/record.js` and `build.py` there. Save the edited versions as `record-usd.js` and `build-usd.py` in `~/Videos/kiroween-video-src/`.
  - Start the server: `(set -a; . ./.env; set +a; DATABASE_URL=sqlite:////tmp/video/demo.db ENABLED_PACKS=receipt_checker,repo_necromancer PYTHONUNBUFFERED=1 WEB_PORT=8130 nohup .venv/bin/python -m adapters.web > /tmp/video/server.log 2>&1 &)`. Never use Neon.
  - Scene 2: select USD, choose `planted_subtotal_plus_tax_equals_total_usd`, click fix, approve. Keep scene 3 (`samples/own/nota_3.jpg`), scene 4 (`/erp`) and scene 5 (`planted_rounding`).
  - Update captions to `$` amounts and say the ledger keeps separate USD and IDR totals.
  - Tools: Node `/home/nino/.nvm/versions/node/v24.22.2/bin/node`, playwright-core under `/home/nino/.nvm/versions/node/v24.22.2/lib/node_modules/n8n/node_modules/playwright-core`, Chromium `/home/nino/.cache/ms-playwright/chromium-1194/chrome-linux/chrome`, ffmpeg 6.1.1, Noto fonts.
  - Output `~/Videos/kiroween-demo-usd.mp4` (at most 180 s, 1280x720). Do not delete or overwrite `~/Videos/kiroween-demo.mp4`.
  - Verify with `ffprobe` (duration, resolution) and extract a few frames to check scene 2. Then stop the server.
  - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7_

- [~] 5. Final check
  - Confirm `git status` is clean apart from `samples/own/`, the push succeeded, and `kiroween-demo.mp4` is unchanged.
  - _Requirements: 1.1, 4.3, 5.6_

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
    { "id": 5, "tasks": ["5"] }
  ]
}
```
