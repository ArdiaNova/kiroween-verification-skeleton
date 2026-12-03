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
