# Implementation Plan: Verification Skeleton

All tests are required. Every rule has an example test and a Hypothesis property test. Hooks, steering files, MCP setup, and deployment are handled manually and have no tasks here.

## Group 1: Project setup

- [ ] 1. Set up the project skeleton
  - Goal: a runnable, empty Python project with the folder layout from design.md.
  - Files: `pyproject.toml` (Python 3.11+, pydantic, sqlalchemy, fastapi, python-telegram-bot, pytest, hypothesis; a `[tool.pytest.ini_options]` section with `pythonpath = ["."]` and `testpaths`), the folder skeleton with empty `__init__.py` files in `apps/`, `apps/receipt_checker/`, `apps/repo_necromancer/`, `packs/`, `packs/_template/`, `adapters/`, `adapters/web/`, `adapters/telegram/`, `core/`, `core/storage/`, and in each `tests/` folder (`tests/`, `apps/receipt_checker/tests/`, `apps/repo_necromancer/tests/`), `LICENSE` (MIT), `.gitignore` (must NOT list `.kiro`), `README.md` stub, `CREDITS.md` stub.
  - Requirements: 12.1, 12.2, 12.6
  - Done when: `pytest` runs with zero tests and exits cleanly, and `git check-ignore .kiro` prints nothing.

## Group 2: Core models and packs

- [ ] 2. Implement core models and errors
  - Goal: the shared data types and error types.
  - Files: `core/models.py` (Severity, Finding, Claim base, Extraction, Review, AuditEntry, Record, RuleContext with `now` and `history`, ThemeTokens), `core/errors.py` (StageError, PackError), `tests/test_models.py`.
  - Requirements: 4.2, 4.3, 5.6, 6.4, 1.3
  - Done when: tests cover Finding fields, Decimal money round-trip through JSON as strings, `owner` on Review and Record, and StageError carrying its stage name.

- [ ] 3. Implement Domain Pack registration and the template pack
  - Goal: load a pack only if all four parts are present.
  - Files: `core/pack.py` (DomainPack, `register()`, `get()`), `packs/_template/` (schema, prompt, rules, theme placeholders, comments), `tests/test_pack.py`.
  - Requirements: 1.2, 2.1, 2.2, 2.3, 2.4
  - Done when: tests show each missing part raises `PackError("missing part: <name>")`, a complete pack registers, and the template pack registers.

## Group 3: Storage and limits

- [ ] 4. Implement storage, reviews table, and audit entries
  - Goal: persist approved Records and pending Reviews, scoped by owner.
  - Files: `core/storage/base.py` (Storage protocol), `core/storage/sqlalchemy_store.py` (tables `records`, `audit_entries`, `reviews` with expiry time; SQLite default, PostgreSQL when `DATABASE_URL` is set; Decimal stored exactly), `core/session.py` (create, get, update, delete, expire pending reviews; ids from `secrets.token_urlsafe(16)`), `tests/test_storage.py`, `tests/test_session.py`.
  - Requirements: 5.5, 5.6, 6.1, 6.2, 6.3, 6.4
  - Done when: tests on in-memory SQLite show a saved Record keeps its audit entries, `list(pack, owner, limit)` never returns another owner's Records, expired reviews are not returned, and a Decimal survives a round trip unchanged.

- [ ] 5. Implement rate limiting
  - Goal: cap requests per visitor and per day, counted in the database.
  - Files: `core/limits.py` (reads `RATE_LIMIT_PER_VISITOR`, `RATE_LIMIT_PER_DAY`; raises `StageError` or a dedicated limit error), a `request_log` table in the SQLAlchemy store, `tests/test_limits.py`.
  - Requirements: 11.1, 11.2
  - Done when: tests show the request after the limit is rejected, limits reset on a new day (injected clock), and limits are per visitor.

## Group 4: LLM and extraction

- [ ] 6. Define the LLMClient protocol and a fake client
  - Goal: a swappable model interface and a deterministic test double.
  - Files: `core/llm.py` (LLMClient protocol with `model` and `complete()`), `tests/fakes.py` (FakeLLMClient that returns queued responses and records calls), `tests/test_fake_llm.py`.
  - Requirements: 3.1, 3.5
  - Done when: the fake returns queued outputs in order and exposes its `model` name.

- [ ] 7. Implement extraction with schema validation and retries
  - Goal: turn input into validated claims, with at most two retries.
  - Files: `core/extract.py` (builds the JSON schema from `pack.schema`, calls the client with text or image, validates, retries up to 2 times, records model and prompt_version on the Extraction), `tests/test_extract.py`.
  - Requirements: 3.1, 3.2, 3.3, 3.5, 1.3
  - Done when: tests with the fake client show valid output passes, invalid output is retried at most twice and then raises `StageError("extract")`, no repair of bad output happens, nothing is saved on failure, and image input is passed through.

