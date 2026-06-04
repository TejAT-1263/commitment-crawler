<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=Inter&weight=800&size=36&duration=3000&pause=1200&color=6366F1&center=true&vCenter=true&width=600&lines=Commitment+Crawler+AI;Never+drop+a+ball+again.;AI+accountability+for+Slack+teams." alt="Commitment Crawler" />

<br/>

**A productivity bot that works alongside your Slack workflow, surfacing action items your team commits to and helping everyone follow through — automatically.**

No dashboards. No manual entry. No behaviour change required.

<br/>

[![Live](https://img.shields.io/badge/Live-commitment--crawler.up.railway.app-6366f1?style=for-the-badge&logo=railway&logoColor=white)](https://commitment-crawler-production.up.railway.app)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Slack](https://img.shields.io/badge/Slack-Bot-4A154B?style=for-the-badge&logo=slack&logoColor=white)](https://api.slack.com)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)

<br/>

[**Live Demo**](https://commitment-crawler-production.up.railway.app) · [**Add to Slack**](https://commitment-crawler-production.up.railway.app/#pricing) · [**API Docs**](#api-endpoint-reference) · [**Report Bug**](mailto:support@commitmentcrawler.com)

</div>

---

## What it does

Every day, teams make dozens of commitments in Slack that vanish into the feed.

> _"I'll send you the proposal by Friday."_ → Friday arrives. Nobody followed up.

> _"I'm on it."_ → It wasn't done. The client is waiting.

Commitment Crawler fixes this by:

1. **Listening** silently to Slack channels (and Gmail, WhatsApp) for commitment language
2. **Extracting** structured commitments with an LLM — task, deadline, recipient, urgency
3. **Confirming** with the person privately via a one-tap ephemeral popup (only they see it)
4. **Blocking** focus time on Google Calendar automatically when they confirm
5. **Following up** if the calendar block passes without resolution
6. **Scoring** each person's weekly commitment-kept rate every Sunday

---

## End-to-end flow

```
User types in Slack channel
        │
        ▼
┌─────────────────────────┐
│  Slack Events API       │  POST /webhooks/slack/events
│  HMAC-SHA256 verified   │  Returns 200 immediately
└───────────┬─────────────┘
            │  BackgroundTask
            ▼
┌─────────────────────────┐
│  LLM Extractor          │  Groq (llama-3.3-70b-versatile)
│  + conversation context │  Fetches prior 5 lines if ≤15 words
│  → CommitmentExtraction │  is_commitment, task, deadline, recipient...
└───────────┬─────────────┘
            │  confidence ≥ 0.50 AND is_commitment = True
            ▼
┌─────────────────────────┐
│  Supabase DB insert     │  Idempotency: UNIQUE(source_platform, message_ts)
│  CommitmentRecord saved │
└───────────┬─────────────┘
            │
            ▼
┌─────────────────────────┐
│  Ephemeral popup        │  chat_postEphemeral (only sender sees it)
│  "Block Calendar?"      │  Shows task summary + raw context snippet
│  [✅ Block] [❌ Not me] │
└───────────┬─────────────┘
            │  user taps "Block Calendar"
            │  (returns HTTP 200 immediately, all work in BackgroundTask)
            ▼
┌─────────────────────────┐
│  Idempotency check      │  If calendar_event_id already set → skip, return existing
│  Timezone-aware check   │  Convert deadline to user's IANA tz from Slack profile
│  Past-time guard        │  If deadline already passed → notify user, don't block
└───────────┬─────────────┘
            │  not a duplicate, not past
            ▼
┌─────────────────────────┐
│  Google Calendar        │  via Composio SDK
│  Focus block created    │  Meeting: AT stated time + Google Meet link + invite
│                         │  Task: 1 hour BEFORE deadline
└───────────┬─────────────┘
            │  every 30 min (APScheduler)
            ▼
┌─────────────────────────┐
│  Accountability loop    │  Expired calendar blocks → follow-up DM
│  "Did you get it done?" │  [Yes done] [Push to tomorrow]  (paid plans only)
└───────────┬─────────────┘
            │  every Sunday 6 PM UTC
            ▼
┌─────────────────────────┐
│  Integrity Score digest │  commitments kept / total = score %
│  DM sent to all users   │  Shows open loops + trend vs last week
└─────────────────────────┘
```

---

## Architecture

```
commitment-crawler/
│
├── main.py                    FastAPI app entry point, middleware, router mounting, lifespan
├── config.py                  Centralised settings — pydantic-settings reads .env
├── security.py                Shared: sliding-window rate limiter + HMAC calendar URL tokens
│
├── routers/
│   ├── slack.py               POST /webhooks/slack/events|interact|commands
│   ├── oauth.py               GET /oauth/callback · /connect-calendar · /dashboard
│   ├── auth_api.py            POST /api/auth/signup|login|forgot-password · GET /api/me
│   ├── billing.py             POST /api/billing/create-order|verify-payment|webhook|cancel
│   ├── waitlist.py            POST /waitlist · GET /admin/waitlist[/csv]
│   ├── admin.py               GET /admin · /admin/users (token-protected)
│   ├── pages.py               Static page routes: /privacy, /terms, /security, /about
│   ├── gmail.py               GET /connect-gmail · poll_all_gmail_accounts()
│   ├── whatsapp.py            POST /webhooks/whatsapp/events
│   └── health.py              GET /health
│
├── services/
│   ├── extractor.py           Groq LLM agent → CommitmentExtraction (Pydantic-AI)
│   ├── calendar.py            Google Calendar event creation via Composio SDK
│   ├── notifier.py            Slack ephemeral DMs, confirmation popups, accountability DMs
│   ├── onboarder.py           Admin welcome DM, employee intro DM, calendar connect prompts
│   ├── integrity_score.py     Weekly score calculation and Sunday digest DMs
│   └── scheduler.py           APScheduler jobs: Gmail poll, accountability, digest, plan expiry
│
├── schemas/
│   └── commitment.py          CommitmentExtraction and CommitmentRecord Pydantic models
│
├── db/
│   ├── client.py              All Supabase queries (async wrappers over supabase-py)
│   └── migrations/
│       ├── 001_init.sql       users, commitments, RLS, indexes
│       ├── 002_multitenancy.sql   organizations, gmail_tokens, integrity_scores
│       └── 002_add_auth_billing.sql   app_users, plan/billing columns
│
├── static/                    All frontend pages (served as FileResponse)
│   ├── waitlist.html          Public landing + waitlist signup (serves /)
│   ├── index.html             Full product landing (/product?token=...)
│   ├── auth.html              Sign in / Sign up (/auth)
│   ├── app.html               Authenticated web dashboard (/app)
│   ├── privacy.html, terms.html, security.html, about.html, changelog.html
│   └── logo-act.png, favicon.png, logo.svg
│
└── tests/
    ├── test_extraction.py     LLM extraction unit tests
    ├── test_slack_security.py HMAC signature verification tests
    ├── test_notifier.py       Slack DM block kit tests
    └── test_schemas.py        Pydantic schema validation tests
```

---

## Tech stack

| Layer | Technology | Notes |
|---|---|---|
| Web framework | FastAPI + Uvicorn | Async-native, auto-docs at `/docs` |
| AI extraction | Groq (llama-3.3-70b-versatile) via Pydantic-AI | Sub-second structured output |
| Calendar | Composio Google Calendar SDK | Handles OAuth token lifecycle per user |
| Messaging | Slack SDK v3 (AsyncWebClient) | Block Kit, Events API v2, ephemeral DMs |
| Database | Supabase (PostgreSQL) | Row-Level Security, service role key |
| Auth | python-jose (HS256 JWT) + bcrypt | Custom — no third-party auth dependency |
| Payments | Razorpay Standard Checkout + Subscriptions | HMAC-verified webhooks |
| Scheduler | APScheduler AsyncIOScheduler | In-process, no Redis or Celery needed |
| Observability | Logfire (Pydantic) | Structured spans + error tracking |
| Deployment | Railway | Single process, managed TLS, auto-deploy |

---

## Multi-tenant model

One deployment serves all Slack workspaces:

- Each workspace installs via `GET /oauth/callback` → one row created in `organizations` with its own encrypted `bot_token`
- Every Slack event carries `team_id` → we look up the org → use its stored bot token for all API calls
- All DB queries are scoped to `org_id` — zero cross-workspace data leakage
- Plan limits are enforced per org via `get_effective_plan(org)`

---

## Plan system

Four tiers, enforced at runtime:

| Plan | Users | Commitments/mo | Calendar blocking | Follow-ups | Integrity score |
|---|---|---|---|---|---|
| **Sandbox** | 1 | 10 | No | No | No |
| **Professional** | 1 | Unlimited | Yes | Yes | Yes |
| **Workspace** | Unlimited | Unlimited | Yes | Yes | Yes |
| **Self-hosted** | Unlimited | Unlimited | Yes | Yes | Yes |

`get_effective_plan(org)` enforces expiry: if `plan_expires_at` has passed, or `plan_status` is `past_due` or `canceled`, it returns `"sandbox"` regardless of what the `plan` column says.

**User-limit logic**: The limit only blocks _new_ users from joining. Existing registered users are never blocked — the check runs `get_user()` first and skips the limit entirely for anyone already in the DB.

---

## Auth system (web dashboard)

Custom JWT — no Supabase Auth, no Auth0, no third-party dependency.

### Account flow
1. `POST /api/auth/signup` — validates email + password (≥8 chars), bcrypt-hashes, creates `app_users` row, returns signed JWT
2. `POST /api/auth/login` — bcrypt-verifies password, returns JWT
3. `POST /api/auth/forgot-password` — logs the request, returns a message directing the user to email support (manual reset until a mail provider is integrated)
4. Frontend stores JWT in `localStorage`, sends as `Authorization: Bearer <token>` on every request
5. `GET /api/me` — decodes JWT, returns user + linked org + plan config + usage stats

### Token details
- Algorithm: HS256
- Secret: `JWT_SECRET` environment variable (must be set to a non-default value in production)
- Expiry: 30 days (configurable via `JWT_EXPIRY_DAYS`)

---

## Security

### Slack webhook verification
Every inbound Slack request is verified with `HMAC-SHA256(v0:<timestamp>:<body>, SLACK_SIGNING_SECRET)`. Requests with a timestamp older than 5 minutes are rejected to prevent replay attacks.

### Razorpay webhook verification
Every Razorpay webhook is verified with `HMAC-SHA256(body, RAZORPAY_WEBHOOK_SECRET)`. Signature mismatch → HTTP 400.

### Razorpay payment verification
After a Standard Checkout payment, the frontend sends `payment_id + order_id + signature`. The backend verifies `HMAC-SHA256(order_id|payment_id, RAZORPAY_KEY_SECRET)` before activating any plan.

### Calendar URL signing (`security.py`)
`/connect-calendar` links sent in Slack DMs carry a signed token:
```
/connect-calendar?user=U123&org=T456&token=<base64url HMAC token>
```
Token structure: `HMAC-SHA256(user_id|team_id|expiry_unix, JWT_SECRET)`, base64url-encoded, 24-hour expiry.  
The endpoint returns HTTP 403 for missing, tampered, or expired tokens — preventing anyone from triggering OAuth on another user's behalf.

### Rate limiting (`security.py`)
Sliding-window in-memory rate limiter (resets on process restart — sufficient for MVP):

| Endpoint | Limit | Window |
|---|---|---|
| `POST /api/auth/login` | 10 attempts | 15 minutes |
| `POST /api/auth/signup` | 5 attempts | 1 hour |
| `POST /api/auth/forgot-password` | 3 attempts | 1 hour |
| `POST /waitlist` | 5 attempts | 1 hour |

### Request body size cap
`BodySizeLimitMiddleware` in `main.py` rejects any request with `Content-Length > 1 MB` (HTTP 413).

### Security headers (every response)
```
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
Content-Security-Policy: default-src 'self'; ...
Strict-Transport-Security: max-age=31536000; includeSubDomains
```

### Admin token delivery
`/admin`, `/admin/users`, `/admin/waitlist` accept the dashboard token via:
- `Authorization: Bearer TOKEN` header — preferred, does not appear in Railway logs
- `?token=TOKEN` query string — accepted for backward compatibility

### Production startup guard
On `APP_ENV=production`, the server refuses to start if:
- `JWT_SECRET` or `DASHBOARD_TOKEN` are still set to their placeholder defaults
- `GROQ_API_KEY` is missing
- `SUPABASE_URL` or `SUPABASE_SERVICE_KEY` are missing

---

## Background jobs

| Job | Schedule | What it does |
|---|---|---|
| Gmail poll | Every 15 min | Fetches new sent emails from all connected Gmail accounts and runs extraction |
| Accountability loops | Every 30 min | Finds unresolved commitments past their calendar block end time, sends follow-up DM (paid only) |
| Sunday integrity digest | Sunday 6 PM UTC | Calculates score (completed/total) per user and DMs it to everyone |
| Plan expiry check | Daily 2 AM UTC | Downgrades orgs whose `plan_expires_at` has passed to sandbox, DMs Slack admin |

All jobs run inside the FastAPI process via `APScheduler AsyncIOScheduler`. No Redis, no Celery, no separate worker.

---

## Billing (Razorpay)

### Standard Checkout (active — works with test keys)
1. Frontend calls `POST /api/billing/create-order` with `{ "plan": "professional" }`
2. Backend creates Razorpay Order, returns `order_id + amount + currency + key_id`
3. Frontend opens Razorpay Checkout popup with `order_id`
4. On success: frontend calls `POST /api/billing/verify-payment` with `payment_id + order_id + signature`
5. Backend verifies HMAC-SHA256, sets `plan=professional, plan_status=active, plan_expires_at=now+31d`

### Subscription (recurring — requires plan IDs configured in Razorpay dashboard)
1. `POST /api/billing/create-subscription` → Razorpay subscription created, `subscription_id` stored on org
2. Frontend opens checkout with `subscription_id`
3. Razorpay fires webhook events → handled at `POST /api/billing/webhook`

### Webhook events handled

| Event | Action |
|---|---|
| `subscription.activated` | Set active, record billing period end |
| `subscription.charged` | Extend `plan_expires_at` (renewal succeeded) |
| `subscription.cancelled` | Set `plan_status=canceled`, stays active until period end |
| `subscription.halted` | Payment failed 3+ times → immediate sandbox downgrade |
| `invoice.payment_failed` | Set `plan_status=past_due` → sandbox enforced |

---

## Database schema

Run migrations in Supabase SQL Editor in this order: `001_init.sql` → `002_multitenancy.sql` → `002_add_auth_billing.sql`.

All tables have Row-Level Security enabled. The service role key used by the app bypasses RLS. No public/anon key access.

### `organizations`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `slack_team_id` | TEXT UNIQUE | Workspace identifier |
| `slack_team_name` | TEXT | |
| `bot_token` | TEXT | Per-workspace OAuth bot token |
| `admin_slack_user_id` | TEXT | Who installed the app |
| `plan` | TEXT | sandbox / professional / workspace / self_hosted |
| `plan_status` | TEXT | active / trialing / past_due / canceled |
| `plan_expires_at` | TIMESTAMPTZ | NULL = no expiry |
| `admin_user_id` | UUID | FK → app_users (web dashboard account) |
| `admin_email` | TEXT | Used to link web account before Slack install |
| `razorpay_subscription_id` | TEXT | Used to match inbound billing webhooks |
| `confidence_threshold` | FLOAT | Default 0.50 — minimum confidence to trigger popup |

### `users`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `slack_user_id` | TEXT | |
| `org_id` | UUID | FK → organizations |
| `composio_entity` | TEXT | `slack_USERID_TEAMID` — Composio entity for calendar auth |
| `calendar_connected` | BOOLEAN | True after Google Calendar OAuth completes |
| `last_reminded_at` | TIMESTAMPTZ | Throttle calendar re-prompts to once per week |
| `UNIQUE(slack_user_id, org_id)` | | One record per user per workspace |

### `commitments`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | TEXT | Slack user ID of sender |
| `org_id` | UUID | FK → organizations |
| `channel_id` | TEXT | Where commitment was made |
| `message_ts` | TEXT | Slack message timestamp (globally unique per workspace) |
| `source_platform` | TEXT | slack / whatsapp / gmail |
| `task_summary` | TEXT | LLM-extracted action phrase (≤8 words) |
| `deadline` | TIMESTAMPTZ | Extracted deadline stored as wall-clock UTC |
| `recipient_identity` | TEXT | Name of person owed the commitment |
| `urgency_classification` | TEXT | high / medium / low |
| `raw_context_snippet` | TEXT | Exact trigger phrase, shown in popup |
| `is_meeting` | BOOLEAN | True for calls/syncs, False for async deliverables |
| `confidence_score` | FLOAT | 0.0 – 1.0 |
| `confirmed` | BOOLEAN | True when user taps "Block Calendar" |
| `completed` | BOOLEAN | True when user marks done |
| `calendar_event_id` | TEXT | Google Calendar event ID after blocking |
| `UNIQUE(source_platform, message_ts)` | | Prevents double-processing |

### `app_users`
| Column | Type | Notes |
|---|---|---|
| `id` | UUID | PK |
| `email` | TEXT UNIQUE | |
| `hashed_password` | TEXT | bcrypt hash |
| `full_name` | TEXT | |
| `last_login_at` | TIMESTAMPTZ | Updated on every successful login |

### `integrity_scores`
| Column | Type | Notes |
|---|---|---|
| `org_id` | UUID | |
| `user_id` | TEXT | Slack user ID |
| `week_start` | DATE | ISO date of Sunday |
| `total` | INT | Commitments made that week |
| `completed` | INT | Completed by the deadline |
| `score` | FLOAT | Generated: `completed/total` (1.0 if total=0) |
| `UNIQUE(org_id, user_id, week_start)` | | One row per user per week |

### `gmail_tokens`
| Column | Type | Notes |
|---|---|---|
| `user_id` | UUID | FK → users |
| `org_id` | UUID | |
| `refresh_token` | TEXT | Google OAuth refresh token |
| `last_history_id` | TEXT | Gmail API history ID for incremental sync |

---

## API endpoint reference

### Public / auth
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/` | None | Waitlist landing page |
| `GET` | `/health` | None | Liveness probe |
| `GET` | `/auth` | None | Sign in / sign up page |
| `GET` | `/app` | None (JWT checked client-side) | Dashboard page |
| `POST` | `/api/auth/signup` | None | Create account, returns JWT |
| `POST` | `/api/auth/login` | None | Returns JWT |
| `POST` | `/api/auth/forgot-password` | None | Logs reset request |
| `GET` | `/api/me` | JWT | Current user + org + plan + usage |

### Billing
| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/billing/create-order` | JWT | Create Razorpay order |
| `POST` | `/api/billing/verify-payment` | JWT | Verify HMAC + activate plan |
| `POST` | `/api/billing/create-subscription` | JWT | Create recurring subscription |
| `POST` | `/api/billing/cancel` | JWT | Cancel subscription |
| `POST` | `/api/billing/webhook` | HMAC sig | Razorpay lifecycle events |

### Slack
| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/webhooks/slack/events` | HMAC sig | Slack Events API |
| `POST` | `/webhooks/slack/interact` | HMAC sig | Button clicks |
| `POST` | `/webhooks/slack/commands` | HMAC sig | `/cc` slash commands |

### OAuth / calendar
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/oauth/callback` | None | Slack app install |
| `GET` | `/connect-calendar` | HMAC token | Composio Google Calendar OAuth |
| `GET` | `/connect-calendar/callback` | None | Post-OAuth callback |

### Admin (token-protected)
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/admin` | Token | Traffic + waitlist dashboard |
| `GET` | `/admin/users` | Token | All orgs + users + plans |
| `GET` | `/admin/waitlist` | Token | Waitlist table |
| `GET` | `/admin/waitlist/csv` | Token | CSV export |

---

## Slash commands

| Command | What it does |
|---|---|
| `/cc status` | Your open (unresolved) commitments |
| `/cc week` | Your integrity score for the current week |
| `/cc connect` | Get a new Google Calendar connect link (signed, 24h expiry) |
| `/cc upgrade` | Your current plan + upgrade options |
| `/cc help` | All available commands |

---

## Calendar blocking logic

### Meeting vs task detection
The LLM sets `is_meeting=True` for synchronous commitments ("let's sync", "jump on a call", "catch up tomorrow"). The calendar module creates different events for each type:

| Type | Calendar event placement | Duration | Google Meet | Attendees |
|---|---|---|---|---|
| **Meeting** | At the stated time | 30 min | Yes | Recipient (if email found) |
| **Task** | 1 hour before deadline | 30–60 min (by urgency) | No | None |

### When there is no deadline
Falls back by urgency:
- HIGH → 2 hours from now
- MEDIUM → tomorrow at 9 AM
- LOW → 3 days from now at 9 AM

### Past-time guard
Before blocking, the deadline is converted from its stored "wall-clock UTC" to the user's actual IANA timezone (fetched from their Slack profile). If the converted local time is already in the past, the user is notified and no calendar event is created.

### Idempotency
At the start of `schedule_commitment_block()`, if `calendar_event_id` is already set on the commitment record, the existing event ID is returned and no new event is created. This prevents duplicate events from double-tapping the confirmation button.

---

## Rescheduling detection

When a user posts a reschedule message like _"actually make it 5 PM instead"_, the extractor:
1. Fetches the prior 5 messages of conversation context (context threshold: ≤15 words triggers this)
2. Uses the LLM to extract the original topic from context as `task_summary` (not the rescheduling message itself)
3. Uses the original message as `raw_context_snippet` so the confirmation popup shows the real meeting context
4. Updates the deadline to the new time

This means the calendar event title will read _"Meet to discuss Q2 roadmap"_ not _"Reschedule to 5 PM"_.

---

## Onboarding flows

### When a workspace installs the Slack app
Admin receives a welcome DM explaining:
- How to invite the bot to channels (`/invite @CommitmentCrawler`)
- What each plan includes
- Privacy details (what data is stored, what isn't)

### When a new employee makes their first commitment
They receive an intro DM in context — _"Hey, I just caught something you said in #general..."_ — with a signed Google Calendar connect button (paid plans) or a plain confirmation walkthrough (sandbox).

Calendar connect prompts are throttled to once per week per user to avoid spamming.

---

## Environment variables

Copy `.env.example` to `.env`. All variables with their setup instructions are documented there.

| Variable | Required | Notes |
|---|---|---|
| `APP_ENV` | Yes | `development` or `production` |
| `APP_BASE_URL` | Yes | ngrok URL locally, Railway URL in production |
| `JWT_SECRET` | **Must change** | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DASHBOARD_TOKEN` | **Must change** | Admin dashboard access token |
| `SLACK_SIGNING_SECRET` | Yes | From Slack app Basic Information |
| `SLACK_CLIENT_ID` | Yes | From Slack app Basic Information |
| `SLACK_CLIENT_SECRET` | Yes | From Slack app Basic Information |
| `SLACK_BOT_TOKEN` | Dev only | Single-workspace fallback; production uses per-org tokens from DB |
| `GROQ_API_KEY` | Yes | From console.groq.com |
| `GROQ_MODEL` | Optional | Default: `llama-3.1-8b-instant` |
| `SUPABASE_URL` | Yes | Project Settings → API |
| `SUPABASE_SERVICE_KEY` | Yes | Service role key — never expose publicly |
| `COMPOSIO_API_KEY` | Yes (calendar) | From app.composio.dev |
| `RAZORPAY_KEY_ID` | Yes (billing) | Public key — safe for frontend |
| `RAZORPAY_KEY_SECRET` | Yes (billing) | Private — never expose |
| `RAZORPAY_WEBHOOK_SECRET` | Yes (billing) | From Razorpay dashboard → Webhooks |
| `RAZORPAY_PLAN_PROFESSIONAL` | Subscription billing | `plan_xxx` from Razorpay dashboard |
| `RAZORPAY_PLAN_WORKSPACE` | Subscription billing | |
| `RAZORPAY_PLAN_SELF_HOSTED` | Subscription billing | |
| `LOGFIRE_TOKEN` | Optional | Pydantic Logfire observability |

---

## Local development

```bash
# 1. Clone + create virtualenv
git clone https://github.com/TejAT-1263/commitment-crawler
cd commitment-crawler
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Set env vars
cp .env.example .env
# Fill in at minimum: SLACK_*, GROQ_API_KEY, SUPABASE_*

# 3. Run database migrations
# In Supabase SQL Editor, run in order:
#   db/migrations/001_init.sql
#   db/migrations/002_multitenancy.sql
#   db/migrations/002_add_auth_billing.sql

# 4. Start the server
uvicorn main:app --reload --port 8000

# 5. Expose to Slack (needs a public HTTPS URL)
ngrok http 8000
# Update APP_BASE_URL in .env to your ngrok URL

# 6. In your Slack app settings (api.slack.com/apps):
#   Event Subscriptions  → https://<ngrok>/webhooks/slack/events
#   Interactivity        → https://<ngrok>/webhooks/slack/interact
#   Slash Commands (/cc) → https://<ngrok>/webhooks/slack/commands
#   OAuth Redirect URL   → https://<ngrok>/oauth/callback

# 7. Run tests (no API keys needed)
pytest tests/ -v
```

---

## Deployment (Railway)

The app runs as a single process. No worker, no queue, no Redis.

```bash
# Procfile (already in repo)
web: uvicorn main:app --host 0.0.0.0 --port $PORT
```

**Before deploying:**

1. Generate real secrets:
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
2. Set all env vars in Railway dashboard — `APP_ENV=production` will block startup if any required secrets are missing or still at default values
3. In Composio dashboard: remove any IP allowlist restriction — Railway's outbound IPs change on every deploy
4. Update all Slack app URLs to the Railway domain

**After deploying**, update:
- `APP_BASE_URL` → Railway public domain
- Slack app Event Subscriptions, Interactivity, Slash Commands, OAuth Redirect URLs

---

## Slack app required scopes

**Bot Token Scopes:**
```
app_mentions:read  channels:history  channels:read  chat:write
groups:history  groups:read  im:history  im:read  im:write
mpim:history  mpim:read  mpim:write  users:read  users:read.email  commands
```

---

## Tests

Run with: `pytest tests/ -v` — no API keys required, all external dependencies mocked.

| File | Tests | Covers |
|---|---|---|
| `test_extraction.py` | 8 | LLM commitment detection accuracy, few-shot cases, fallback behaviour |
| `test_slack_security.py` | 9 | HMAC signature verification, replay attack prevention, clock skew |
| `test_notifier.py` | 5 | Slack Block Kit DM format, button action IDs, graceful error handling |
| `test_schemas.py` | 7 | Pydantic model validation, confidence bounds, urgency enum |

Known coverage gaps (planned for v2): `db/client.py`, `services/calendar.py`, `services/integrity_score.py`, all routers integration.

---

## Key design decisions

**Why Groq instead of OpenAI?**  
Free tier covers MVP volume. `llama-3.3-70b-versatile` has high structured-output accuracy for short conversational text. Model is configurable via `GROQ_MODEL`.

**Why Composio for Google Calendar?**  
Composio handles per-user OAuth token storage and refresh. Without it, we'd need to manage Google OAuth credentials ourselves for every user — non-trivial at scale.

**Why no Redis/Celery?**  
APScheduler runs inside the FastAPI process. For single-instance Railway deployment this is sufficient and dramatically simpler. Migrate to an external queue if the app scales to multiple instances.

**Why deadlines are stored as wall-clock UTC?**  
The LLM extracts _"5 PM"_ without knowing the user's timezone. We store this naive time tagged as UTC. The past-time check converts using the user's real IANA timezone from their Slack profile. Root fix (pass timezone to extractor) is a v2 item.

**Why ephemeral messages over DMs for confirmations?**  
Ephemeral messages appear in the exact channel where the commitment was made, giving the user direct context. The trade-off is that ephemeral messages can't be updated via HTTP response body — we use `response_url` for all state changes (loading state, final result) since it's the only reliable update mechanism for ephemeral messages.

**Why return HTTP 200 immediately on button clicks?**  
Slack requires an acknowledgement within 3 seconds or it retries. Calendar blocking via Composio can take 3–8 seconds. Solution: return HTTP 200 immediately, run all work in a `BackgroundTasks` function, post updates via `response_url`.

---

<div align="center">

Built for teams that keep their word.

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/template)

</div>
