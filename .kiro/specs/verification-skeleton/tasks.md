# Implementation Plan: Verification Skeleton

## Overview

All tests are required. Every rule has an example test and a Hypothesis property test. Hooks, steering files, MCP setup, and deployment are handled manually and have no tasks here.

## Tasks

### Group 1: Project setup

- [x] 1. Set up the project skeleton
  - Goal: a runnable, empty Python project with the folder layout from design.md.
  - Files: `pyproject.toml` (Python 3.11+, pydantic, sqlalchemy, fastapi, python-telegram-bot, pytest, hypothesis; a `[tool.pytest.ini_options]` section with `pythonpath = ["."]` and `testpaths`), the folder skeleton with empty `__init__.py` files in `apps/`, `apps/receipt_checker/`, `apps/repo_necromancer/`, `packs/`, `packs/_template/`, `adapters/`, `adapters/web/`, `adapters/telegram/`, `core/`, `core/storage/`, and in each `tests/` folder (`tests/`, `apps/receipt_checker/tests/`, `apps/repo_necromancer/tests/`), `LICENSE` (MIT), `.gitignore` (must NOT list `.kiro`), `README.md` stub, `CREDITS.md` stub.
  - Requirements: 12.1, 12.2, 12.6
  - Done when: `pytest` runs with zero tests and exits cleanly, and `git check-ignore .kiro` prints nothing.

### Group 2: Core models and packs

- [x] 2. Implement core models and errors
  - Goal: the shared data types and error types.
  - Files: `core/models.py` (Severity, Finding, Claim base, Extraction, Review, AuditEntry, Record, RuleContext with `now` and `history`, ThemeTokens), `core/errors.py` (StageError, PackError), `tests/test_models.py`.
  - Requirements: 4.2, 4.3, 5.6, 6.4, 1.3
  - Done when: tests cover Finding fields, Decimal money round-trip through JSON as strings, `owner` on Review and Record, and StageError carrying its stage name.

- [x] 3. Implement Domain Pack registration and the template pack
  - Goal: load a pack only if all four parts are present.
  - Files: `core/pack.py` (DomainPack, `register()`, `get()`), `packs/_template/` (schema, prompt, rules, theme placeholders, comments), `tests/test_pack.py`.
  - Requirements: 1.2, 2.1, 2.2, 2.3, 2.4
  - Done when: tests show each missing part raises `PackError("missing part: <name>")`, a complete pack registers, and the template pack registers.

### Group 3: Storage and limits

- [x] 4. Implement storage, reviews table, and audit entries
  - Goal: persist approved Records and pending Reviews, scoped by owner.
  - Files: `core/storage/base.py` (Storage protocol), `core/storage/sqlalchemy_store.py` (tables `records`, `audit_entries`, `reviews` with expiry time; SQLite default, PostgreSQL when `DATABASE_URL` is set; Decimal stored exactly), `core/session.py` (create, get, update, delete, expire pending reviews; ids from `secrets.token_urlsafe(16)`), `tests/test_storage.py`, `tests/test_session.py`.
  - Requirements: 5.5, 5.6, 6.1, 6.2, 6.3, 6.4
  - Done when: tests on in-memory SQLite show a saved Record keeps its audit entries, `list(pack, owner, limit)` never returns another owner's Records, expired reviews are not returned, and a Decimal survives a round trip unchanged.

- [x] 5. Implement rate limiting
  - Goal: cap requests per visitor and per day, counted in the database.
  - Files: `core/limits.py` (reads `RATE_LIMIT_PER_VISITOR`, `RATE_LIMIT_PER_DAY`; raises `StageError` or a dedicated limit error), a `request_log` table in the SQLAlchemy store, `tests/test_limits.py`.
  - Requirements: 11.1, 11.2
  - Done when: tests show the request after the limit is rejected, limits reset on a new day (injected clock), and limits are per visitor.

### Group 4: LLM and extraction

- [x] 6. Define the LLMClient protocol and a fake client
  - Goal: a swappable model interface and a deterministic test double.
  - Files: `core/llm.py` (LLMClient protocol with `model` and `complete()`), `tests/fakes.py` (FakeLLMClient that returns queued responses and records calls), `tests/test_fake_llm.py`.
  - Requirements: 3.1, 3.5
  - Done when: the fake returns queued outputs in order and exposes its `model` name.

