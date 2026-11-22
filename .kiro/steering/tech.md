---
inclusion: always
---
# Tech

## Stack
- Python 3.11+, setuptools build (`pyproject.toml`), virtualenv at `.venv`
- Pydantic v2 (models, JSON schema for the LLM), SQLAlchemy 2 (SQLite default, PostgreSQL via `DATABASE_URL`), FastAPI, python-telegram-bot
- Dev: pytest, Hypothesis
- No new dependencies without asking first.

## Commands
```bash
.venv/bin/pip install -e ".[dev]"   # install
.venv/bin/pytest -q                 # all tests (testpaths: tests, apps, adapters)
.venv/bin/pytest apps/receipt_checker -q