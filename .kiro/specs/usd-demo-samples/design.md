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
## Extended Final Video (Task 15)
Edit `record-final.js` and `build-final.py` in place and point their working dir to `/tmp/video-final2`. The output constant stays `kiroween-demo-final.mp4`. The server on port 8130 is already running (SQLite at `/tmp/video-final2/demo.db`, log at `/tmp/video-final2/server.log`), so the task only probes `/health` and never sources `.env`. The new photo scene uploads `clean_usd.png` with currency USD, waits for the review, and retries up to 3 times if an error notice appears. The build cuts or speeds up the model wait so the scene lasts about 30 s and shows the image beside "What was read" and the findings. The IDR replay is trimmed to about 15 s. The ledger scene holds on the separate USD and IDR totals and the CSV export button. RepoNecromancer and the Kiro card get the time the 2:45 to 2:55 target frees up. Captions stay at most 2 lines in the caption bar. This is an ops task verified by `ffprobe`, frame inspection and the server log, with no code tests.

## Voice-over Script (Task 16)

The video is silent with burned-in captions. Slot times come from `build-final.py`: cards are intro 6 s, problem 7 s, kiro 13 s, end 8 s, so the body starts at 13 s. A body caption from marker `a` to marker `b` runs from `13 + out(a)` to `13 + out(b)` in the final video, with `out()` reproduced from `/tmp/video-final2/markers.json` (or imported from `build-final.py` without calling its render). The kiro card starts at 13 + 133.63 = 146.63 s and the end card at 159.63 s. Card slots are 0.0 to 6.0, 6.0 to 13.0, 146.6 to 159.6 and 159.6 to 167.5.

A small helper (one-off, kept in `~/Videos/kiroween-video-src/`, for example `voiceover-slots.py`) writes `voiceover-slots.json` as a list of `{id, start, end, length, caption, narration, filename}` with times rounded to 1 decimal, then the markdown table is written from it. Adjacent slots under about 3 s are merged, keeping the first start and the last end. Narration is checked at 2.5 words per second against `length`, with amounts spoken ("thirty-three dollars twenty-one", "Rupiah"). Filenames use `f"{start:05.1f}_{id}"`, so `017.0_03-usd-flagged` with any of `.wav/.mp3/.m4a/.ogg`.

## Voice Mix (Task 17)

`mix-voice.py` (standard library plus ffmpeg/ffprobe) takes `--voice-dir` (default `~/Videos/kiroween-voice`), `--video` (default `~/Videos/kiroween-demo-final.mp4`) and `--out` (default `~/Videos/kiroween-demo-final-voice.mp4`). Steps:

1. List audio files, fail if none. Parse `^(\d+(?:\.\d+)?)_` from each name, fail naming the file if missing. Sort by start.
2. Probe each clip length. Warn if it is longer than the slot whose `filename` stem matches in `voiceover-slots.json`, or if `start + length` passes the next start.
3. Build one ffmpeg call: each input `[i:a]adelay=<ms>:all=1`, then `amix=inputs=N:normalize=0:duration=longest`, `loudnorm=I=-16:TP=-1.5:LRA=11`, `apad` and `-shortest` against the video so the length stays unchanged, `-map 0:v -c:v copy -c:a aac -b:a 192k`.
4. Refuse an `--out` whose resolved path is one of the three protected videos or equals `--video`.
5. ffprobe the output: an audio stream exists, duration within 0.1 s of the input, at most 180 s. Exit non-zero otherwise.

Dry run: generate 2 to 3 clips in `/tmp/voice-dry/` (espeak if installed, else `ffmpeg -f lavfi -i sine`), named like `006.0_02-problem.wav`, including one that overruns its slot to see the warning. Run with `--voice-dir /tmp/voice-dry --out /tmp/voice-dry-out.mp4`, check the result, and delete both. The real mix runs with the defaults once the user fills the Voice_Folder. Both tasks are ops tasks verified with ffprobe, with no code tests.

## Stretched Video for Fixed Clips (Task 18)

The 23 clips in `~/Videos/kiroween-voice/` are fixed. Four overrun badly (intro 10.66 s in 6.0, problem 10.61 s in 7.0, home 6.82 s in 4.0, usd-flagged 12.46 s in 8.7) and two slightly (06 6.84 s in 6.4, 09 3.98 s in 3.9). Instead of re-recording, `build-final-voice.py` (a copy of `build-final.py`) stretches the video. Each slot gets `need = max(slot, clip + 0.4)`. The intro and problem cards take `need` directly. Body slots get `hold = need - slot` as a freeze of the last frame of their interval (`tpad=stop_mode=clone:stop_duration=<hold>` on that segment, or trim plus `loop` of one frame), with the caption drawn over the whole stretched interval. The hold for usd-flagged sits at the end of the review→fix interval. `out()` gains the cumulative hold offset so every later caption and card shifts by the same amount. The build writes `voiceover-slots-stretched.json` with the old ids and filenames and the new `start`/`end`.

`mix-voice.py --slots <json>` matches each clip stem to a slot `id` or `filename` stem and uses that `start`; without `--slots` it keeps the filename-prefix rule. The added time is about 13 s on top of about 167.5 s, so the result should land near 180 s. If the planned length exceeds 179.5 s, trim holds to `clip / 1.15 + 0.4` on the longest clips and apply `atempo` (at most 1.15) to those clips inside the filter graph, never to the files. Verification is ffprobe, silencedetect onsets, frame views at each hold, and the sha256 of the three protected videos. No code tests.