- [ ] 8. Create the real LLM provider implementation (blocked: provider not chosen, do not start)
  - Goal: one vision-capable provider behind `LLMClient`.
  - Files: `core/llm.py` (provider class reading `LLM_API_KEY` and `LLM_MODEL`), `tests/test_llm_provider.py` (mocked HTTP only).
  - Requirements: 3.3, 11.2
  - Done when: the provider is chosen by the user and tests with a mocked HTTP layer pass. Until then this task stays unchecked and must not be started.

## Group 5: Verify stage and pipeline

- [ ] 9. Implement the verify stage and pipeline functions
  - Goal: the four functions adapters call, with ownership checks. `start()` accepts an optional `hint`, a short fixed line that goes into the extraction prompt and is not stored.
  - Files: `core/verify.py` (runs every rule with a RuleContext, then `post_verify` if present, and concatenates Findings), `core/pipeline.py` (`start`, `edit`, `approve`, `reject`, each taking `visitor_id`; `start` checks the rate limit, extracts, verifies, stores a pending Review with an owner; `edit` writes an AuditEntry and re-verifies; `approve` writes the Record and audit trail in one transaction; `reject` deletes the pending Review), `tests/test_verify.py`, `tests/test_pipeline.py`.
  - Requirements: 1.1, 1.3, 4.1, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 6.1
  - Done when: tests with a fake client and a toy pack show stages run in order, a failing stage names itself in `StageError`, edit re-runs rules, reject saves nothing, nothing is saved without approve, history passed to rules contains only the same owner's Records, and a different `visitor_id` raises `StageError` on edit, approve, and reject.

- [ ] 10. Checkpoint: run all tests
  - Goal: confirm the Core is stable before building apps.
  - Files: none, unless fixes are needed.
  - Requirements: 1.4, 12.1
  - Done when: `pytest` passes and `core/` contains no receipt-specific or code-specific names (checked by a grep test in `tests/test_core_generic.py`).

## Group 6: Receipt Checker

- [ ] 11. Create the Receipt Checker schema, prompt, and pack
  - Goal: the receipt Domain Pack, without rules yet beyond an empty list.
  - Files: `apps/receipt_checker/schema.py` (store, currency, date, items[name, quantity, unit_price, line_total], subtotal, tax, other_charges, total; Decimal money; tz-aware date; `extra="forbid"`; field descriptions), `apps/receipt_checker/prompt.md`, `apps/receipt_checker/pack.py` (starts from the template), `tests/test_schema.py`.
  - Requirements: 2.4, 9.1, 9.2, 3.1
  - Done when: the pack registers, a valid sample validates, unknown fields, float money, naive dates, and a currency other than IDR or USD are rejected, and a missing currency defaults to USD.

