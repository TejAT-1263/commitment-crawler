<div align="center">

<img src="static/n_logo.png" alt="Commitment Crawler" width="256" height="256" />

# Commitment Crawler

### Your team makes promises in Slack. This makes sure they get kept.

A self-hosted Slack bot that spots commitments like *"I'll send it by Friday"*, privately asks the person who made them if they want it on their calendar, and follows up if the deadline slips by.

[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Slack](https://img.shields.io/badge/Slack-Bot-4A154B?style=for-the-badge&logo=slack&logoColor=white)](https://api.slack.com)
[![Supabase](https://img.shields.io/badge/Supabase-Postgres-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)](https://supabase.com)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-6366f1?style=for-the-badge)](CONTRIBUTING.md)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Configuration](#configuration) · [Architecture](#architecture) · [Contributing](CONTRIBUTING.md)

</div>

---

## The problem

Somebody writes *"let me handle it"* in a busy thread. Two hours and 200 messages later, nobody remembers who said it. The deadline passes, and the client has to ask again.

Nobody dropped it on purpose. It just never left the thread.

Commitment Crawler sits in your channels and catches those moments as they happen. Nobody has to copy anything into a task manager, and nothing gets posted to the channel.

## What it does

| | |
|---|---|
| 🔍 **Detects** | Reads channel messages and uses an LLM to pull out the task, deadline, owner and urgency. Ordinary chat is ignored. |
| 🤫 **Asks privately** | Sends an ephemeral *"Block calendar?"* prompt that only the person who made the commitment can see. |
| 📅 **Blocks time** | One tap creates a Google Calendar event for the deadline, in the user's own timezone. If it's a meeting, it adds a Meet link. |
| ⏰ **Follows up** | Sends a reminder before the deadline and a private *"Did you get this done?"* after it. |
| 📊 **Scores the week** | Every Sunday, each person gets a private integrity score: commitments kept out of commitments made. |
| 🔒 **Stays private** | Nobody's commitments are shown to the rest of the team. `/cc privacy` lists exactly what is stored, and `/cc delete` wipes it. |

It also has optional Gmail and WhatsApp inputs, a small web dashboard and an admin panel.

## How it works

```mermaid
flowchart TD
    A[Message posted in Slack] -->|Events API, HMAC verified| B[FastAPI webhook<br/>returns 200 at once]
    B -->|background task| C[LLM extractor<br/>task, deadline, owner, confidence]
    C -->|below threshold| X[Ignored]
    C -->|commitment| D[(Supabase<br/>idempotent insert)]
    D --> E[Ephemeral prompt<br/>Block calendar?]
    E -->|Block| F[Google Calendar event<br/>user timezone, past-time guard]
    E -->|Not me| G[Dismissed, kept for evals]
    F --> H[Scheduler<br/>reminders + follow-up DMs]
    H --> I[Sunday integrity score DM]
```

**About the extractor.** Detection runs through any OpenAI-compatible endpoint (OpenRouter by default, with Groq, Together and a self-hosted Modal endpoint as options) and falls back down a chain of models if a call fails. Anything below the confidence floor (0.75 by default, adjustable per workspace) is dropped. Positives that land in the grey zone go to a stronger model for a second opinion. The prompt is versioned in `services/prompt_versions.py`, and there's an eval harness in `evals/` so you can measure a change before you ship it.

## Slash commands

| Command | What it does |
|---|---|
| `/cc status` | Your open commitments |
| `/cc week` | Your integrity score for the week |
| `/cc connect` | Connect your Google Calendar |
| `/cc disconnect` | Disconnect your Google Calendar |
| `/cc privacy` | Exactly what data is stored about you |
| `/cc delete` | Permanently delete all your data |
| `/cc help` | The help message |

## What you need

| | Required? | What it's for | Where to get it |
|---|---|---|---|
| **Python 3.11+** | Yes | Runs the app | [python.org](https://python.org) |
| **Supabase project** | Yes | Database. The app talks to Postgres through the Supabase API, so a bare Postgres server isn't enough. | [supabase.com](https://supabase.com) (the free tier is enough to try it) |
| **Slack app** | Yes | Reads messages and sends the private prompts. You need admin rights in a Slack workspace, or permission to install apps there. | [api.slack.com/apps](https://api.slack.com/apps) |
| **LLM API key** | Yes | Commitment detection. Works with any OpenAI-compatible endpoint; OpenRouter is the default. Usage is billed by your provider. | [openrouter.ai](https://openrouter.ai), or Groq or Together |
| **A public HTTPS URL** | Yes | Slack has to reach your webhooks. On your own machine, use a tunnel. | [ngrok](https://ngrok.com) or [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/) |
| **Google Cloud OAuth client** | Optional | Calendar blocking with `/cc connect` | [console.cloud.google.com](https://console.cloud.google.com) |
| **Resend or Brevo key** | Optional | Email for signup verification and password resets | [resend.com](https://resend.com) or [brevo.com](https://brevo.com) |
| **Gmail / WhatsApp / Logfire** | Optional | Extra inputs and tracing | See `.env.example` |

## Quick start

### 1. Install and start it

```bash
git clone https://github.com/TejAT-1263/commitment-crawler.git
cd commitment-crawler

python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Generate the two secrets and paste them into `.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"                                   # JWT_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   # ENCRYPTION_KEY
```

```bash
uvicorn main:app --reload --port 8000
```

Open `http://localhost:8000/health` to check it's running. Interactive API docs are at `/docs`. The app starts even before Slack and Supabase are filled in, so you can set them up one at a time.

### 2. Set up the database

1. Create a Supabase project. Under **Project Settings → API**, copy the project URL into `SUPABASE_URL` and the `service_role` key into `SUPABASE_SERVICE_KEY`.
2. Open the **SQL editor** and run every file in `db/migrations/` in filename order. Where two files share a number, run `002_multitenancy` before `002_add_auth_billing`, and `003_analytics` before `003_composio_column_rename`.

### 3. Get a public URL

Run `ngrok http 8000` (or `cloudflared tunnel --url http://localhost:8000`) and set `APP_BASE_URL` in `.env` to the https address it prints. Restart the app afterwards.

### 4. Create the Slack app

1. Go to [api.slack.com/apps](https://api.slack.com/apps), then **Create New App → From a manifest**.
2. Paste in `slack-app-manifest.example.yaml`. Replace every `https://example.com` with your `APP_BASE_URL`; this covers the events, interactivity, slash command and `/oauth/callback` redirect URLs.
3. From **Basic Information**, copy the signing secret, client ID and client secret into `.env`.
4. Restart the app, open `APP_BASE_URL`, and click **Add to Slack** to install it into your workspace.
5. Invite the bot to a channel (`/invite @Commitment Crawler`) and type something like *"I'll send the deck by Friday"*. You should get a private prompt.

### 5. Connect Google Calendar (optional)

1. In Google Cloud, enable the **Google Calendar API**, configure the OAuth consent screen, and create a **Web application** OAuth client.
2. Add `{APP_BASE_URL}/connect-calendar/callback` as an authorised redirect URI.
3. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and restart the app.
4. While the consent screen is in testing mode, add each user's Google account as a test user. Each user then runs `/cc connect`.

`bash start.sh` handles the install steps in one go and runs a quick live LLM check before starting the server.

### Deploying

It runs as one process with no Redis and no worker queue; the scheduler runs inside the app. A `Procfile` and `railway.toml` are included, so any host that runs `uvicorn main:app` will work. When `APP_ENV=production`, the app refuses to start if a required secret is missing or still set to its default.

## Configuration

Every setting is documented in [`.env.example`](.env.example). These are the ones you need:

| Variable | Why |
|---|---|
| `SLACK_SIGNING_SECRET` | Verifies every incoming Slack request |
| `SLACK_CLIENT_ID` / `SLACK_CLIENT_SECRET` | Workspace installs via OAuth |
| `SUPABASE_URL` / `SUPABASE_SERVICE_KEY` | Database |
| `OPENROUTER_API_KEY` (or `LLM_API_KEY`) | Commitment extraction |
| `JWT_SECRET` | Web dashboard sessions (at least 32 characters) |
| `ENCRYPTION_KEY` | Encrypts stored Google tokens at rest |
| `APP_BASE_URL` | Your public URL, used for OAuth redirects and CORS |
| `SUPERADMIN_EMAILS` | Who can open `/admin` |

These are optional: `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` for calendar, `RESEND_API_KEY` or `BREVO_API_KEY` for email, the `GMAIL_*` and `WHATSAPP_*` settings for extra inputs, and `LOGFIRE_TOKEN` for tracing.

## Architecture

```
commitment-crawler/
├── main.py              App entry: middleware, CSP, router mounting, startup checks
├── config.py            Typed settings loaded from .env (pydantic-settings)
├── security.py          Rate limiter and signed calendar-link tokens
├── routers/
│   ├── slack.py         /webhooks/slack/events, /interact, /commands
│   ├── oauth.py         Slack install, Google Calendar connect, team dashboard
│   ├── auth_api.py      Web signup, login, password reset, /api/me
│   ├── admin.py         /admin panel and monitoring
│   ├── gmail.py         Gmail connect (optional input)
│   ├── whatsapp.py      WhatsApp webhook (optional input)
│   ├── analytics.py     First-party event logging
│   ├── health.py        /health and admin debug tools
│   └── pages.py         Landing, legal and help pages
├── services/
│   ├── extractor.py     LLM extraction, fallback chain, cascade
│   ├── prompt_versions.py  Versioned extraction prompts
│   ├── calendar.py      Google Calendar events, timezones
│   ├── notifier.py      Ephemeral prompts and follow-up DMs
│   ├── onboarder.py     Welcome and onboarding DMs
│   ├── integrity_score.py  Weekly score and digest
│   ├── scheduler.py     APScheduler jobs
│   └── emailer.py       Transactional email (Resend or Brevo)
├── schemas/             Pydantic models for extractions and records
├── db/                  Supabase client and SQL migrations
├── evals/               Extraction eval harness and datasets
├── tests/               pytest suite
└── static/              Landing page, web app, legal pages
```

### Background jobs

| Job | When |
|---|---|
| Gmail inbox poll | Every 15 min |
| Pre-deadline reminders | Every 20 min |
| Follow-ups on passed deadlines | Every 30 min |
| Integrity score digest | Sundays, 18:00 UTC |
| Eval harvest from dismissed prompts | Mondays, 07:00 UTC |

## Security

- Every Slack and WhatsApp webhook checks its HMAC signature, and a request that fails is rejected.
- Google OAuth tokens are encrypted at rest, and production won't boot without `ENCRYPTION_KEY`.
- Every query is scoped to the workspace that sent the event, so each workspace's data stays separate.
- There's a strict Content Security Policy with no inline scripts, a CSRF origin check, and rate limiting on login, signup and slash commands.
- Users can view or delete everything stored about them from inside Slack.

If you find a vulnerability, please report it privately instead of opening a public issue.

## Testing

```bash
pytest -q                          # unit and security tests
python evals/test_extraction.py     # extraction evals (calls your LLM provider)
```

`evals/LOOP.md` describes the workflow for improving the extraction prompt safely.

## Contributing

Issues and pull requests are welcome. Good places to start:

- Make extraction better for languages other than English
- Add Microsoft Teams or Discord as an input
- Support Outlook calendars alongside Google
- Add harder cases to the eval set

Read [CONTRIBUTING.md](CONTRIBUTING.md) before you open a PR.

## License

[MIT](LICENSE) © 2026 Tej Thakar. Use it, fork it, self-host it, build on it.

<div align="center">
<br/>
<sub>If this saves your team a dropped ball, a ⭐ helps other people find it.</sub>
</div>
