# ColdReach AI — Multi-User Cold Email Outreach Platform

A reusable, multi-user web platform for AI-assisted, **approval-gated** cold email outreach. Each user uploads their own resume, writes their own cold email draft, imports their own contacts, reviews and approves personalized emails, and sends them through their own connected Gmail or SMTP account.

No sender identity, resume, email template, contact list, or credential is hardcoded in the platform.

---

## Features

| Stage | What it does |
| --- | --- |
| **Accounts** | Email/password signup, PBKDF2-HMAC-SHA256 password hashing, opaque bearer sessions, strict per-user data isolation, rate limiting. |
| **Profile & Resume** | PDF upload with size/page/type validation, text extraction (`pypdf`), AI or heuristic fact extraction, editable profile with review/correction, manual-only fallback if a PDF cannot be read. Private per-user file storage. |
| **Cold Email Draft** | Paste your own email plus purpose, target role, tone, important points, exact "do not change" phrases, and length. Structured parsing with conservative fallback. |
| **Contacts** | Manual entry or CSV/Excel upload with header normalization, email validation, duplicate detection, missing-information warnings, row-by-row preview before commit, plus a suppression list and one-click unsubscribe. |
| **Grounded Personalization** | Configurable OpenAI, Anthropic, or no-AI mode. AI output is checked against verified profile/resume facts; invented claims, URLs, and email addresses are stripped; protected phrases are preserved. Falls back to conservative templates when AI is unavailable or unsafe. |
| **Review & Approval** | Preview every generated email, edit subject/body, regenerate, approve/reject individually or in bulk. **Editing or regenerating resets approval to pending.** No unapproved email is ever sent. |
| **Sending** | Gmail OAuth 2.0 (encrypted tokens, revocable) or per-user SMTP with encrypted app password; optional resume PDF attachment, HTML/plain-text messages, invalid-recipient/auth/network handling, duplicate prevention, persistent send state, safe retries, daily limits and delays, pause/resume. |
| **Analytics** | Totals and per-campaign metrics explicitly distinguishing **accepted by provider** (not proof of delivery), **delivered** (only with a reliable signal), **bounced**, and **replied** (best-effort Gmail inbox matching). |

---

## Architecture

```
frontend/               React 18 + Vite + TypeScript + Tailwind CSS
  src/pages/            Landing, Auth, Profile, Resume, Draft, Contacts,
                        Campaigns (dashboard), Emails (review), Analytics,
                        Integrations
  src/api/client.ts     Typed API client with bearer-token handling
backend/app/
  main.py               FastAPI app, CORS, startup recovery, optional SPA serving
  config.py             Environment-driven settings (pydantic-settings)
  database.py, models.py, schemas.py
  security.py           Password hashing, Fernet encryption, tokens
  deps.py               Auth dependency, ownership checks, rate limiting
  storage.py            Per-user private storage: data/storage/<user_id>/<uuid>.pdf
  pdf_utils.py, imports.py
  ai/providers.py, ai/service.py   AI adapters + grounded personalization
  email_sender.py       SMTP/Gmail API delivery (reuses send_emails.py primitives)
  gmail_oauth.py        OAuth flow, token exchange/revocation, reply detection
  campaign_worker.py    Approval-gated background sender (limits, delays, pause)
  routers/              10 routers — 45 API paths (+ health and SPA catch-all)
send_emails.py, build_emails.py    Generalized standalone CLI helpers
tests/                  36 backend tests (mocked AI & email providers)
legacy/, .backup/       Archived original personal run (never imported by platform)
```

**Storage:** SQLite at `data/platform.db` by default; set `DATABASE_URL` for PostgreSQL (`psycopg[binary]`). Uploaded resumes are stored under `data/storage/<user_id>/` and served only to their owner.

**Security:** Secrets are never logged or returned by the API. OAuth tokens and SMTP app passwords are encrypted at rest with Fernet using `APP_ENCRYPTION_KEY` (derived from `SECRET_KEY` if unset). Keep `SECRET_KEY` stable so encrypted credentials remain readable across restarts.

---

## Environment variables

Copy `.env.example` to `.env` and fill in what you need.

```bash
cp .env.example .env
```

Generate stable keys:

