# Implementation Plan — AI Cold Email Outreach Platform

## Inspected existing functionality
- `build_emails.py`: 51 hardcoded startup rows, fixed Anuj Mishra `BODY`, greeting/classification helpers, CSV output.
- `send_emails.py`: reusable SMTP engine (`load_password`, `smtp_connect_and_login`, `build_message`, `send_with_retries`, `should_skip`, `mark_state`, `diagnose_smtp`, `build_report`), safety caps, dry-run default, no credential logging. Hardcoded personal defaults (`DEFAULT_SENDER`, `DEFAULT_RESUME`, test-message signature).
- `tests/test_send_emails.py`: mocked SMTP tests, password tests, CSV integrity checks.
- Personal artifacts (`.env` with live credentials, resume PDF, `emails*.csv`, state/log/report) are gitignored/untracked platform data.

## Migration decisions
1. Back up every original file to `.backup/pre_platform/` and archive the original personal run to `legacy/` (never deleted; never imported by platform code).
2. Generalize `send_emails.py` and `build_emails.py` to take all personal values from env/arguments; reuse `send_emails.py` helpers from the FastAPI email sender instead of duplicating SMTP retry/auth logic.
3. Update `tests/test_send_emails.py` to read archived CSV from `legacy/` and keep all original safety tests passing.

## Phases
- **Phase 1 — Backend foundation**: FastAPI app, config, SQLAlchemy models (users, sessions, profiles, resumes, drafts, contacts, campaigns, generated_emails, suppression, integrations, send_events), authentication, encryption, secure per-user storage, rate limiting.
- **Phase 2 — Content pipeline**: PDF validation/extraction, resume analysis (AI structured JSON + heuristic fallback), profile CRUD, cold email draft parsing, CSV/Excel/manual contact import with validation + duplicate detection + preview/commit.
- **Phase 3 — AI personalization**: configurable OpenAI/Anthropic/none providers, strict JSON validation, anti-fabrication guardrails, conservative template fallback, regeneration.
- **Phase 4 — Delivery & campaigns**: approval workflow, Gmail OAuth 2.0 (encrypted tokens, revoke, Gmail API send, reply detection), per-user SMTP integration, background campaign worker with pause/resume, rate limits, delays, suppression list, unsubscribe, persistent send state, safe retries.
- **Phase 5 — Analytics & API verification**: derived metrics distinguishing provider-accepted vs delivered vs bounced vs replied, full workflow integration tests with mocked AI and SMTP.
- **Phase 6 — Frontend**: React + Vite + Tailwind responsive SaaS UI covering onboarding, profile, resume, draft, contacts, AI settings, preview/approval, campaigns, analytics, integrations; frontend unit tests + lint.
- **Phase 7 — Docs & checks**: `.env.example`, README, install/run/test commands, full test/lint verification.
