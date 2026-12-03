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
