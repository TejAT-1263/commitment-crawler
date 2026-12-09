# Contributing to Commitment Crawler

Thanks for helping out. Commitment Crawler is a FastAPI app with a Slack bot,
a small web dashboard (`static/`), and a Supabase (Postgres) database. It is
free and open source under the [MIT License](LICENSE).

## Local setup

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill it in (see below)
uvicorn main:app --reload --port 8000
```

`bash start.sh` does the same steps, creates `.env` from `.env.example` if it
is missing, and runs a quick live LLM check before starting the server.

Minimum `.env` values for a working bot: `SLACK_SIGNING_SECRET`,
`SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SUPABASE_URL`,
`SUPABASE_SERVICE_KEY`, `JWT_SECRET`, `ENCRYPTION_KEY`, an LLM key (for
example `OPENROUTER_API_KEY`), and `APP_BASE_URL`. Google Calendar needs
`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`; email, Gmail, WhatsApp and
Logfire are optional. Every setting is documented in `.env.example`.

### Database

Create a Supabase project, then run every file in `db/migrations/` in the
Supabase SQL editor in filename order. Where two files share a number, run
`002_multitenancy.sql` before `002_add_auth_billing.sql`, and
`003_analytics.sql` before `003_composio_column_rename.sql`.

The migrations are the schema history of the project. Some of them add
columns and tables from the time the project was a paid product (plan,
billing, promo-code and waitlist columns). The code no longer reads them;
they are kept so a fresh database matches existing deployments. Please add
new migrations rather than editing old ones.

### Slack app

1. Create an app at <https://api.slack.com/apps>, ideally from
   `slack-app-manifest.example.yaml` (replace `https://example.com` with your
   public URL).
2. Slack needs a public HTTPS URL. Locally, run a tunnel such as
   `ngrok http 8000` and set `APP_BASE_URL` to the tunnel URL.
3. Point the app at your server:
   - Event Subscriptions: `<APP_BASE_URL>/webhooks/slack/events`
   - Interactivity: `<APP_BASE_URL>/webhooks/slack/interact`
   - Slash command `/cc`: `<APP_BASE_URL>/webhooks/slack/commands`
   - OAuth redirect URL: `<APP_BASE_URL>/oauth/callback`
4. Sign up at `<APP_BASE_URL>/auth`, confirm your email (or mark the account
   verified in the `app_users` table if you have no email provider), then use
   "Add to Slack" on the dashboard.
5. `/invite @CommitmentCrawler` in a channel and post something like
   "I'll send the contract by Thursday EOD". You should get a private
   confirmation card.

Free tunnel URLs usually change on restart, so update `APP_BASE_URL` and the
Slack URLs when they do.

### Google Calendar

In Google Cloud, enable the Google Calendar API, create an OAuth client and
add `<APP_BASE_URL>/connect-calendar/callback` as a redirect URI (and
`<APP_BASE_URL>/connect-gmail/callback` if you use Gmail).

## Tests

```bash
pytest -q
```

The unit tests need no API keys and block outbound network access.
`tests/manual_integration_test.py` makes a real LLM call and is meant to be
run by hand.

Extraction quality has its own harness in `evals/` (it calls a real model and
uses tokens). Read `evals/LOOP.md` before changing the extraction prompt in
`services/extractor.py`:

```bash
python -m evals.test_extraction --split dev --only injection
```

## Project layout

| Path | What it is |
|---|---|
| `main.py` | App factory, middleware (CSP, CSRF origin check, body limit), router wiring |
| `config.py` | All settings, loaded from the environment / `.env` |
| `routers/` | HTTP routes: Slack webhooks, OAuth, auth API, admin, pages |
| `services/` | Extraction (LLM), calendar, notifications, scheduler jobs, email |
| `db/client.py` | Supabase queries |
| `static/` | Landing page, dashboard (`app.html`), auth and legal pages |
| `evals/` | Extraction evaluation harness and cases |

## Pull requests

- Keep changes focused; one fix or feature per PR.
- Run `pytest -q` before opening the PR and add a test for behaviour you
  change.
- Do not commit secrets. `.env` is gitignored; put new settings in
  `config.py` **and** `.env.example`.
- Pages must not use inline JavaScript: the Content-Security-Policy blocks
  it. Use the `data-click` / `data-input` pattern in `static/js/actions.js`.
- Report security issues privately to the maintainer rather than in a
  public issue.