- [x] 7. Implement extraction with schema validation and retries
  - Goal: turn input into validated claims, with at most two retries.
  - Files: `core/extract.py` (builds the JSON schema from `pack.schema`, calls the client with text or image, validates, retries up to 2 times, records model and prompt_version on the Extraction), `tests/test_extract.py`.
  - Requirements: 3.1, 3.2, 3.3, 3.5, 1.3
  - Done when: tests with the fake client show valid output passes, invalid output is retried at most twice and then raises `StageError("extract")`, no repair of bad output happens, nothing is saved on failure, and image input is passed through.

- [x] 8. Create the real LLM provider implementation (Gemini, in `core/llm_gemini.py`)
  - Goal: one vision-capable provider behind `LLMClient`.
  - Files: `core/llm.py` (provider class reading `LLM_API_KEY` and `LLM_MODEL`), `tests/test_llm_provider.py` (mocked HTTP only).
  - Requirements: 3.3, 11.2
  - Done when: the provider is chosen by the user and tests with a mocked HTTP layer pass. Until then this task stays unchecked and must not be started.
  - Wiring once unblocked: build the live context with the factory from task 15.1 and pass it to `create_app` in `adapters/web/__main__.py`, which today always passes `ctx=None`.

### Group 5: Verify stage and pipeline

- [x] 9. Implement the verify stage and pipeline functions
  - Goal: the four functions adapters call, with ownership checks. `start()` accepts an optional `hint`, a short fixed line that goes into the extraction prompt and is not stored.
  - Files: `core/verify.py` (runs every rule with a RuleContext, then `post_verify` if present, and concatenates Findings), `core/pipeline.py` (`start`, `edit`, `approve`, `reject`, each taking `visitor_id`; `start` checks the rate limit, extracts, verifies, stores a pending Review with an owner; `edit` writes an AuditEntry and re-verifies; `approve` writes the Record and audit trail in one transaction; `reject` deletes the pending Review), `tests/test_verify.py`, `tests/test_pipeline.py`.
  - Requirements: 1.1, 1.3, 4.1, 4.4, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 6.1
  - Done when: tests with a fake client and a toy pack show stages run in order, a failing stage names itself in `StageError`, edit re-runs rules, reject saves nothing, nothing is saved without approve, history passed to rules contains only the same owner's Records, and a different `visitor_id` raises `StageError` on edit, approve, and reject.

- [x] 10. Checkpoint: run all tests
  - Goal: confirm the Core is stable before building apps.
  - Files: none, unless fixes are needed.
  - Requirements: 1.4, 12.1
  - Done when: `pytest` passes and `core/` contains no receipt-specific or code-specific names (checked by a grep test in `tests/test_core_generic.py`).

### Group 6: Receipt Checker

- [x] 11. Create the Receipt Checker schema, prompt, and pack
  - Goal: the receipt Domain Pack, without rules yet beyond an empty list.
  - Files: `apps/receipt_checker/schema.py` (store, currency, date, items[name, quantity, unit_price, line_total], subtotal, tax, other_charges, total; Decimal money; tz-aware date; `extra="forbid"`; field descriptions), `apps/receipt_checker/prompt.md`, `apps/receipt_checker/pack.py` (starts from the template), `tests/test_schema.py`.
  - Requirements: 2.4, 9.1, 9.2, 3.1
  - Done when: the pack registers, a valid sample validates, unknown fields, float money, naive dates, and a currency other than IDR or USD are rejected, and a missing currency defaults to USD.

