# Requirements Document

## Introduction

The receipt_checker demo needs a USD planted sample whose single error is cleared by the one-click fix, and the repository must not contain unlicensed or private receipt images. A USD-led demo video then uses the new sample.

## Glossary

- **Sample_Set**: The files in `apps/receipt_checker/samples/` (`<name>.txt`, `<name>.json`, optional `.history.json`).
- **Generator**: `apps/receipt_checker/samples/generate.py`, which builds the Sample_Set.
- **USD_Sample**: The planted sample `planted_subtotal_plus_tax_equals_total_usd`.
- **Fix_Action**: The `Finding.fix` value shown as a "Use …" button in the web UI.
- **Downloaded_Images**: The untracked files `sample-US-receipt-1.png`, `sample-US-receipt-2png` and `sampe-US-receipt-3.jpg` in `apps/receipt_checker/samples/images/usd/`.
- **Demo_Video**: `~/Videos/kiroween-demo-usd.mp4`.
- **Original_Video**: `~/Videos/kiroween-demo.mp4`.

## Requirements

### Requirement 1: Remove unlicensed images

**User Story:** As a maintainer, I want unlicensed and private images removed, so that the repository holds no content I cannot redistribute.

#### Acceptance Criteria

1. WHEN the Downloaded_Images are untracked according to `git status`, THE Maintainer SHALL delete them from `apps/receipt_checker/samples/images/usd/`.
2. IF any Downloaded_Image is tracked by git, THEN THE Maintainer SHALL stop and report it without deleting.
3. IF `/tmp/video/receipt2.png` exists, THEN THE Maintainer SHALL delete it.

### Requirement 2: USD planted sample

**User Story:** As a demo presenter, I want a USD receipt with a wrong total, so that I can show a one-click fix in USD.

#### Acceptance Criteria

1. THE Generator SHALL produce the USD_Sample as a US restaurant or store receipt in USD, following the pattern of `planted_subtotal_plus_tax_equals_total_idr`.
2. WHEN the verification rules run on the USD_Sample, THE Verifier SHALL return exactly one finding, for rule `subtotal_plus_tax_equals_total`.
3. WHEN the Fix_Action of that finding is applied, THE Verifier SHALL return zero findings for the corrected receipt.
4. WHEN `python -m apps.receipt_checker.samples.generate --check` runs, THE Generator SHALL report the Sample_Set as up to date.

### Requirement 3: USD sample picture

**User Story:** As a tester, I want a picture of the USD_Sample, so that I can upload it in the web UI.

#### Acceptance Criteria

1. THE Image_Renderer SHALL write `planted_subtotal_plus_tax_equals_total_usd.png` to `apps/receipt_checker/samples/images/usd/`.
2. THE images README SHALL list the USD_Sample picture with its expected finding.
3. WHEN the web sample list is built, THE Web_UI SHALL show the USD_Sample under the USD currency.

### Requirement 4: Commit and push

**User Story:** As a maintainer, I want the change committed and pushed without personal photos, so that the demo sample is available on origin.

#### Acceptance Criteria

1. WHEN the targeted tests (`apps/receipt_checker`, `adapters/web`) and `generate --check` pass, THE Maintainer SHALL commit the changes with a descriptive message.
2. THE Maintainer SHALL exclude `apps/receipt_checker/samples/own/` from the commit.
3. WHEN the commit is created, THE Maintainer SHALL push it to `origin main`.

### Requirement 5: USD-led demo video

**User Story:** As a presenter, I want a USD-led demo video, so that I can submit a demo that shows the new sample.

#### Acceptance Criteria

1. THE Recording_Setup SHALL run the server against a temporary SQLite database at `/tmp/video/demo.db`, never against Neon.
2. WHEN scene 2 plays, THE Demo_Video SHALL show currency USD selected, `planted_subtotal_plus_tax_equals_total_usd` chosen, the fix clicked and the receipt approved.
3. THE Demo_Video SHALL keep scene 3 (IDR photo `samples/own/nota_3.jpg`), scene 4 (`/erp` audit) and scene 5 (RepoNecromancer `planted_rounding`).
4. THE Demo_Video SHALL use `$` amounts in captions and state that the ledger keeps separate USD and IDR totals.
5. THE Demo_Video SHALL be at most 180 seconds long at 1280x720.
6. THE Recording_Setup SHALL save the modified scripts as `-usd` variants in `~/Videos/kiroween-video-src/` and SHALL leave the Original_Video unchanged.
7. WHEN recording ends, THE Recording_Setup SHALL stop the server.

