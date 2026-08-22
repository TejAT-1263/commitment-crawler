# Commitment Crawler — 7-Day Setup Checklist
> Zero-to-live in 7 days. Every service below has a **free tier** that covers the MVP.

---

## Day 1 — Infrastructure Accounts (30–45 min)

### ✅ 1. Python environment
```bash
python3 --version        # Need 3.11+
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### ✅ 2. Supabase — Free database (500 MB, 2 projects)
1. Go to **https://supabase.com** → Sign up with GitHub
2. Click **New Project** → name it `commitment-crawler`
3. Note down: **Project URL** and **service_role key** (Settings → API)
4. Go to **SQL Editor → New Query** → paste `db/migrations/001_init.sql` → Run
5. Add to `.env`:
```
SUPABASE_URL=https://xxxx.supabase.co
SUPABASE_SERVICE_KEY=eyJ...
```

### ✅ 3. OpenRouter — Free LLM API
1. Go to **https://openrouter.ai** → Sign up
2. Dashboard → API Keys → Create Key
3. Free models (no credit card needed):
   - `meta-llama/llama-3.1-8b-instruct:free` ← **recommended**
   - `mistralai/mistral-7b-instruct:free`
4. Add to `.env`:
```
OPENROUTER_API_KEY=sk-or-xxxx
OPENROUTER_MODEL=meta-llama/llama-3.1-8b-instruct:free
```

---

## Day 2 — Slack App Setup (45–60 min)

### ✅ 4. Create your Slack App
1. Go to **https://api.slack.com/apps** → Create New App → **From scratch**
2. Name: `Commitment Crawler` | Pick your dev workspace

### ✅ 5. Configure OAuth Scopes
Go to **OAuth & Permissions → Scopes → Bot Token Scopes**, add:
- `channels:history` — read public channel messages
- `groups:history` — read private channel messages
- `im:history` — read DMs
- `mpim:history` — read multi-person DMs
- `chat:write` — send DMs
- `users:read` — resolve user display names

Click **Install to Workspace** → copy the **Bot User OAuth Token**

### ✅ 6. Get your Signing Secret
**Basic Information → App Credentials → Signing Secret** → copy it

Add to `.env`:
```
SLACK_BOT_TOKEN=xoxb-xxxx
SLACK_SIGNING_SECRET=xxxx
```

### ✅ 7. Subscribe to events (do this after ngrok is running — Day 3)
**Event Subscriptions → Enable Events**
- Request URL: `https://YOUR-NGROK.ngrok-free.app/webhooks/slack/events`
- Subscribe to bot events: `app_home_opened`, `app_context_changed`, `message.channels`, `message.groups`, `message.im`, `message.mpim`

**Interactivity & Shortcuts → Enable**
- Request URL: `https://YOUR-NGROK.ngrok-free.app/webhooks/slack/interact`

### ✅ 7a. Turn on the new Agent messaging experience
In **Agents**:
- Turn the feature on
- Choose the **Agent messaging experience** in the app's **Messages** tab flow
- Keep the **Messages tab** enabled in **App Home**

If you want to import a manifest instead of configuring the dashboard manually, start from [slack-app-manifest.example.yaml](/Users/tejthakar/Documents/Claude/Projects/Commitment%20Crawler/commitment-crawler/slack-app-manifest.example.yaml).

---

## Day 3 — Run it locally + expose via ngrok (30 min)

### ✅ 8. ngrok — Free HTTPS tunnel
1. Go to **https://ngrok.com** → Sign up (free, no credit card)
2. Install: `brew install ngrok` or download from the site
3. Authenticate: `ngrok config add-authtoken YOUR_TOKEN`
4. Run tunnel:
```bash
ngrok http 8000
```
5. Copy the `https://xxxx.ngrok-free.app` URL
6. Update `.env`:
```
APP_BASE_URL=https://xxxx.ngrok-free.app
```
7. Paste the URL into Slack's Event Subscriptions + Interactivity fields (Step 7 above)

