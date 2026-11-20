# Design: Verification Skeleton ("Extract, Verify, Approve")

## Overview
A small Python Core runs a fixed pipeline: extract, verify, approve. Each app supplies a Domain Pack. The model only extracts. Pure rules decide findings. A human approves before anything is saved.

Flow: Adapter -> `core.pipeline` -> LLM client (extract) -> pack rules (verify) -> review session -> Storage (on approve only).

## Folder structure
```
.kiro/                    specs/, steering/, hooks/ (committed)
core/
  pipeline.py             start(), edit(), approve(), reject()
  models.py               Claim base, Finding, Severity, Extraction, Record, AuditEntry
  pack.py                 DomainPack dataclass, register(), validation
  extract.py              LLM call, schema validation, retry (max 2)
  verify.py               runs rules, collects Findings
  session.py   pending reviews stored in a reviews table with an expiry time
  llm.py                  LLMClient protocol + one provider implementation
  transcribe.py           optional audio -> text
  storage/
    base.py               Storage protocol
    sqlalchemy_store.py   SQLite default, PostgreSQL via DATABASE_URL
  theme.py                loads theme tokens, light/Halloween switch
  limits.py               per-visitor and per-day rate limiting
  errors.py               StageError(stage, message)
packs/
  _template/              starter Domain Pack copied by both apps
apps/
  receipt_checker/
    pack.py  schema.py  prompt.md  rules.py  theme.json  samples/
    tests/
  repo_necromancer/
    pack.py  schema.py  prompt.md  rules.py  theme.json  samples/
    sandbox.py  testgen.py
    tests/
adapters/
  web/                    FastAPI app + mobile-first static page
  telegram/               bot (long polling)
tests/                    core tests
README.md  LICENSE  CREDITS.md  pyproject.toml
```
Apps import `core`; nothing is copied. Adapters import `core` and a pack by name.

## Core interfaces

```python
class Severity(StrEnum): info; warning; error

class Finding(BaseModel):
    rule_id: str
    severity: Severity
    message: str
    evidence: dict          # values that triggered the rule

Rule = Callable[[ClaimsT, RuleContext], list[Finding]]   # pure, no model calls

class RuleContext(BaseModel):
    now: datetime              # current UTC time, supplied by Core
    history: Sequence[Record]   # earlier Records of the same owner only, read-only, supplied by Core

@dataclass(frozen=True)
class DomainPack:
    name: str
    schema: type[BaseModel]     # claims schema
    prompt: str                 # extraction prompt
    prompt_version: str
    rules: list[Rule]
    theme: ThemeTokens
    # optional hook used by RepoNecromancer, see "How the apps plug in"
    post_verify: Callable[[ClaimsT, RuleContext], list[Finding]] | None = None

class LLMClient(Protocol):
    model: str
    def complete(self, prompt: str, *, text: str | None,
                 image: bytes | None, json_schema: dict) -> str: ...

class Storage(Protocol):
    def save(self, record: Record) -> str: ...
    def get(self, record_id: str) -> Record: ...
    def list(self, pack: str, owner: str, limit: int) -> list[Record]: ...
```

Pipeline functions (the only surface adapters call):

```python
start(pack: str, *, text=None, image=None, audio=None, hint=None, visitor_id: str) -> Review
edit(review_id: str, changes: dict, *, visitor_id: str) -> Review     # re-runs verify
approve(review_id: str, *, visitor_id: str) -> Record                # only path that writes
reject(review_id: str, *, visitor_id: str) -> None                   # discards, saves nothing
```

Each of these raises StageError if visitor_id does not equal review.owner.

`hint` is an optional single line of at most 200 characters that is added to the end of the extraction prompt and is not stored. Adapters pass only fixed, adapter-written text as the hint, never raw user input.

`register(pack)` checks that schema, prompt, rules, and theme are present, else raises `PackError("missing part: rules")`. Every stage failure raises `StageError(stage, message)` and stops the pipeline.

## Data models

| Model | Fields |
|---|---|
| Extraction | id, pack, claims (dict validated by pack schema), model, prompt_version, created_at |
| Review | id, pack, owner, extraction, claims, findings, edits[], status (pending/approved/rejected) |
| AuditEntry | at, kind (extraction/edit), field_path, old, new |
| Record | id, pack, owner, claims (JSON), findings (JSON), model, prompt_version, approved_at, audit[] |

Tables: `records`, `audit_entries`, and `reviews` (FK record_id), mirroring the models above. Price history reads `claims` JSON through `Storage.list`.

