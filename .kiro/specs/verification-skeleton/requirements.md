# Requirements: Verification Skeleton ("Extract, Verify, Approve")

Target path in the repo: `.kiro/specs/verification-skeleton/requirements.md`

## Introduction

A lean, reusable Python skeleton that turns unstructured input into structured claims, checks those claims against domain rules, and lets a human review, edit, and approve the result before anything is saved.

Two distinct apps are built on the same core to show its versatility:

1. **Receipt Checker**: reads receipt photos or text, flags totals that do not add up, duplicates, and odd prices.
2. **RepoNecromancer**: reads a Python function and its description, extracts behavioral claims, and uses property-based testing to find inputs that break them.

Core idea: an AI model may extract or suggest, but a deterministic rule or test decides whether a claim holds, and a human decides what gets saved.

## Glossary

- **Core**: the shared skeleton in `/core`. It knows nothing about receipts or code.
- **Domain Pack**: the small set of files that adapts the Core to one domain (schema, extraction prompt, rules, theme).
- **Claim**: one structured statement extracted from the input (for example, "total is 150000").
- **Finding**: the result of one rule or test applied to a claim, with severity and evidence.
- **Record**: an approved set of claims plus its findings, stored in the database.
- **Adapter**: an entry point that gets input into the Core (web page, Telegram bot).

## Requirement 1: Three-stage pipeline

**User story:** As a developer, I want one fixed pipeline, so that a new domain only needs a Domain Pack.

1. WHEN input is submitted, THE Core SHALL run the stages in order: extract, verify, approve.
2. THE Core SHALL NOT contain receipt-specific or code-specific logic.
3. WHEN a stage fails, THE Core SHALL stop the pipeline and return a clear error that names the stage.
4. THE Core SHALL keep its total size small enough that a reader can understand its structure in a few minutes.

## Requirement 2: Domain Pack interface

**User story:** As a developer, I want to add a domain by filling a fixed template, so that adding an app is fast.

1. THE Core SHALL define a Domain Pack interface containing: a Pydantic schema for claims, an extraction prompt, a list of verification rules, and theme tokens.
2. WHEN a Domain Pack is registered, THE Core SHALL validate that all four parts are present.
3. WHEN a Domain Pack is missing a part, THE Core SHALL refuse to load it and name the missing part.
4. THE repo SHALL include a template Domain Pack that is used by both apps' packs as a starting point.

## Requirement 3: Extraction with enforced schema

**User story:** As a user, I want the extracted data to always have the same shape, so that I can trust and reuse it.

1. WHEN the model returns a result, THE Core SHALL validate it against the Domain Pack schema.
2. IF validation fails, THEN THE Core SHALL retry at most twice, and then report the failure to the user without saving anything.
3. THE Core SHALL accept text input and image input.
4. WHERE voice input is enabled, THE Core SHALL transcribe the audio and treat the transcript as text input.
5. THE Core SHALL record which model and prompt version produced each extraction.

## Requirement 4: Deterministic verification

**User story:** As a user, I want problems flagged by rules, not by the model's opinion.

1. THE Core SHALL run every rule of the Domain Pack on the extracted claims.
2. THE Core SHALL express each rule as a pure function that returns zero or more Findings.
3. EACH Finding SHALL contain a severity (info, warning, error), a message, and the evidence that triggered it.
4. THE Core SHALL NOT use a model to decide whether a rule passes.
5. THE rules of each Domain Pack SHALL have property-based tests (Hypothesis) in addition to example tests.

## Requirement 5: Human review and approval

**User story:** As a user, I want to read and correct the result before it is saved.

1. WHEN verification finishes, THE Core SHALL present the claims and Findings for review.
2. WHEN the user edits a value, THE Core SHALL re-run verification on the edited claims.
3. WHEN the user approves, THE Core SHALL save the Record.
4. WHEN the user rejects, THE Core SHALL discard the pending result and save nothing.
5. THE Core SHALL NOT save any Record without explicit approval.
6. WHEN a Record is saved, THE Core SHALL also save an audit trail of the original extraction and each user edit.

## Requirement 6: Storage

**User story:** As a developer, I want approved data stored in a form that is ready to process further.

1. THE Core SHALL store Records through a storage interface.
2. THE default implementation SHALL use SQLite so that the project runs without extra services.
3. WHERE a PostgreSQL connection string is configured, THE Core SHALL use PostgreSQL instead.
4. THE Core SHALL store money amounts as exact decimals, not floating-point numbers.

## Requirement 7: Adapters

**User story:** As a user, I want to use the apps from my phone.

