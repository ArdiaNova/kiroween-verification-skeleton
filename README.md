# Verification Skeleton

Extract, verify, approve: a small, reusable Python skeleton that turns unstructured input (text, photos of receipts) into structured claims, checks them with deterministic rules, and saves only what a human approves.

- The LLM only extracts. It never decides and never fixes values.
- Pure rules produce Findings. A rule has no network, no model, no file access, and no clock.
- A human approves before anything is stored.

Built for the Kiroween hackathon. Specs, steering, and hooks are in `.kiro/`.

**Live demo:** https://kiroween-verification-skeleton-tau.vercel.app/

Try it in three steps:

1. Pick a sample receipt (for example "Planted line sum matches subtotal usd") and press "Try with a sample receipt". The rules flag the wrong subtotal.
2. Fix the value in the review form, press "Save changes": the checks run again and the error is gone.
3. Press "Approve". Only now is the receipt saved, and its items appear in "Your ledger" below. "See what your system receives" opens the read-only view with the audit trail.

To read your own receipt, take or choose a photo (or paste the text) and press "Read receipt". RepoNecromancer, the second app on the same core, is in the "What do you want to check?" choice. Its bundled samples show sandbox runs recorded with Docker, because the demo host has no Docker.

## What is in the repo

| Folder | What it is |
|---|---|
| `core/` | The generic pipeline: extract, verify, review session, storage, rate limits, model clients. No receipt or code logic. |
| `apps/receipt_checker/` | App 1. Reads receipts (USD and IDR) and checks the numbers. The main demo. |
| `apps/repo_necromancer/` | App 2. Reads a Python function and its description, turns the claims into Hypothesis tests, and runs them in a Docker sandbox. |
| `packs/_template/` | A starter Domain Pack to copy for a new app. |
| `adapters/web/` | FastAPI app and a mobile-first page. |
| `adapters/telegram/` | Telegram bot (long polling). |
| `docs/` | Domain notes, for example Indonesian receipt tax. |

Flow: adapter, then `core.pipeline`, then LLM extract, then the pack's rules, then a review session, then storage on approve only. Each app plugs a Domain Pack (schema, prompt, rules, theme) into the Core. The apps import `core`. Nothing is copied.

## Setup

Needs Python 3.11 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

Docker is optional. Only RepoNecromancer needs it, and its Docker tests are skipped without it.

## Settings

All settings are environment variables. The app does not read a `.env` file by itself. If you keep your keys in a `.env` file (it is git-ignored), load it before you start a server:

```bash
set -a; source .env; set +a
```

Never commit a key.

| Variable | Used by | Meaning | Default |
|---|---|---|---|
| `LLM_API_KEY` | web, Telegram | Gemini API key. Without it no model is configured and only the bundled samples run. | none |
| `LLM_MODEL` | web, Telegram | Gemini model name. | `gemini-3.1-flash-lite` |
| `LLM_BACKUP_MODEL` | core | A second Gemini model tried when `LLM_MODEL` fails. It reads photos too, so photos keep working while the first model is busy. A model that just failed is skipped for 60 seconds. | none |
| `LLM_FALLBACK_API_KEY` | web, Telegram | DeepSeek API key. Used as a backup for text input when Gemini fails (busy, rate limited, network). It does not read images. | none |
| `LLM_FALLBACK_MODEL` | web, Telegram | DeepSeek model name. | `deepseek-flash` |
| `DATABASE_URL` | all | SQLAlchemy URL. SQLite by default, PostgreSQL when set. | `sqlite:///data.db` |
| `RATE_LIMIT_PER_VISITOR` | all | Requests per visitor per day. | `20` |
| `RATE_LIMIT_PER_DAY` | all | Requests per day for the whole server. | `200` |
| `EXTRACT_MAX_RETRIES` | core | Extra model calls when an answer fails validation, from 0 to 3. The retry asks again with the validation errors, and goes back to the first model if the backup answered badly. No new attempt starts after 120 seconds. | `2` |
| `ENABLED_PACKS` | web | Comma-separated allowlist of packs. Only these are imported. | `receipt_checker` |
| `TRUSTED_PROXY_HEADER` | web | Header that holds the client address behind a proxy, for example `X-Forwarded-For`. The rightmost entry is used. Without it the connection address is used. Rate limits always count this address. Reviews and records belong to the browser: the page sets an anonymous, random `visitor` cookie (HttpOnly, SameSite=Lax), so two people behind one address keep separate ledgers. A client without cookies is told apart by its address. | none |
| `WEB_HOST` | web | Address to listen on. | `127.0.0.1` |
| `WEB_PORT` | web | Port to listen on. | `8000` |
| `TELEGRAM_TOKEN` | Telegram | Bot token from BotFather. | none |
| `TELEGRAM_PACK` | Telegram | Pack the bot uses. | `receipt_checker` |
| `AUDIO_TRANSCRIPTION` | Telegram | When `true` (and `LLM_API_KEY` is set), voice messages are turned into text with Gemini and then read like text. Off by default. OGG, WAV, MP3 and FLAC, up to 10 MB. | `false` |
| `ALLOW_FREEFORM_CODE` | RepoNecromancer | When `true`, code a visitor submits may run in the Docker sandbox. When false, only the bundled sample functions run. | `false` |