```bash
python -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))"
python -c "from cryptography.fernet import Fernet; print('APP_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

Key groups (all documented in `.env.example`):

- **Required for production:** `SECRET_KEY`, `APP_ENCRYPTION_KEY`, `ENVIRONMENT=production`
- **Database/storage:** `DATABASE_URL`, `STORAGE_DIR`, `SESSION_TTL_HOURS`, `CORS_ORIGINS`
- **AI (optional):** `AI_PROVIDER` (`none` | `openai` | `anthropic`), `AI_MODEL`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `AI_TIMEOUT_SECONDS`, `AI_TEMPERATURE`. Users can also save their own key in **Account & Integrations**. Without a key, conservative template personalization is used.
- **Gmail OAuth 2.0 (optional):** `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `GOOGLE_OAUTH_SCOPES`. Register `http://localhost:8000/api/integrations/gmail/callback` as an authorized redirect URI in Google Cloud Console.
- **SMTP defaults:** `SMTP_HOST`, `SMTP_PORT`, `SMTP_MODE` (`starttls` | `ssl`), `SMTP_TIMEOUT`, `MIN_PASSWORD_LENGTH` — users supply their own email address and app password in the UI.
- **Sending safety:** `DEFAULT_DAILY_SEND_LIMIT`, `MAX_DAILY_SEND_LIMIT`, `DEFAULT_DELAY_SECONDS`, `MAX_RETRIES`, `UNSUBSCRIBE_BASE_URL`
- **Rate limits & uploads:** `RATE_LIMIT_AUTH_PER_MINUTE`, `RATE_LIMIT_API_PER_MINUTE`, `MAX_RESUME_SIZE_MB`, `MAX_CONTACTS_SIZE_MB`, `MAX_RESUME_PAGES`

> Note: the original personal `.env` was moved to `legacy/.env` and is not read by the platform. Do not copy credentials from it into the platform `.env`.

---

## Install, run & test

Requires **Python 3.10+** and **Node.js 18+**.

### 1. Backend setup

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                 # then edit .env
```

### 2. Frontend setup

```bash
cd frontend
npm install
cd ..
```

### 3. Run in development (two terminals)

```bash
# Terminal 1 — FastAPI on http://localhost:8000
source .venv/bin/activate
.venv/bin/uvicorn backend.app.main:app --reload --port 8000
```

```bash
# Terminal 2 — Vite on http://localhost:5173 (proxies /api to port 8000)
cd frontend
npm run dev
```

Open http://localhost:5173. API docs are at http://localhost:8000/docs.

### 4. Single-process production-style run

```bash
cd frontend && npm run build && cd ..
source .venv/bin/activate
.venv/bin/uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
```

FastAPI serves `frontend/dist` automatically when the build exists.

### 5. Tests & linting

```bash
# Backend: 36 tests with mocked AI and SMTP; no real emails are sent
.venv/bin/pytest -q tests/
.venv/bin/ruff check .

# Frontend: 5 tests, ESLint, production TypeScript/build check
cd frontend
npm test
npm run lint
npm run build
```

All tests use isolated temporary SQLite databases and storage directories and mock every external AI/email provider.

---

## Typical workflow

1. **Register / log in** at `/register` → `/login`.
2. **Account & Integrations**: connect Gmail OAuth 2.0 or an SMTP app password (and optionally an AI provider key).
3. **Resume & Analysis**: upload your PDF; review extracted facts in **User Profile** and correct anything wrong (or skip PDF and fill the profile manually).
4. **Cold Email Editor**: paste your own cold email and set purpose, target role, tone, important points, exact protected phrases, and desired length.
5. **Contact Import**: upload CSV/Excel (or add manually), review validation warnings and duplicates, commit selected rows.
6. **Campaign Dashboard**: choose a draft, optional resume attachment, contacts, AI provider, daily limit and delay; create the campaign to generate personalized emails.
7. **Review & Approve**: inspect, edit, regenerate, approve or reject each email. Sending only ever picks `approval_status = approved`.
8. **Send Approved** from the campaign; pause/resume or retry failed sends as needed.
9. **Analytics**: review provider-accepted, bounced, and replied counts; optionally check your connected Gmail inbox for replies.

---

## Limitations & compliance

- **Provider acceptance ≠ delivery.** Successful SMTP/Gmail API submission is recorded as `accepted_by_provider`, never as `delivered`. Only a reliable delivery signal would populate `delivered`; none is inferred.
- **Reply detection is best-effort** heuristic inbox matching via a connected Gmail OAuth account; always review flagged replies.
- **PDF extraction** works on text-based PDFs (max 10 MB / 30 pages). Scanned image PDFs are rejected with a clear error; manual profile entry is always available.
- **AI grounding is conservative**: any unverified claim, URL, or email address introduced by the model is stripped; if the result would be unsafe, the platform uses a conservative template derived only from your verified profile and draft.
- **Rate limits are in-memory per process**; use a shared limiter at the reverse proxy for multi-worker deployments.
- **Cold outreach compliance:** only contact people you have a lawful basis to email, honor opt-outs immediately (suppression list + one-click unsubscribe), include truthful sender information, and respect provider terms and applicable anti-spam laws (CAN-SPAM, GDPR, etc.). This tool intentionally contains no spam/evasion features.
- **Production checklist:** set strong stable `SECRET_KEY`/`APP_ENCRYPTION_KEY`, use PostgreSQL via `DATABASE_URL`, terminate TLS at a reverse proxy, set `ENVIRONMENT=production`, configure `CORS_ORIGINS`, `GOOGLE_REDIRECT_URI`, and `UNSUBSCRIBE_BASE_URL` to your public domain, back up the database and `STORAGE_DIR`, and run a single worker or coordinate rate limits across workers.
