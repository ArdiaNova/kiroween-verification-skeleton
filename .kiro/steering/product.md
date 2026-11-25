---
inclusion: always
---
# Product

Verification Skeleton: "Extract, verify, approve". A small, reusable Python skeleton that turns unstructured input (text, receipts, etc.) into structured claims, checks them with deterministic rules, and saves only what a human approves.

- The LLM only extracts. Pure rules produce Findings. A human approves before anything is stored.
- Each app plugs a Domain Pack into a generic Core.
- Current apps: `receipt_checker` (USD and IDR receipts, main demo). `repo_necromancer` is a stub.
- Adapters: web (FastAPI, mobile-first) and Telegram bot (stub).
- Hackathon project (Kiroween). Work in progress. Specs live in `.kiro/specs/verification-skeleton/`.