- [ ] 12. Implement Receipt Checker rules and tests
  - Goal: the six deterministic rules.
  - Files: `apps/receipt_checker/rules.py` (`line_sum_matches_subtotal`, `subtotal_plus_tax_equals_total` (includes `other_charges`), `qty_times_price_equals_line`, `possible_duplicate`, `unusual_price`, `implausible_date`; pure; use `ctx.now` and `ctx.history`; amounts rounded to the currency's minor unit; Findings include evidence and currency), `apps/receipt_checker/tests/test_rules.py` (example tests and one Hypothesis property test per rule).
  - Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 9.2, 9.3
  - Done when: every rule has an example test and a Hypothesis test, all pass, no rule calls `datetime.now()` or does I/O, and rules never mix currencies in history checks.

- [ ] 13. Create the sample generator and sample data
  - Goal: safe sample receipts for the demo button and for tests.
  - Files: `apps/receipt_checker/samples/generate.py` (synthetic receipts with planted errors, one per rule; sample receipts must include both IDR and USD examples, and at least one planted error in each currency; samples include a service-charge case and a discount case), `apps/receipt_checker/samples/` (generated JSON or text samples, a placeholder folder `cord/` with a few CORD photos and a `README`, a folder `own/` for redacted own receipts), `apps/receipt_checker/tests/test_samples.py`.
  - Requirements: 9.4, 9.5, 9.6
  - Done when: running the script reproduces the samples, each planted error triggers its matching rule in a test, and no real customer receipts exist in the repo.

## Group 7: Web adapter

- [ ] 14. Implement the web API routes
  - Goal: HTTP access to the four pipeline functions. `start()` accepts an optional hint, and the web page sends a fixed currency hint from the IDR/USD buttons.
  - Files: `adapters/web/app.py` (`POST /{pack}/start`, `POST /review/{id}/edit`, `/approve`, `/reject`; `visitor_id` from client IP; a sample endpoint that calls `start` with bundled sample data; error mapping that names the stage), `adapters/web/tests/test_routes.py` (FastAPI TestClient with the fake LLM client).
  - Requirements: 7.3, 7.4, 1.3, 11.1
  - Done when: tests show the full start, edit, approve flow works, another visitor gets an error on a review id, and routes contain no pipeline logic.

- [ ] 15. Build the mobile-first web page
  - Goal: a usable page for photo or text input, review, edit, approve.
  - Files: `adapters/web/static/index.html`, `adapters/web/static/app.js`, `adapters/web/static/style.css` (CSS variables for theme tokens, plain default), `adapters/web/tests/test_page.py`.
  - Requirements: 7.1, 9.4, 5.1, 5.2, 5.3, 5.4
  - Done when: the page is served, contains a photo input, a text input, edit fields, approve and reject buttons, and a "Try with a sample receipt" button, and a test confirms those elements exist.

## Group 8: Theme layer

- [ ] 16. Implement the theme layer, mascot, and error icon
  - Goal: switchable plain and Halloween themes with an original mascot.
  - Files: `core/theme.py` (loads `theme.json`, validates ThemeTokens, mode switch), `apps/receipt_checker/theme.json` (plain and halloween colors and fonts, mascot paths for idle, success, alert), original mascot SVGs in `adapters/web/static/mascot/` (three states), a fixed error icon and red color in `style.css` that theme tokens cannot override, theme toggle in the page, `tests/test_theme.py`.
  - Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
  - Done when: tests show both modes load, a theme missing a mascot state is rejected, mascot state is `alert` with any Finding, `success` with none, `idle` before a result, and error Findings render with the fixed icon in both modes.

- [ ] 17. Checkpoint: run all tests
  - Goal: confirm Core, Receipt Checker, web adapter, and theme work together.
  - Files: none, unless fixes are needed.
  - Requirements: 1.1, 7.3, 9.1, 9.3
  - Done when: `pytest` passes, and a test runs the receipt sample through the web routes and gets the expected Findings.

## Group 9: RepoNecromancer

- [ ] 18. Create the RepoNecromancer schema, prompt, structural rules, and pack
  - Goal: the code-claims Domain Pack.
  - Files: `apps/repo_necromancer/schema.py` (`source`, `description`, `claims[]` with `id`, `statement`, `kind` limited to a fixed enum such as non_negative, idempotent, bounded, round_trip, and `params`), `apps/repo_necromancer/prompt.md`, `apps/repo_necromancer/rules.py` (pure structural rules: unsupported kind, empty claim list, missing params for a kind), `apps/repo_necromancer/theme.json`, `apps/repo_necromancer/pack.py`, `apps/repo_necromancer/tests/test_rules.py` (example and Hypothesis tests per rule).
  - Requirements: 10.1, 10.5, 4.5, 2.4, 8.1
  - Done when: the pack registers, each structural rule has example and Hypothesis tests, and unsupported claim kinds are rejected by the schema or flagged by a rule.

- [ ] 19. Implement fixed Hypothesis test templates per claim kind
  - Goal: turn each claim into a Hypothesis test from a template, with no model-written test code.
  - Files: `apps/repo_necromancer/testgen.py` (one template per kind, filled only with validated `params`; output is a test module string), `apps/repo_necromancer/tests/test_testgen.py`.
  - Requirements: 10.2, 4.4
  - Done when: tests show every kind produces a module that compiles, parameters are validated before use, and injected code in `params` or `statement` never appears as code in the output.

- [ ] 20. Implement the Docker sandbox
  - Goal: run generated tests in isolation, with the free-form switch.
  - Files: `apps/repo_necromancer/sandbox.py` (Docker run with no network, CPU, memory, and wall-time limits, read-only filesystem, temp working dir, output size cap; reads `ALLOW_FREEFORM_CODE`, default false; when false only bundled sample functions run; when true and Docker is unavailable, free-form code is refused; no subprocess fallback; parses the Hypothesis result and shrunk counterexample), `apps/repo_necromancer/tests/test_sandbox.py`.
  - Requirements: 10.3, 10.4, 10.7
  - Done when: tests that need Docker are skipped when Docker is unavailable (`pytest.mark.skipif`), and non-Docker tests show free-form code is refused when the flag is false, refused when Docker is missing, and the docker command includes the network, memory, CPU, read-only, and timeout options.

- [ ] 21. Add sample functions, post_verify, and app tests
  - Goal: connect the sandbox results to Findings and ship demo samples.
  - Files: `apps/repo_necromancer/samples/` (two or three functions with planted bugs: money rounding, timezone handling, empty or extreme input, each with a description), `apps/repo_necromancer/pack.py` (`post_verify` that calls testgen and sandbox and returns Findings with the shrunk counterexample as evidence; passing tests report "no counterexample found in N examples"), `apps/repo_necromancer/tests/test_post_verify.py` (sandbox mocked), `apps/repo_necromancer/tests/test_samples_docker.py` (skipped without Docker).
  - Requirements: 10.1, 10.4, 10.5, 10.6, 10.7, 4.4
  - Done when: tests with a mocked sandbox show failing results become error Findings with a counterexample, passing results never use the word "proved", the samples run through the pipeline with the fake client and mocked sandbox, and Docker tests are skipped when Docker is unavailable.

## Group 10: Telegram adapter

- [ ] 22. Implement the Telegram adapter
  - Goal: the same pipeline from a Telegram bot.
  - Files: `adapters/telegram/bot.py` (long polling; photo and text handlers call `start`; inline buttons for approve, edit via `field=value` reply, reject; `visitor_id` is the chat id; reads `TELEGRAM_TOKEN`), `adapters/telegram/tests/test_bot.py` (handlers tested with fake updates and the fake LLM client).
  - Requirements: 7.2, 7.3, 7.4, 11.2
  - Done when: tests show photo and text produce a result message with buttons, approve saves a Record, reject saves nothing, and the module has no pipeline logic.

## Group 11: Final

- [ ] 23. Write documentation and credits, and check the license
  - Goal: a repo a judge can set up and extend.
  - Files: `README.md` (what it is, setup, env vars, how to run both apps and both adapters, how to run tests, "How to add a third Domain Pack", a "Supported currencies" section saying IDR and USD are supported, the default is USD, and other currencies are rejected, note that the public demo runs bundled samples only), `CREDITS.md` (CORD dataset, CC BY 4.0, with link, authors, and a statement of changes), `LICENSE` check, `tests/test_repo_hygiene.py`.
  - Requirements: 12.6, 12.7, 12.8, 9.2, 9.5, 9.6, 11.2
  - Done when: the hygiene test confirms `LICENSE` exists and is MIT, `.gitignore` does not list `.kiro`, `CREDITS.md` mentions CORD and CC BY 4.0, README has the "add a third Domain Pack" section, `tests/test_repo_hygiene.py` checks that the README contains the "Supported currencies" section, and no file in the repo matches common secret patterns.

- [ ] 24. Final checkpoint: run all tests
  - Goal: confirm the whole project is consistent.
  - Files: none, unless fixes are needed.
  - Requirements: 1.4, 12.1, 12.8
  - Done when: `pytest` passes (Docker tests may be skipped), both apps import `core` without copying it, and a fresh clone follows the README setup to a running web adapter.

## Stretch

- [ ] 25. (Optional) Add audio transcription
  - Goal: voice input treated as text after transcription, off by default.
  - Files: `core/transcribe.py` (transcriber protocol and a provider-agnostic wrapper, enabled by a config flag), `core/pipeline.py` (call transcribe when `audio` is given and the flag is on), `tests/test_transcribe.py` (fake transcriber).
  - Requirements: 3.4
  - Done when: with the flag on, audio becomes text through the fake transcriber and the normal pipeline runs, and with the flag off, audio input is rejected with a clear error.

## Assumptions

- Requirements 12.2 to 12.5 (the `.kiro` directory contents, steering, hooks, MCP) and 11.3 (availability until January 29, 2027) are handled manually and have no tasks. Task 1 only makes sure `.kiro` is not ignored.
- The original mascot (task 16) is drawn as simple SVGs, not generated with a third-party asset.
- Pending reviews and request counts live in the same database as Records, so SQLAlchemy tables for `reviews` and `request_log` are created by the store.
- The web page is plain HTML, CSS, and JavaScript without a build step. Page tests check served content, not browser behavior.
- CORD photos are added manually by the author with attribution. Task 13 creates the folder and notes only.
- `RuleContext.now` is already in design.md and is set by Core from an injectable clock, so tests can fix the time.
- Receipt currency is IDR or USD, default USD; the minor unit comes from the currency.
- Task 8 stays unchecked until the user chooses a provider. Tasks that need a real model use the fake client.
- Task 25 is outside the 24 required tasks and can be skipped.