Money: `Decimal` in schemas, serialized as strings in JSON. Dates are timezone-aware `datetime` in UTC at storage.
## Pipeline behavior
1. `start`: rate-limit check, transcribe audio if given, extract, verify, store a pending `Review` in `session`.
2. Extract: call `LLMClient` with the pack prompt and JSON schema. Validate with `pack.schema`. On failure retry up to 2 times, then raise `StageError("extract")`. Nothing is saved.
3. Verify: run every rule on the claims, with history from `Storage` for the same owner. Concatenate Findings. Rules never see the model.
4. `edit`: apply changes, record an `AuditEntry`, re-run verify.
5. `approve`: write the Record and audit trail in one transaction. `reject`: drop the pending Review.
## Theme
Each app has one `theme.json`: `{ mode: {plain, halloween}: { colors, fonts }, mascot: {idle, success, alert} }`. Mascot states are image paths. The web adapter exposes tokens as CSS variables. Errors always show a fixed icon and red color, outside theme control. The mascot is an original illustration. State is `alert` when any Finding exists, `success` when none, `idle` before a result.

## How the two apps plug in

**Receipt Checker** (`apps/receipt_checker`)
- Schema: store, currency (IDR or USD, default USD), date, items[name, quantity, unit_price, line_total], subtotal, tax, other_charges (optional, signed: service charge, discounts, rounding), total (all money `Decimal`).
- Rules in `rules.py`: `line_sum_matches_subtotal`, `subtotal_plus_tax_equals_total` (subtotal + tax + `other_charges`, null counts as zero), `qty_times_price_equals_line`, `possible_duplicate` (uses `ctx.history`), `unusual_price` (history median per item name), `implausible_date`. Amounts are rounded to the currency's minor unit (IDR 0 decimals, USD 2) with ROUND_HALF_UP before they are compared.
- Only IDR and USD are accepted. Any other currency fails schema validation, so the extract stage retries and then raises `StageError("extract")`, and nothing is saved. History of a different currency is never mixed into the duplicate or unusual-price rules, and a history record with no currency counts as USD.

**RepoNecromancer** (`apps/repo_necromancer`)
- Schema: `source` (function code), `description`, `claims[]` each with `id`, `statement`, `kind` (e.g. non_negative, idempotent, bounded, round_trip), and `params`.
- Extraction is the same Core call. The claims are the model's output.
- Rules are pure functions over the claims that check structure only (for example, unsupported claim kind, empty claim list), returning Findings.
- Claim checking uses `post_verify`, a pack-level function that Core calls after rules. It does three things: `testgen.py` turns each claim into a Hypothesis test from a fixed template per `kind`, `sandbox.py` runs the tests, and the result becomes Findings with the shrunk counterexample as evidence. The pass/fail decision comes from Hypothesis, not the model.
- Sandbox: tests run in a Docker container with no network, CPU, memory, and wall-time limits, a read-only filesystem, a temp working dir, and an output size cap. Config ALLOW_FREEFORM_CODE (default false). When false (public demo), only the bundled sample functions run. When true, Docker is required; if Docker is unavailable, free-form code is refused. There is no subprocess fallback.
- Wording never says "proved". Passing tests report "no counterexample found in N examples".

**Adding a third pack**: copy `packs/_template`, fill schema, prompt, rules, theme, and call `register`. Adapters select a pack by name.

## Adapters
- Adapters load a pack with `importlib.import_module("apps.<name>.pack")`, so the pack name maps to a package name.
- Web: FastAPI. Routes: `POST /{pack}/start`, `POST /review/{id}/edit`, `POST /review/{id}/approve`, `POST /review/{id}/reject`. Static page, mobile-first, with a photo input, text box, and a sample button that calls `start` with bundled sample data.
- Telegram: handlers map photo/text to `start`, and inline buttons to `approve`, `edit` (reply with `field=value`), and `reject`.
- Review ids are random tokens (secrets.token_urlsafe(16)). Adapters pass visitor_id to every pipeline call.
- Both only call the four pipeline functions. `visitor_id` is the IP (web) or chat id (Telegram).

## Configuration
Env vars only: `LLM_API_KEY`, `LLM_MODEL`, `DATABASE_URL` (default SQLite), `TELEGRAM_TOKEN`, `RATE_LIMIT_PER_VISITOR`, `RATE_LIMIT_PER_DAY`, `ALLOW_FREEFORM_CODE` (default false). `limits.py` counts requests in the database.

## Testing and Kiro setup
- Example tests plus Hypothesis tests for each rule, for example "adding tax to subtotal never yields a mismatch when equal".
- Core tests use a fake `LLMClient` and in-memory SQLite.
- Hook: on save of core/**/*.py and apps/**/rules.py, run pytest. Steering files: `code-style.md`, `schema-rules.md`, `money-and-time.md`.

## Assumptions
- Python 3.11+, Pydantic v2, FastAPI, SQLAlchemy, python-telegram-bot, and Hypothesis.
- One vision-capable LLM provider; `LLMClient` allows swapping.
- Audio transcription is optional, off by default.
- Public demo runs bundled samples only.