### ✅ 9. Start the server
```bash
# Terminal 1 — ngrok
ngrok http 8000

# Terminal 2 — FastAPI
source .venv/bin/activate
uvicorn main:app --reload --port 8000
```
Open `http://localhost:8000/health` — should return `{"status": "healthy"}`

---

## Day 4 — Google Calendar via Composio (45 min)

### ✅ 10. Composio — Free tier (100 executions/month)
1. Go to **https://composio.dev** → Sign up
2. Dashboard → API Keys → Create
3. Add to `.env`:
```
COMPOSIO_API_KEY=xxxx
```

### ✅ 11. Connect your Google Calendar
```bash
# In your terminal (with venv active)
composio login
composio add google-calendar
```
This opens a browser OAuth flow. Authorise access.

---

## Day 5 — Observability with Logfire (15 min)

### ✅ 12. Pydantic Logfire — Free (30-day retention)
1. Go to **https://logfire.pydantic.dev** → Sign up with GitHub
2. Create a project → copy the write token
3. Add to `.env`:
```
LOGFIRE_TOKEN=xxxx
```
4. Now every `logfire.span()` in the code shows up in your dashboard in real-time.

---

## Day 6 — End-to-End Test (1–2 hours)

### ✅ 13. Manual integration test
1. Make sure ngrok + uvicorn are running
2. In your Slack workspace, send a test message in any channel the bot is in:
   ```
   "I'll send you the finalized contract by Thursday EOD"
   ```
3. Watch the uvicorn terminal logs — you should see extraction running
4. Check your Slack DMs — you should receive the one-tap confirmation card
5. Tap 👍 — a Google Calendar event should appear

### ✅ 14. Verify Supabase records
Go to Supabase Dashboard → Table Editor → `commitments` table
You should see the new record with `confirmed=true` and a `calendar_event_id`

---

## Day 7 — Deploy to Railway (30 min, stay on free tier)

### ✅ 15. Push to GitHub
```bash
cd commitment-crawler
git init
git add .
git commit -m "feat: initial commitment crawler scaffold"
# Create a new repo on github.com, then:
git remote add origin https://github.com/YOUR_USER/commitment-crawler.git
git push -u origin main
```

### ✅ 16. Deploy on Railway — Free ($5 credit/month, enough for MVP)
1. Go to **https://railway.app** → Sign up with GitHub
2. New Project → Deploy from GitHub Repo → select `commitment-crawler`
3. Add all environment variables (copy from `.env`) in **Variables** tab
4. Railway auto-detects Python/FastAPI and deploys
5. Copy your Railway URL (e.g. `https://commitment-crawler.up.railway.app`)
6. Update `APP_BASE_URL` in Railway Variables
7. Update Slack's Event Subscriptions + Interactivity URLs to the Railway URL

---

## Full Cost Breakdown

| Service | Free Tier | Upgrade Trigger |
|---|---|---|
| **Supabase** | 500 MB, 2 projects | >500 MB data |
| **OpenRouter** | Free models (rate-limited) | High volume → $5 credit |
| **Slack API** | Unlimited | Never (it's free) |
| **ngrok** | 1 tunnel, 40 req/min | Production → Railway |
| **Composio** | 100 executions/month | >100 calendar blocks |
| **Logfire** | 30-day retention | Long retention needs |
| **Railway** | $5/month credit | High traffic |
| **TOTAL** | **$0** for MVP | ~$10–15/mo at scale |

---

## Troubleshooting Quick Reference

| Problem | Fix |
|---|---|
| `403` on Slack webhook | Signing secret mismatch — double-check `.env` |
| `is_commitment` always false | Try a clearer test message; check OpenRouter key |
| Calendar event not created | Run `composio add google-calendar` again to re-auth |
| ngrok URL expired | Free ngrok URLs change on restart — update Slack URLs each time |
| Supabase insert failing | Check `service_role` key is used (not `anon` key) |