- [x] 12. Implement Receipt Checker rules and tests
  - Goal: the six deterministic rules.
  - Files: `apps/receipt_checker/rules.py` (`line_sum_matches_subtotal`, `subtotal_plus_tax_equals_total` (includes `other_charges`), `qty_times_price_equals_line`, `possible_duplicate`, `unusual_price`, `implausible_date`; pure; use `ctx.now` and `ctx.history`; amounts rounded to the currency's minor unit; Findings include evidence and currency), `apps/receipt_checker/tests/test_rules.py` (example tests and one Hypothesis property test per rule).
  - Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 9.2, 9.3
  - Done when: every rule has an example test and a Hypothesis test, all pass, no rule calls `datetime.now()` or does I/O, and rules never mix currencies in history checks.

- [x] 13. Create the sample generator and sample data
  - Goal: safe sample receipts for the demo button and for tests.
  - Files: `apps/receipt_checker/samples/generate.py` (synthetic receipts with planted errors, one per rule; sample receipts must include both IDR and USD examples, and at least one planted error in each currency; samples include a service-charge case and a discount case), `apps/receipt_checker/samples/` (generated JSON or text samples, a placeholder folder `cord/` with a few CORD photos and a `README`, a folder `own/` for redacted own receipts), `apps/receipt_checker/tests/test_samples.py`.
  - Requirements: 9.4, 9.5, 9.6
  - Done when: running the script reproduces the samples, each planted error triggers its matching rule in a test, and no real customer receipts exist in the repo.

### Group 7: Web adapter

- [x] 14. Implement the web API routes
  - Goal: HTTP access to the four pipeline functions. `start()` accepts an optional hint, and the web page sends a fixed currency hint from the IDR/USD buttons.
  - Files: `adapters/web/app.py` (`create_app(ctx, *, enabled_packs, trusted_proxy_header, now)`; routes `POST /{pack}/start`, `POST /review/{id}/edit`, `/approve`, `/reject`, `GET /{pack}/samples`, `POST /{pack}/sample/{name}`, `GET /health`; only packs in the `ENABLED_PACKS` allowlist (default `receipt_checker`) are imported; `visitor_id` from the client IP, or the rightmost entry of `TRUSTED_PROXY_HEADER` when it is set; 503 when no live model client is configured; error mapping that names the stage), `adapters/web/inputs.py` (strict base64 image, at most 5 MB, PNG, JPEG or WebP only), `adapters/web/replay.py` (a `ReplayClient` and a no-op limiter for the bundled samples, which seed their history for the same visitor), `adapters/web/__main__.py` (`python -m adapters.web`, needs uvicorn), `apps/receipt_checker/hints.py` (`build_hint` for the IDR/USD currency hint), `adapters/web/tests/test_routes.py`, `test_inputs.py` and `test_replay.py` (FastAPI TestClient with the fake LLM client), `apps/receipt_checker/tests/test_hints.py`.
  - Requirements: 7.3, 7.4, 1.3, 11.1
  - Done when: tests show the full start, edit, approve flow works with a currency hint, another visitor gets an error on a review id, a pack name outside the allowlist gives 404 and is never imported, every bundled sample runs through its route without using a rate-limit slot, and routes contain no pipeline logic.

- [x] 15. Build the mobile-first web page
  - Goal: a usable page for photo or text input, review, edit, approve.
  - Files: `adapters/web/static/index.html`, `adapters/web/static/app.js`, `adapters/web/static/style.css` (CSS variables for theme tokens, plain default; problem colors are fixed values, not theme tokens), `adapters/web/pages.py` (serves the three files at `/`, `/static/app.js` and `/static/style.css` with a strict content security policy), `adapters/web/app.py` (the three page routes), the IDR/USD currency choice and a sample list, `adapters/web/tests/test_page.py`, `adapters/web/tests/test_page_script.py` and `page_harness.js` (runs the script in Node against responses captured from the real API).
  - Requirements: 7.1, 9.4, 5.1, 5.2, 5.3, 5.4
  - Done when: the page is served, contains a photo input, a text input, edit fields, approve and reject buttons, and a "Try with a sample receipt" button, and a test confirms those elements exist. Tests also show the script saves edits before approving, shows model output as plain text, and the page loads nothing from outside.

- [x] 15.1 Add one shared way to build a PipelineContext from the environment
  - Goal: the web and Telegram adapters, and the task 8 provider, build the live context the same way, so no adapter copies the wiring. Today nothing reads `DATABASE_URL` and `RATE_LIMIT_*` together into a `PipelineContext`: `resolve_database_url()` and `Limits.from_env()` exist but have no caller outside tests.
  - Files: a generic builder in `core/` (for example `core/config.py` with `context_from_env(client, environ)` that uses `resolve_database_url`, `Limits.from_env` and `PipelineContext.build`), `tests/test_config.py`. Add the new file to `structure.md` when this lands.
  - Requirements: 6.2, 6.3, 7.3, 11.1, 11.2
  - Done when: tests with a fake environment show SQLite by default, the `DATABASE_URL` value when set, and limits taken from `RATE_LIMIT_PER_VISITOR` and `RATE_LIMIT_PER_DAY`. `tests/test_core_generic.py` still passes.

- [x] 15.2 Decide how the web server is started (uvicorn added to dependencies)
  - Goal: `python -m adapters.web` needs `uvicorn`, which is not in `pyproject.toml` and is not installed in `.venv`. Without it, the task 24 check "a fresh clone follows the README setup to a running web adapter" cannot pass.
  - Files: `pyproject.toml` (only after the user approves `uvicorn` as a dependency or optional extra), or a README note that tells the reader to install it.
  - Requirements: 12.6
  - Done when: the user has chosen, and a fresh `.venv/bin/pip install -e ".[dev]"` plus the documented step lets `python -m adapters.web` start.

### Group 8: Theme layer

- [x] 16. Implement the theme layer, mascot, and error icon
  - Goal: switchable plain and Halloween themes with an original mascot.
  - Files: `core/theme.py` (loads `theme.json`, validates ThemeTokens, mode switch), `apps/receipt_checker/theme.json` (plain and halloween colors and fonts, mascot paths for idle, success, alert), original mascot SVGs in `adapters/web/static/mascot/` (three states), a fixed error icon and red color in `style.css` that theme tokens cannot override, theme toggle in the page, `tests/test_theme.py`.
  - Requirements: 8.1, 8.2, 8.3, 8.4, 8.5
  - Done when: tests show both modes load, a theme missing a mascot state is rejected, mascot state is `alert` with any Finding, `success` with none, `idle` before a result, and error Findings render with the fixed icon in both modes.
  - Current state: `ThemeTokens` (with mascot states) already exists in `core/models.py`. Both `apps/receipt_checker/theme.json` and `packs/_template/theme.json` point to `mascot/idle.svg`, `mascot/success.svg` and `mascot/alert.svg`, but no mascot files exist yet. The page serves only three fixed files (`pages.py`), so it also needs a route for the theme tokens and the mascot SVGs, kept under the same content security policy. `core/theme.py` is in design.md but not in `structure.md`; add it there when this lands.

- [x] 17. Checkpoint: run all tests
  - Goal: confirm Core, Receipt Checker, web adapter, and theme work together.
  - Files: none, unless fixes are needed.
  - Requirements: 1.1, 7.3, 9.1, 9.3
  - Done when: `pytest` passes, and a test runs the receipt sample through the web routes and gets the expected Findings.
  - Current state: the sample part already exists (`adapters/web/tests/test_routes.py::test_each_bundled_sample_runs_through_its_route_and_gives_the_expected_findings`). Only the theme part, which waits on task 16, is left.

### Group 9: RepoNecromancer

- [x] 18. Create the RepoNecromancer schema, prompt, structural rules, and pack
  - Goal: the code-claims Domain Pack.
  - Files: `apps/repo_necromancer/schema.py` (`source`, `description`, `claims[]` with `id`, `statement`, `kind` limited to a fixed enum such as non_negative, idempotent, bounded, round_trip, and `params`), `apps/repo_necromancer/prompt.md`, `apps/repo_necromancer/rules.py` (pure structural rules: unsupported kind, empty claim list, missing params for a kind), `apps/repo_necromancer/theme.json`, `apps/repo_necromancer/pack.py`, `apps/repo_necromancer/tests/test_rules.py` (example and Hypothesis tests per rule).
  - Requirements: 10.1, 10.5, 4.5, 2.4, 8.1
  - Done when: the pack registers, each structural rule has example and Hypothesis tests, and unsupported claim kinds are rejected by the schema or flagged by a rule.
  - Current state: a stub, as `structure.md` says. Only an empty `apps/repo_necromancer/__init__.py` and `tests/__init__.py` exist: no pack, schema, prompt, rules, theme, or samples. Start by copying `packs/_template/`. Until `pack.py` exposes `PACK`, setting `ENABLED_PACKS` to include `repo_necromancer` stops the web adapter at startup.

- [x] 19. Implement fixed Hypothesis test templates per claim kind
  - Goal: turn each claim into a Hypothesis test from a template, with no model-written test code.
  - Files: `apps/repo_necromancer/testgen.py` (one template per kind, filled only with validated `params`; output is a test module string), `apps/repo_necromancer/tests/test_testgen.py`.
  - Requirements: 10.2, 4.4
  - Done when: tests show every kind produces a module that compiles, parameters are validated before use, and injected code in `params` or `statement` never appears as code in the output.

- [x] 20. Implement the Docker sandbox
  - Goal: run generated tests in isolation, with the free-form switch.
  - Files: `apps/repo_necromancer/sandbox.py` (Docker run with no network, CPU, memory, and wall-time limits, read-only filesystem, temp working dir, output size cap; reads `ALLOW_FREEFORM_CODE`, default false; when false only bundled sample functions run; when true and Docker is unavailable, free-form code is refused; no subprocess fallback; parses the Hypothesis result and shrunk counterexample), `apps/repo_necromancer/tests/test_sandbox.py`.
  - Requirements: 10.3, 10.4, 10.7
  - Done when: tests that need Docker are skipped when Docker is unavailable (`pytest.mark.skipif`), and non-Docker tests show free-form code is refused when the flag is false, refused when Docker is missing, and the docker command includes the network, memory, CPU, read-only, and timeout options.

- [x] 21. Add sample functions, post_verify, and app tests
  - Goal: connect the sandbox results to Findings and ship demo samples.
  - Files: `apps/repo_necromancer/samples/` (two or three functions with planted bugs: money rounding, timezone handling, empty or extreme input, each with a description), `apps/repo_necromancer/pack.py` (`post_verify` that calls testgen and sandbox and returns Findings with the shrunk counterexample as evidence; passing tests report "no counterexample found in N examples"), `apps/repo_necromancer/tests/test_post_verify.py` (sandbox mocked), `apps/repo_necromancer/tests/test_samples_docker.py` (skipped without Docker).
  - Requirements: 10.1, 10.4, 10.5, 10.6, 10.7, 4.4
  - Done when: tests with a mocked sandbox show failing results become error Findings with a counterexample, passing results never use the word "proved", the samples run through the pipeline with the fake client and mocked sandbox, and Docker tests are skipped when Docker is unavailable.
  - Note: the web sample routes list only samples that have both `<name>.txt` and `<name>.json` (see `load_samples` in `adapters/web/replay.py`). Use that layout, or the samples will not show up on the page.

- [x] 21.1 Make the web page work for more than one pack
  - Goal: show RepoNecromancer on the web page. Today `index.html` and `app.js` are written for receipts only: the title, the labels, the IDR/USD choice, the photo input, and the "Read receipt" button.
  - Files: `adapters/web/static/index.html`, `app.js`, `style.css` (a pack choice, with labels and inputs per pack and no pack-specific code in the routes), `adapters/web/tests/test_page.py`, `test_page_script.py`, `test_routes.py`.
  - Requirements: 7.1, 7.3, 12.1
  - Done when: with `ENABLED_PACKS=receipt_checker,repo_necromancer` the app starts, the page lets a visitor pick either pack, a RepoNecromancer sample runs through `POST /repo_necromancer/sample/{name}` and gives the expected Findings, and the receipt page tests still pass.

### Group 10: Telegram adapter

- [x] 22. Implement the Telegram adapter
  - Goal: the same pipeline from a Telegram bot.
  - Files: `adapters/telegram/bot.py` (long polling; photo and text handlers call `start`; inline buttons for approve, edit via `field=value` reply, reject; `visitor_id` is the chat id; reads `TELEGRAM_TOKEN`), `adapters/telegram/tests/test_bot.py` (handlers tested with fake updates and the fake LLM client).
  - Requirements: 7.2, 7.3, 7.4, 11.2
  - Done when: tests show photo and text produce a result message with buttons, approve saves a Record, reject saves nothing, and the module has no pipeline logic.
  - Current state: a stub, as `structure.md` says. Only an empty `adapters/telegram/__init__.py` exists, with no `tests/` folder. Create `adapters/telegram/tests/__init__.py` too. `python-telegram-bot` 22.8 is already installed. Build the context with the factory from task 15.1. Until task 8 lands, the running bot has no live model, so decide with the user what it does then: answer "not configured", like the web 503, or offer the bundled samples.

### Group 11: Final

- [x] 23. Write documentation and credits, and check the license
  - Goal: a repo a judge can set up and extend.
  - Files: `README.md` (what it is, setup, env vars, how to run both apps and both adapters, how to run tests, "How to add a third Domain Pack", a "Supported currencies" section saying IDR and USD are supported, the default is USD, and other currencies are rejected, note that the public demo runs bundled samples only), `CREDITS.md` (CORD dataset, CC BY 4.0, with link, authors, and a statement of changes), `LICENSE` check, `tests/test_repo_hygiene.py`.
  - Requirements: 12.6, 12.7, 12.8, 9.2, 9.5, 9.6, 11.2
  - Done when: the hygiene test confirms `LICENSE` exists and is MIT, `.gitignore` does not list `.kiro`, `CREDITS.md` mentions CORD and CC BY 4.0, README has the "add a third Domain Pack" section, `tests/test_repo_hygiene.py` checks that the README contains the "Supported currencies" section, and no file in the repo matches common secret patterns.
  - Current state: `README.md` and `CREDITS.md` are one-line stubs. `LICENSE` is MIT and `.kiro` is not ignored. `apps/receipt_checker/samples/cord/README.md` still has `<link placeholder: add the CORD source URL here>`. The README must also cover the web settings `ENABLED_PACKS`, `TRUSTED_PROXY_HEADER`, `WEB_HOST` and `WEB_PORT`, and the outcome of task 15.2. Before committing the Devpost pages in `docs/01_overview.md` to `docs/06_credits.md` (untracked, copied from kiroween.devpost.com), ask the user whether they belong in the repo.

- [x] 24. Final checkpoint: run all tests
  - Goal: confirm the whole project is consistent.
  - Files: none, unless fixes are needed.
  - Requirements: 1.4, 12.1, 12.8
  - Done when: `pytest` passes (Docker tests may be skipped), both apps import `core` without copying it, and a fresh clone follows the README setup to a running web adapter.

### Stretch

- [x] 25. (Optional) Add audio transcription
  - Goal: voice input treated as text after transcription, off by default.
  - Files: `core/transcribe.py` (transcriber protocol and a provider-agnostic wrapper, enabled by a config flag), `core/pipeline.py` (call transcribe when `audio` is given and the flag is on), `tests/test_transcribe.py` (fake transcriber).
  - Requirements: 3.4
  - Done when: with the flag on, audio becomes text through the fake transcriber and the normal pipeline runs, and with the flag off, audio input is rejected with a clear error.

## Task Dependency Graph

An arrow `A --> B` means B needs A first. Dashed arrows are soft: B can start without A, but A completes B's behavior. Green boxes are done, grey boxes are open, and the red box is blocked on a user decision.

```mermaid
flowchart TD
  T1[1 Skeleton] --> T2[2 Models]
  T2 --> T3[3 Pack registration]
  T2 --> T4[4 Storage]
  T4 --> T5[5 Rate limits]
  T2 --> T6[6 LLMClient and fake]
  T6 --> T7[7 Extraction]
  T3 & T4 & T5 & T7 --> T9[9 Verify and pipeline]
  T9 --> T10[10 Core checkpoint]
  T3 & T7 --> T11[11 Receipt schema and pack]
  T11 --> T12[12 Receipt rules]
  T11 --> T13[13 Samples]
  T9 & T12 & T13 --> T14[14 Web routes]
  T14 --> T15[15 Web page]
  T9 --> T151[15.1 Context from env]
  T15 --> T152[15.2 Web server start]
  T3 & T15 --> T16[16 Theme and mascot]
  T14 & T16 --> T17[17 Checkpoint]
  T6 --> T8[8 Real LLM provider]
  T151 --> T8
  T3 & T7 --> T18[18 RepoNecromancer pack]
  T18 --> T19[19 Test templates]
  T19 --> T20[20 Docker sandbox]
  T18 & T19 & T20 --> T21[21 Samples and post_verify]
  T15 & T16 & T21 --> T211[21.1 Multi-pack page]
  T9 & T151 --> T22[22 Telegram adapter]
  T8 -.-> T22
  T152 & T211 & T22 --> T23[23 Docs and credits]
  T17 & T23 --> T24[24 Final checkpoint]
  T9 --> T25[25 Audio, optional]

  classDef done fill:#d4f4dd,stroke:#1b6e2d
  classDef open fill:#eeeeee,stroke:#777777
  classDef blocked fill:#f9d6d6,stroke:#b00020
  class T1,T2,T3,T4,T5,T6,T7,T9,T10,T11,T12,T13,T14,T15,T151,T152,T16,T17,T8,T18,T19,T20,T21,T211,T22,T23,T24,T25 done
```

Waves group tasks that can run in parallel. Each task appears in the first wave after all its hard dependencies.

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3", "4", "6"] },
    { "id": 3, "tasks": ["5", "7"] },
    { "id": 4, "tasks": ["9", "11", "18"] },
    { "id": 5, "tasks": ["10", "12", "13", "15.1", "19", "25"] },
    { "id": 6, "tasks": ["8", "14", "20", "22"] },
    { "id": 7, "tasks": ["15", "21"] },
    { "id": 8, "tasks": ["15.2", "16"] },
    { "id": 9, "tasks": ["17", "21.1"] },
    { "id": 10, "tasks": ["23"] },
    { "id": 11, "tasks": ["24"] }
  ]
}
```

Ready now (no open dependency): none. Every task is done.
Blocked: none. Task 8 is done (Gemini); the web adapter uses it when `LLM_API_KEY` is set.
Longest open chain: none.

## Notes

- Requirements 12.2 to 12.5 (the `.kiro` directory contents, steering, hooks, MCP) and 11.3 (availability until January 29, 2027) are handled manually and have no tasks. Task 1 only makes sure `.kiro` is not ignored.
- The original mascot (task 16) is drawn as simple SVGs, not generated with a third-party asset.
- Pending reviews and request counts live in the same database as Records, so SQLAlchemy tables for `reviews` and `request_log` are created by the store.
- The web page is plain HTML, CSS, and JavaScript without a build step. Page tests check served content, not browser behavior.
- CORD photos are added manually by the author with attribution. Task 13 creates the folder and notes only.
- `RuleContext.now` is already in design.md and is set by Core from an injectable clock, so tests can fix the time.
- Receipt currency is IDR or USD, default USD; the minor unit comes from the currency.
- Task 8 uses Gemini through its REST API with `httpx` (already installed through python-telegram-bot, not listed in `pyproject.toml`). Tasks that need a real model in tests use the fake client.
- Task 20 needs the sandbox image: `docker build -t repo-necromancer-sandbox:1 apps/repo_necromancer/sandbox`. Task 23 puts this in the README.
- Receipt prompt `receipt-v6`: the model-facing schema accepts any currency code, so an unsupported currency is rejected and never relabeled. The date is optional (null when none is printed), a tax already included in the price is null, and printed form labels or the buyer's name are not the store. Samples `no_date_idr` and `included_tax_idr` cover the first two.
- Task 25 was optional. It adds `core/transcribe.py`, a Gemini transcriber (`AUDIO_TRANSCRIPTION=true`) and Telegram voice messages. The web page has no audio input.
- Tasks 15.1, 15.2 and 21.1 come from the audit of tasks 1 to 15. They cover wiring that the original plan did not list. Tasks 1 to 7 and 9 to 15 were checked against their "Done when" lines and the full test run.
- The test hook (`.kiro/hooks/run-tests-on-save.json`) runs on saves under `core/`, `apps/` and `packs/`, not `adapters/`. Hooks are handled manually, so this has no task.
