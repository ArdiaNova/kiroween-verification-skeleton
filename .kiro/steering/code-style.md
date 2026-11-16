---

inclusion: always

---

# Code style

- Python 3.11+, type hints on all functions, Pydantic v2 for models.

- /core is generic: no receipt-specific or code-specific logic. Domain logic lives only in apps/ and packs/.

- Apps import core. Never copy code between apps.

- Rules are pure functions: no network, no model calls, no database or file access, no calls to now(). Use the RuleContext.

- Pipeline failures raise StageError(stage, message). Never swallow errors.

- No new dependencies without asking first.

- Tests use pytest. Every rule has an example test and a Hypothesis property test. Core tests use a fake LLMClient.

- Code, comments, UI text, and README are in English.

- Keep functions short and files small so the core stays easy to read.