### Requirement 6: Fix the CSV round-trip failure

**User Story:** As a maintainer, I want `test_property_14_csv_round_trip` to pass, so that the ERP export is trustworthy and the suite is green.

#### Acceptance Criteria

1. WHEN Hypothesis generates a store name made of long runs of zeros, THE ERP_Parser SHALL return the same rows that the ERP_Exporter wrote.
2. IF the root cause is in the code under `apps/receipt_checker/erp/`, THEN THE Maintainer SHALL fix that code and SHALL NOT narrow the test strategy.
3. IF the test strategy generates input that is not a valid store name, THEN THE Maintainer SHALL narrow the strategy and SHALL document why the input is invalid.
4. WHEN `.venv/bin/pytest apps/receipt_checker adapters/web -q` runs, THE Test_Suite SHALL report zero failures.

### Requirement 7: Captions that leave the UI visible

**User Story:** As a presenter, I want captions that never cover the interface, so that viewers can see what the demo shows.

#### Acceptance Criteria

1. THE Demo_Video SHALL show each caption in at most 2 lines.
2. THE Demo_Video SHALL place each caption in a band that does not overlap the "What was read" panel, the Store field, or the ledger rows.
3. WHEN the ledger frame plays, THE Demo_Video SHALL show the top ledger rows uncovered.

### Requirement 8: Verified re-recording

**User Story:** As a presenter, I want every scene checked in the final video, so that no known problem ships again.

#### Acceptance Criteria

1. WHEN the Demo_Video is rebuilt, THE Recording_Setup SHALL overwrite only `~/Videos/kiroween-demo-usd.mp4`.
2. THE Recording_Setup SHALL use the server on port 8130 with SQLite at `/tmp/video/demo.db`.
3. THE Maintainer SHALL extract and view frames of the intro card, USD scene 2 (before the fix, after the fix, and the approve step), the IDR nota_3 photo scene, the ledger, the `/erp` audit, the RepoNecromancer result, and the end card.
4. IF any extracted frame shows an error, a toast, a failed photo read, or covered content, THEN THE Maintainer SHALL fix the cause and re-record.
5. WHEN verification ends, THE Recording_Setup SHALL stop the server.

### Requirement 9: Commit the fixes

**User Story:** As a maintainer, I want the fixes committed and pushed, so that origin matches the verified state.

#### Acceptance Criteria

1. WHEN the targeted tests pass, THE Maintainer SHALL commit the code fix, the test fix (if any), `tasks.md` and `tasks.meta.json` by naming each file.
2. THE Maintainer SHALL exclude `apps/receipt_checker/samples/own/` from the commit.
3. WHEN the commit is created, THE Maintainer SHALL push it to `origin main`.

### Requirement 10: Restore the IDR demo video

**User Story:** As a presenter, I want the IDR-led video back at `~/Videos/kiroween-demo.mp4`, so that both the IDR and USD demos exist side by side.

#### Acceptance Criteria

1. WHEN the restore starts, THE Maintainer SHALL inspect `build-usd.py`, `record-usd.js`, `/tmp/video/build*.py` and every output-path constant to find how the Original_Video was overwritten, SHALL fix any wrong output path, and SHALL report the cause.
2. THE Recording_Setup SHALL rebuild the Original_Video from the original `record.js` and `build.py`, with scene 2 selecting IDR and `planted_subtotal_plus_tax_equals_total_idr`.
3. THE Recording_Setup SHALL use the caption-bar layout from `build-usd.py` and SHALL save that change into `build.py`.
4. THE Recording_Setup SHALL use the working directory `/tmp/video-idr`, a fresh SQLite database and the server on port 8130, never Neon.
5. THE Maintainer SHALL record the sha256 of the Demo_Video before starting and SHALL confirm at the end that it is unchanged.
6. IF any extracted frame of any scene shows an error or covered content, THEN THE Maintainer SHALL fix the cause and re-record.
7. THE Original_Video SHALL be at most 180 seconds long at 1280x720.
8. WHEN the restore ends, THE Recording_Setup SHALL stop the server.

