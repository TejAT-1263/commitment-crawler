<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=Inter&weight=800&size=36&duration=3000&pause=1200&color=6366F1&center=true&vCenter=true&width=600&lines=Commitment+Crawler+AI;Never+drop+a+ball+again.;AI+accountability+for+Slack+teams." alt="Commitment Crawler" />

<br/>

**An AI agent that lives silently in your Slack, catches every commitment your team makes, and holds people accountable — automatically.**

No dashboards. No manual entry. No behaviour change required.

<br/>

[![Live](https://img.shields.io/badge/Live-commitment--crawler.up.railway.app-6366f1?style=for-the-badge&logo=railway&logoColor=white)](https://commitment-crawler-production.up.railway.app)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Slack](https://img.shields.io/badge/Slack-Bot-4A154B?style=for-the-badge&logo=slack&logoColor=white)](https://api.slack.com)
[![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)
[![License](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

<br/>

[**Live Demo**](https://commitment-crawler-production.up.railway.app) · [**Add to Slack**](https://commitment-crawler-production.up.railway.app/#pricing) · [**Docs**](#-api-endpoints) · [**Report Bug**](mailto:commitmentcrawler@gmail.com)

</div>

---

## What is this?

Every day, your team makes dozens of commitments in Slack that vanish into the feed.

> "I'll send you the proposal by Friday." → Friday arrives. Nobody followed up.

> "I'm on it." → It wasn't done. The client is waiting.

Commitment Crawler solves this by reading your Slack channels, extracting real commitments with an LLM, and sending a **private popup** to the person who made it — only visible to them, right in the channel.

One tap → calendar block created. Deadline passes without completion → automatic follow-up. Every Sunday → integrity scores sent to the whole team.

---

## How it works

```
User types in Slack channel
        │
        ▼
┌───────────────────────┐
│  Slack Events API     │  POST /webhooks/slack/events
│  (message received)   │
└───────────┬───────────┘
            │  background task (returns 200 immediately)
            ▼
┌───────────────────────┐
│  LLM Extractor        │  Groq / Llama 3.1 (8b → 70b fallback)
│  Confidence ≥ 75%?    │  Extracts: task, deadline, recipient, urgency
└───────────┬───────────┘
            │  is_commitment = True
            ▼
┌───────────────────────┐
│  Supabase DB          │  Upsert on (message_ts, user_id)
│  Insert commitment    │  Deduplication built-in
└───────────┬───────────┘
            │
            ▼
┌───────────────────────┐
│  Slack Ephemeral DM   │  chat_postEphemeral
│  "Block Calendar?"    │  Only visible to commitment author
│  [Confirm] [Dismiss]  │
└───────────┬───────────┘
            │  user taps Confirm
            ▼
┌───────────────────────┐
│  Google Calendar      │  via Composio OAuth
│  Focus block created  │  Title: clean action phrase
│                       │  Description: deadline + original quote
└───────────┬───────────┘
            │  30 min scheduler check
            ▼
┌───────────────────────┐
│  Accountability Loop  │  "Did you get this done?"
│  (if deadline passed) │  [Yes, done] [Push to tomorrow]
└───────────┬───────────┘
            │  every Sunday 6 PM UTC
            ▼
┌───────────────────────┐
│  Integrity Score DM   │  "You carried out 18/19 commitments.
│  sent to all users    │   Your score: 94%. One open loop: ..."
└───────────────────────┘
```

---

## Features

<table>
<tr>
<td>

### Core
| Feature | Status |
|---|---|
| AI commitment extraction | ✅ Live |
| Ephemeral in-channel popup | ✅ Live |
| Google Calendar blocking | ✅ Live |
| Accountability follow-ups | ✅ Live |
| Weekly integrity scores | ✅ Live |
| `/cc status` slash command | ✅ Live |
| `/cc week` slash command | ✅ Live |
| `/cc connect` slash command | ✅ Live |

</td>
<td>

### Platform
| Feature | Status |
|---|---|
| Multi-workspace (multi-tenant) | ✅ Live |
| Slack OAuth install flow | ✅ Live |
| Admin dashboard | ✅ Live |
| Privacy by design | ✅ Live |
| Message edit detection | ✅ Live |
| Gmail integration | 🔜 v2 |
| WhatsApp integration | 🔜 v2 |
| Outlook calendar | 🔜 Q3 2026 |

</td>
</tr>
</table>

---

## Architecture

```
commitment-crawler/
├── main.py                   # FastAPI entry point, lifespan, routers
├── config.py                 # Pydantic Settings (all env vars)
├── schemas/
│   └── commitment.py         # CommitmentExtraction + CommitmentRecord
├── routers/
│   ├── slack.py              # Events, Interactivity, Slash commands
│   ├── oauth.py              # Install callback, Calendar connect, Dashboard
│   ├── health.py             # /health liveness probe
│   ├── gmail.py              # Gmail polling webhook
│   ├── whatsapp.py           # WhatsApp Cloud API
│   └── pages.py              # Static HTML pages (legal, logo)
├── services/
│   ├── extractor.py          # LLM extraction engine (Groq / Llama 3.1)
│   ├── notifier.py           # Slack Block Kit confirmation DMs
│   ├── calendar.py           # Google Calendar via Composio
│   ├── integrity_score.py    # Sunday digest engine
│   ├── onboarder.py          # Admin + employee intro DMs
│   └── scheduler.py          # APScheduler (Gmail poll, accountability, digests)
├── db/
│   └── client.py             # Supabase query helpers (all org-scoped)
├── static/                   # Landing page, legal pages, logo.svg
└── tests/                    # 29 unit tests (see coverage below)
```

---

## Tech Stack

| Layer | Technology | Why |
|---|---|---|
| **API** | FastAPI + Uvicorn | Async-native, fast, auto-docs |
| **LLM** | Groq (Llama 3.1 8b → 70b fallback) | Sub-second inference, free tier |
| **Database** | Supabase (PostgreSQL) | Row-level security, real-time, managed |
| **Calendar** | Composio + Google Calendar API | OAuth handled, no credential management |
| **Messaging** | Slack SDK v3 | Async client, Block Kit, Events API v2 |
| **Scheduler** | APScheduler | In-process, no Redis/Celery needed |
| **Hosting** | Railway | Auto-deploy, managed TLS, zero-downtime |
| **Observability** | Logfire | Structured spans + error tracking |

---

## Test Coverage

> Run: `pytest tests/ -v` — no API keys required, all external deps mocked.

<details>
<summary><strong>29 tests across 4 files — click to expand</strong></summary>

### `test_extraction.py` — 8 tests
| Test | What it verifies |
|---|---|
| `test_extract_real_commitment` | Clear commitment → `is_commitment=True`, correct confidence |
| `test_extract_casual_message` | Casual chat → `is_commitment=False`, low confidence |
| `test_empty_message_returns_safe_default` | Empty string never hits LLM, returns safe default |
| `test_whitespace_only_message` | Whitespace-only string handled without LLM call |
| `test_model_fallback_on_error` | All models fail → safe default returned, no raise |
| `test_low_confidence_flagged_but_returned` | Extractor returns low-confidence results; threshold filtering is in the router |
| `test_few_shot_cases[*]` (×4) | The 4 few-shot examples from the system prompt match expected output |

### `test_slack_security.py` — 9 tests
| Test | What it verifies |
|---|---|
| `test_valid_signature_passes` | Correct HMAC-SHA256 signature accepted |
| `test_wrong_secret_fails` | Signature from wrong secret rejected |
| `test_tampered_body_fails` | Body modified after signing → rejected |
| `test_stale_timestamp_rejected` | Timestamp >5 min old → replay attack blocked |
| `test_future_timestamp_rejected` | Future timestamp → clock skew attack blocked |
| `test_empty_signature_fails` | Missing signature header → rejected |
| `test_signature_without_v0_prefix_fails` | Malformed signature format → rejected |
| `test_empty_body_valid_sig_passes` | Empty body with valid sig → passes (Slack sends these) |
| `test_unicode_body_handled` | Non-ASCII message bodies (emoji, CJK) handled correctly |

### `test_notifier.py` — 5 tests
| Test | What it verifies |
|---|---|
| `test_dm_sent_successfully` | Slack client called with correct `channel` |
| `test_dm_blocks_contain_task` | Task summary appears in Block Kit JSON |
| `test_dm_contains_confirm_and_dismiss_buttons` | Both action IDs present in blocks |
| `test_dm_fails_gracefully_on_slack_error` | Slack API exception → `False` returned, no raise |
| `test_followup_dm_sent` | Accountability DM includes `mark_completed` + `delay_commitment` buttons |

### `test_schemas.py` — 7 tests
| Test | What it verifies |
|---|---|
| `test_valid_commitment` | All fields populate correctly |
| `test_not_a_commitment` | `is_commitment=False` sets correct defaults |
| `test_confidence_score_bounds` | Pydantic rejects scores outside `[0.0, 1.0]` |
| `test_urgency_enum_values` | Enum values are `"high"`, `"medium"`, `"low"` |
| `test_invalid_urgency_raises` | Unknown urgency tier → `ValidationError` |
| `test_commitment_record_requires_user_fields` | `CommitmentRecord` default state is unconfirmed, uncompleted |
| `test_model_dump_serialises_enum` | Enum survives `model_dump()` for DB storage |

</details>

### Coverage gaps (known, planned for v2)
- `db/client.py` — all DB helpers (requires test DB or mocking)
- `services/calendar.py` — event title/description builders, start time resolution
- `services/integrity_score.py` — score calculation, DM blocks
- `services/onboarder.py` — admin DM, employee intro, calendar-connected DM
- `routers/slack.py` — full pipeline integration, interact endpoint, slash commands
- `routers/oauth.py` — OAuth code exchange, calendar callback

---

## Environment Variables

Copy `.env.example` to `.env` and fill in:

```env
# Slack (required)
SLACK_SIGNING_SECRET=
SLACK_BOT_TOKEN=
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=

# LLM — Groq (required)
GROQ_API_KEY=
GROQ_MODEL=llama-3.1-8b-instant

# Database — Supabase (required)
SUPABASE_URL=
SUPABASE_SERVICE_KEY=

# Calendar — Composio (required for calendar blocking)
COMPOSIO_API_KEY=

# App
APP_BASE_URL=https://your-railway-domain.up.railway.app
DASHBOARD_TOKEN=change-me-in-production
APP_ENV=production
```

---

## Running locally

```bash
# 1. Clone and install
git clone https://github.com/TejAT-1263/commitment-crawler
cd commitment-crawler
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Set up env
cp .env.example .env
# Fill in the values

# 3. Start
uvicorn main:app --reload --port 8000

# 4. Expose to Slack (use ngrok or similar)
ngrok http 8000
# Then update Slack app URLs to: https://YOUR-NGROK-URL/webhooks/slack/events
```

---

## Deployment (Railway)

```bash
# Install Railway CLI
brew install railway

# Login
railway login --browserless

# Link project and deploy
railway init --name commitment-crawler
railway up

# Set env vars
railway variables set GROQ_API_KEY=... SUPABASE_URL=... # etc.

# Get your domain
railway domain
```

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Landing page |
| `GET` | `/health` | Liveness probe |
| `POST` | `/webhooks/slack/events` | Slack Events API (messages) |
| `POST` | `/webhooks/slack/interact` | Button click payloads |
| `POST` | `/webhooks/slack/commands` | `/cc` slash commands |
| `GET` | `/oauth/callback` | Slack install OAuth callback |
| `GET` | `/connect-calendar` | Employee Google Calendar OAuth |
| `GET` | `/connect-calendar/callback` | Composio OAuth callback |
| `GET` | `/dashboard/{team_id}` | Admin monitoring dashboard |
| `POST` | `/webhooks/whatsapp/events` | WhatsApp Cloud API (future) |
| `GET` | `/privacy` | Privacy Policy |
| `GET` | `/terms` | Terms of Service |
| `GET` | `/security` | Security page |
| `GET` | `/about` | About page |
| `GET` | `/changelog` | Changelog |

---

## Slack App Configuration

After deploying, configure these URLs in your Slack app at [api.slack.com/apps](https://api.slack.com/apps):

| Section | Field | Value |
|---|---|---|
| **OAuth & Permissions** | Redirect URLs | `https://YOUR-DOMAIN/oauth/callback` |
| **Event Subscriptions** | Request URL | `https://YOUR-DOMAIN/webhooks/slack/events` |
| **Interactivity & Shortcuts** | Request URL | `https://YOUR-DOMAIN/webhooks/slack/interact` |
| **Slash Commands → /cc** | Request URL | `https://YOUR-DOMAIN/webhooks/slack/commands` |

**Required Bot Token Scopes:**
`app_mentions:read` `channels:history` `channels:read` `chat:write` `groups:history` `groups:read` `im:history` `im:read` `im:write` `mpim:history` `mpim:read` `mpim:write` `users:read` `commands`

---

## Database Schema

<details>
<summary><strong>Supabase tables — click to expand</strong></summary>

```sql
-- Organizations (one per Slack workspace)
CREATE TABLE organizations (
  id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slack_team_id       TEXT UNIQUE NOT NULL,
  slack_team_name     TEXT NOT NULL,
  bot_token           TEXT NOT NULL,
  admin_slack_user_id TEXT,
  confidence_threshold FLOAT DEFAULT 0.50,
  created_at          TIMESTAMPTZ DEFAULT now()
);

-- Users (one per person per workspace)
CREATE TABLE users (
  id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slack_user_id        TEXT NOT NULL,
  org_id               UUID REFERENCES organizations(id),
  display_name         TEXT DEFAULT '',
  calendar_connected   BOOLEAN DEFAULT FALSE,
  composio_entity_id   TEXT DEFAULT '',
  last_reminded_at     TIMESTAMPTZ,
  onboarded_at         TIMESTAMPTZ DEFAULT now(),
  UNIQUE(slack_user_id, org_id)
);

-- Commitments (one per detected promise)
CREATE TABLE commitments (
  id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id             TEXT NOT NULL,
  org_id              UUID REFERENCES organizations(id),
  channel_id          TEXT NOT NULL,
  message_ts          TEXT NOT NULL,
  task_summary        TEXT NOT NULL,
  deadline            TIMESTAMPTZ,
  recipient_identity  TEXT DEFAULT '',
  urgency_classification TEXT DEFAULT 'low',
  raw_context_snippet TEXT DEFAULT '',
  confidence_score    FLOAT DEFAULT 0.0,
  is_meeting          BOOLEAN DEFAULT FALSE,
  source_platform     TEXT DEFAULT 'slack',
  confirmed           BOOLEAN DEFAULT FALSE,
  completed           BOOLEAN DEFAULT FALSE,
  calendar_event_id   TEXT,
  created_at          TIMESTAMPTZ DEFAULT now(),
  UNIQUE(message_ts, user_id)
);
```

</details>

---

## Contributing

1. Fork the repo and create a feature branch
2. All new services need at least one unit test
3. Run `pytest tests/ -v` — all 29 must pass
4. Open a PR against `main`

---

## License

MIT — see [LICENSE](LICENSE)

---

<div align="center">

Built with ❤️ for teams that keep their word.

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/template)

</div>