## Run

### Web adapter

```bash
.venv/bin/python -m adapters.web
```

Open `http://127.0.0.1:8000`. `uvicorn` is a project dependency, so the install step above is enough.

- Without `LLM_API_KEY` the server runs in sample-only mode: the "Try with a sample receipt" button works and "Read receipt" is switched off. The server starts with a message that says which mode it is in.
- To enable both apps, set `ENABLED_PACKS=receipt_checker,repo_necromancer`. The page then shows a chooser.

#### Ledger sheet

Below the review window, the main page shows a ledger: a spreadsheet of approved receipts, one row per item, oldest first. It is read-only.

- Rows appear only after you press Approve. Pending and rejected reviews add nothing. The new rows are highlighted, scrolled into view, and announced to screen readers.
- Totals per currency (USD and IDR are never added together) and a per-product summary sit under the table. They update after every Approve and on page load.
- "Load demo data" fills the sheet with demo receipts, so it works in samples-only mode. A banner marks demo data. "Show my receipts" switches back.
- "Download CSV" exports the sheet (`/api/erp/export/ledger.csv`, or `.json`). Cells that start with a formula character are prefixed with `'`.
- "Audit" on a receipt's first row opens that record in the ERP dashboard.
- API: `GET /api/erp/ledger?source=real|demo` returns the lines, totals and products for the current visitor only.
- The ledger is part of the Receipt Checker page. It stays hidden when another pack is selected.

The earlier ERP dashboard is at `/erp`. It shows what a connected system would receive: the saved records, product and price summaries, stock movement, an audit trail per record, and exports. It is also read-only and shows the visitor's own records.

### Telegram bot

```bash
TELEGRAM_TOKEN=... .venv/bin/python -m adapters.telegram.bot
```

Send a photo or text, or a voice message when `AUDIO_TRANSCRIPTION=true`. Press Approve or Reject on the result. To fix a value, reply to the result with lines such as `total = 42400`.

### RepoNecromancer sandbox

RepoNecromancer runs generated tests in a Docker container with no network, limited memory, CPU, processes and time, and a read-only filesystem. There is no fallback without Docker. Build the image once:

```bash
docker build -t repo-necromancer-sandbox:1 apps/repo_necromancer/sandbox
```

With `ALLOW_FREEFORM_CODE` unset, only the three sample functions in `apps/repo_necromancer/samples/` run. A passing test means only that no counterexample was found. It is not a proof.

### Tests

```bash
.venv/bin/pytest -q                      # everything
.venv/bin/pytest apps/receipt_checker -q # one app
```

Every rule has an example test and a Hypothesis property test. Core tests use a fake LLM client, so no test calls a real model.

## Deploy (Vercel and Neon)

The public demo runs on Vercel's free Hobby plan, with a free Neon PostgreSQL database for pending reviews, approved records and rate limits. Vercel has no writable disk, so `DATABASE_URL` is required there.