### Requirement 11: Retry invalid model output

**User Story:** As a user, I want a photo read to survive one bad model answer, so that I do not see a 422 when a second try would succeed.

#### Acceptance Criteria

1. WHEN the model output fails schema validation, THE Extract_Stage SHALL ask the model again, up to the configured number of extra attempts, before it raises StageError.
2. THE Extract_Stage SHALL keep its default of 2 extra attempts, SHALL accept a different count from 0 to 3 from the environment variable `EXTRACT_MAX_RETRIES`, and SHALL carry the field errors in each retry prompt.
3. IF the environment variable is not a whole number from 0 to 3, THEN THE Config SHALL raise a ValueError that names the variable.
4. IF every attempt fails validation, THEN THE Extract_Stage SHALL raise StageError("extract", message) with the attempt count and the field errors.
5. THE Extract_Stage SHALL start no new attempt once 120 s have passed since the read began, so the worst case (120 s plus one full pass over the model chain of about 128 s) stays under the 300 s `maxDuration`.
6. WHEN an answer from the backup model fails validation, THE Fallback_Client SHALL send the retry to the primary model again instead of pinning it to the backup for the cooldown.
7. IF a read fails with a 422 from `POST /{pack}/start`, THEN THE Web_UI SHALL show a plain message and a "Try again" button that repeats the same read.

### Requirement 12: Audit view cells wrap long values

**User Story:** As an ERP user, I want long audit values to stay inside the page, so that I can read the extraction JSON on a phone and on a desktop.

#### Acceptance Criteria

1. THE ERP_Page SHALL wrap or scroll the "Old value" and "New value" cells inside the cell, without widening the page, at a 360 px and a 1280 px viewport.
2. THE ERP_Page SHALL limit the height of those cells and scroll the content inside them when it is longer.
3. THE ERP_Page SHALL keep short columns (time, kind, field) on one line.

### Requirement 13: Deploy and smoke check

**User Story:** As a maintainer, I want tasks 11 and 12 on production, so that the demo site has the fixes.

#### Acceptance Criteria

1. WHEN the targeted tests pass, THE Maintainer SHALL commit tasks 11 and 12 and the spec files by naming each file, and SHALL exclude `apps/receipt_checker/samples/own/`.
2. WHEN the commit is created, THE Maintainer SHALL push it to `origin main`.
3. WHEN the deploy finishes, THE Maintainer SHALL confirm that `https://kiroween-verification-skeleton-tau.vercel.app/` answers 200.
4. THE Maintainer SHALL read one USD sample through `POST /receipt_checker/sample/<name>` and SHALL NOT approve it, so that no record is saved to Neon.

### Requirement 14: Final combined demo video

**User Story:** As a presenter, I want one USD-led video with a short IDR moment, so that I can submit a single demo.

#### Acceptance Criteria

1. WHEN the task starts, THE Recording_Setup SHALL check port 8130, and IF it is not serving, THEN THE Recording_Setup SHALL stop and report the server command to the user.
2. THE Recording_Setup SHALL record the sha256 of `kiroween-demo.mp4` and `kiroween-demo-usd.mp4` first, and SHALL confirm at the end that both are unchanged.
3. THE Final_Video SHALL play in this order: intro, USD planted total scene (find, fix, approve), an IDR moment of 10 to 15 s with a one-line caption, the ledger with separate USD and IDR totals, the `/erp` audit of the USD record, RepoNecromancer, the kiro card, the end card.
4. THE Final_Video SHALL keep the caption-bar layout, be at most 180 s long, and be 1280x720.
5. THE Recording_Setup SHALL save the scripts as `record-final.js` and `build-final.py` in `~/Videos/kiroween-video-src/` and SHALL write only `~/Videos/kiroween-demo-final.mp4`.
6. THE Maintainer SHALL view frames of every scene, check the server log, and fix and re-record if a frame shows an error, covered content, or text overflowing on `/erp`.
7. WHEN verification ends, THE Recording_Setup SHALL stop the server on port 8130.