1. THE Web adapter SHALL provide a mobile-first page where the user can take or choose a photo, enter text, review, edit, and approve.
2. THE Telegram adapter SHALL accept photos and text, return the extracted result, and offer approve and edit actions.
3. BOTH adapters SHALL call the same Core functions and SHALL NOT duplicate pipeline logic.
4. THE project SHALL NOT require WhatsApp or any account that judges cannot easily create.

## Requirement 8: Theme layer

**User story:** As a judge, I want a polished, memorable interface that fits the Halloween theme without hurting usability.

1. THE Core SHALL load theme tokens (colors, fonts, mascot states) from one file per app.
2. THE theme SHALL be switchable, with a plain, professional default and a Halloween mode.
3. THE mascot SHALL be an original character and SHALL NOT copy the Kiro mascot or any other third-party trademark.
4. THE mascot SHALL have at least three states: idle, success (all rules passed), and alert (findings found).
5. WHEN a Finding of severity error is shown, THE interface SHALL mark it with color and an icon so it is recognizable without relying on the theme.

## Requirement 9: App 1, Receipt Checker

**User story:** As a small business owner, I want a receipt turned into clean data, with mistakes flagged before I save it.

1. WHEN a receipt photo or text is submitted, THE app SHALL extract store name, currency, date, line items (name, quantity, unit price, line total), subtotal, tax, other charges (service charge, discounts, and rounding), and total.
2. THE app SHALL support the currencies IDR and USD. The default is USD when a receipt shows no currency. WHEN a receipt shows any other currency, THE app SHALL reject the extraction with a clear error and SHALL NOT convert or relabel the amounts. THE rules SHALL round every amount to the minor unit of the receipt's currency (IDR: 0 decimals, USD: 2 decimals) before comparing, and SHALL NOT compare records of different currencies in the duplicate and unusual-price checks.
3. THE app SHALL provide these rules: sum of line totals equals the subtotal, subtotal plus tax plus other charges (service charge, discounts, rounding) equals the total, quantity times unit price equals the line total, possible duplicate receipt, unusual price compared to the same item in earlier Records, and implausible date.
4. THE app SHALL provide a "Try with a sample receipt" button that needs no upload.
5. THE sample data SHALL consist of synthetic receipts with planted errors, a small set of photos from the open CORD dataset (credited under its CC BY 4.0 license), and the author's own receipts with private details hidden.
6. THE repo SHALL NOT contain any real customer's receipts.

## Requirement 10: App 2, RepoNecromancer

**User story:** As a developer, I want to know whether AI-written code really does what its description claims.

1. WHEN a Python function and its description are submitted, THE app SHALL extract behavioral claims (for example, "never returns a negative value").
2. THE app SHALL generate Hypothesis property tests from the claims.
3. THE app SHALL run the generated tests in an isolated environment with a time limit and no network access.
4. WHEN a test fails, THE app SHALL show the smallest counterexample that breaks the claim.
5. THE app SHALL support Python only and one function or module per run.
6. THE repo SHALL include two or three sample functions with planted bugs, such as rounding of money, timezone handling, and empty or extreme input.
7. THE app SHALL NOT execute code from uploaded repositories outside the isolated environment, and SHALL NOT claim to prove that code is correct.

## Requirement 11: Demo safety and cost

1. THE apps SHALL limit the number of requests per visitor and per day.
2. THE apps SHALL read secrets only from environment variables, and no secret SHALL be committed.
3. THE apps SHALL stay available and free to test until the end of the judging period (January 29, 2027).

## Requirement 12: Repository and Kiro evidence

**User story:** As a judge, I want to verify quickly that the project is a real skeleton built with Kiro.

1. THE repo SHALL contain `/core`, `/apps/receipt_checker`, and `/apps/repo_necromancer` as separate folders, and the two apps SHALL import the Core instead of copying it.
2. THE repo SHALL contain the `/.kiro` directory at the root, with specs, steering, and hooks, and SHALL NOT list it in `.gitignore`.
3. THE steering docs SHALL describe the code style, the schema rules, and the rules for money and time handling, so Kiro writes consistent code.
4. THE hooks SHALL run the test suite, including the property-based tests, when Python files are saved.
5. WHERE an MCP server for the database is available, THE project SHALL use it so Kiro understands the database schema while building.
6. THE repo SHALL include an open source license file, a README with setup instructions, and credits for third-party data.
7. THE README SHALL explain how to add a third Domain Pack.
8. ALL submission text, the UI, and the README SHALL be in English.

## Out of scope

- WhatsApp integration (mentioned only as evidence that the earlier prototype has real users)
- Automatic code fixes in RepoNecromancer
- Languages other than Python
- Running arbitrary uploaded repositories
- Medical or other regulated domains
- Payments, accounts, and multi-user permissions
- Currencies other than IDR and USD, and currency conversion