1. On neon.com, create a project and copy its connection string (`postgresql://...`).
2. On vercel.com, import this GitHub repository. Vercel finds `main.py`, which exposes the app, and installs the dependencies from `pyproject.toml`.
3. Add these environment variables, then redeploy:

| Variable | Value |
|---|---|
| `DATABASE_URL` | the Neon connection string |
| `LLM_API_KEY` | Gemini key (leave out for samples only) |
| `LLM_FALLBACK_API_KEY` | DeepSeek key (optional) |
| `LLM_MODEL` | `gemini-3-flash-preview` |
| `LLM_BACKUP_MODEL` | `gemini-3.1-flash-lite` (a second model that also reads photos) |
| `TRUSTED_PROXY_HEADER` | `X-Real-IP` (Vercel sets it to the client address) |
| `ENABLED_PACKS` | `receipt_checker,repo_necromancer` |

Vercel accepts at most 4.5 MB per request. The page shrinks every photo over 3 MB to a JPEG of at most 2000 px before sending it, so phone photos fit. RepoNecromancer needs Docker to run code. Without it, only its bundled samples work, with their recorded runs. Use Neon's pooled connection string (the host name contains `-pooler`): serverless functions open many short connections.

## Self-host with Docker

`Dockerfile` runs the Receipt Checker page on port 7860 with SQLite inside the container:

```bash
docker build -t verification-skeleton .
docker run --rm -p 7860:7860 --env-file .env verification-skeleton
```

## Supported currencies

Receipt Checker supports **USD** and **IDR**. The default is USD: on the web page the currency choice shows USD first and selected, then IDR. Every live read sends the choice as a hint. The printed currency wins when the receipt clearly shows one, and USD is used when a receipt shows no currency and no choice is given (Telegram). A receipt in any other currency is rejected with a clear error, and amounts are never converted or relabeled. Rules round every amount to the currency's minor unit (USD: 2 decimals, IDR: 0) before comparing, and never compare records of different currencies.

## Sample data

- Synthetic receipts with planted errors: `apps/receipt_checker/samples/` (`python -m apps.receipt_checker.samples.generate` recreates them).
- Photos from the open CORD dataset, with credit under CC BY 4.0: see `CREDITS.md`.
- The author's own receipts, with private details hidden: `apps/receipt_checker/samples/own/`.
- Planted-bug functions for RepoNecromancer: `apps/repo_necromancer/samples/`.

The repository contains no real customer receipts.

The public demo is meant to run the bundled samples only. It sets no model key, so it spends no model credits and cannot be used to run arbitrary input.

## How to add a third Domain Pack

A Domain Pack has four parts: a claims schema, an extraction prompt, rules, and a theme. You do not change `core/`.

1. Copy `packs/_template/` to `apps/<your_app>/`. Add an empty `__init__.py` to the folder and to a `tests/` folder inside it.
2. `schema.py`: subclass `core.models.Claim` (it forbids extra fields). Give every field a description. Use `Decimal` for money, never `float`, and timezone-aware datetimes for dates.
3. `prompt.md`: tell the model to extract only and to answer with JSON that matches the schema.
4. `rules.py`: write pure functions `(claims, ctx) -> list[Finding]`. Take the time from `ctx.now` and earlier records from `ctx.history`. Put them in a `RULES` list. For every rule, write an example test and a Hypothesis test in `apps/<your_app>/tests/`.
5. `theme.json`: copy the template's colors and mascot paths and change what you want.
6. `pack.py`: build a `DomainPack` and expose it as `PACK`. Its `name` must equal the folder name. Optional: `post_verify` for checks that need more than pure rules (RepoNecromancer uses it for its sandbox).
7. Optional: `hints.py` with `build_hint(fields)` if the web page should send a fixed hint, and `samples/` with `<name>.txt` and `<name>.json` pairs for the sample button.
8. Run it: `ENABLED_PACKS=<your_app> .venv/bin/python -m adapters.web`. For a page with its own labels, add a profile for the pack in `adapters/web/static/app.js`. A pack without one gets generic wording.

Look at `apps/receipt_checker/` for a full example and at `apps/repo_necromancer/` for one with `post_verify`.

## License and credits

MIT. See `LICENSE`. Third-party data is credited in `CREDITS.md`.
