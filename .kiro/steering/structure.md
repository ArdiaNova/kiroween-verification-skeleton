---
inclusion: always
---
# Structure

```
core/       Generic pipeline. No receipt or code-specific logic.
  pipeline.py (start/edit/approve/reject), transcribe.py (optional audio to text), config.py (context_from_env, client_from_env, live_context_from_env), theme.py, extract.py, verify.py, session.py,
  models.py, pack.py (DomainPack, register), llm.py (LLMClient protocol),
  edits.py, limits.py, errors.py (StageError), clock.py, storage/ (base, sqlalchemy_store)
packs/_template/   Starter Domain Pack to copy for new apps
apps/<app>/        Domain logic: pack.py, schema.py, prompt.md, rules.py, theme.json, samples/, tests/
  receipt_checker/ hints.py, samples/ (clean_*, planted_* JSON/TXT, generate.py, render_images.py, images/ PNG)
  repo_necromancer/ pack (schema, rules, prompt, theme); testgen.py, sandbox.py (+ sandbox_runner.py, sandbox/Dockerfile), postverify.py, samples/ (planted_*.py, .txt, .json)
adapters/web/      FastAPI app (app.py, inputs.py, replay.py, pages.py, erp.py) + static/ (index.html, app.js, style.css, ledger.js, ledger.css, erp.html, erp.js, erp.css, mascot/) + tests/
adapters/telegram/ bot.py (handlers, long polling), messages.py (text and edit parsing) + tests/
tests/             Core tests and fakes
docs/              Domain notes (e.g. Indonesia receipt tax)
.kiro/             specs/, steering/, hooks/
```

## Rules
- Flow: Adapter -> `core.pipeline` -> LLM extract -> pack rules (verify) -> review session -> storage on approve only.
- Domain logic goes only in `apps/` and `packs/`. `core/` stays generic.
- Apps and adapters import `core`. Never copy code between apps.
- A new app starts from `packs/_template/` and registers a `DomainPack`.
- App tests live in `apps/<app>/tests/`. Planted-error samples are named `planted_<rule>_<currency>`.
