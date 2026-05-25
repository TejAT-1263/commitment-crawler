# Commitment Crawler — Operations Runbook

This document covers day-to-day operations: how to check health, restart the
service, roll back a bad deploy, investigate incidents, and escalate.

---

## Quick-reference

| What                     | How                                                                |
|--------------------------|--------------------------------------------------------------------|
| Health check             | `GET /health` — returns 200 + JSON; 503 means DB or scheduler down |
| Restart service          | Railway dashboard → Deployments → Redeploy (or `railway up`)       |
| View live logs           | Railway dashboard → Logs tab, or `railway logs --tail`             |
| Set env var              | `railway variables set KEY=VALUE`                                  |
| Open Supabase SQL editor | supabase.com → Project → SQL editor                               |
| Logfire traces           | logfire.pydantic.dev → your project                               |

---

## 1. Health check

```
GET https://your-app.railway.app/health
```

**Healthy response (200):**
```json
{
  "status": "healthy",
  "timestamp": "2026-05-24T10:00:00Z",
  "checks": {
    "scheduler": "ok",
    "database": "ok"
  }
}
```

**Degraded response (503):**
```json
{
  "status": "degraded",
  "checks": {
    "scheduler": "stopped",
    "database": "ok"
  }
}
```

If `scheduler` is `"stopped"`: restart the service (scheduler starts in
lifespan). If `database` has an error: check Supabase dashboard for outage.

---

## 2. Restart the service

**Railway (production):**
```bash
railway up           # re-deploy from current local code
# — or —
# Railway dashboard → your project → Deployments → ⋮ → Redeploy
```

The service restarts cleanly. APScheduler jobs resume automatically on startup.

---

## 3. Roll back a deployment

Railway keeps the last N deployments.

1. Railway dashboard → project → **Deployments** tab
2. Find the last known-good deployment
3. Click **⋮ → Redeploy**

Alternatively with git:
```bash
git revert HEAD      # revert bad commit
git push             # triggers Railway auto-deploy
```

---

## 4. View logs

```bash
railway logs --tail        # stream live
railway logs --since 1h    # last hour
```

Or use the Railway dashboard **Logs** tab. Filter by keyword:
- `[pipeline]` — Slack message processing
- `[calendar]` — Composio calendar calls
- `[db]` — database operations
- `[billing]` — Razorpay webhooks
- `FAILED` or `ERROR` — any failure

---

## 5. Environment variables

All secrets are set via Railway env vars — never commit them to git.

```bash
railway variables                          # list all
railway variables set KEY=VALUE            # set / update one
railway variables set KEY=VALUE KEY2=VAL2  # set multiple
```

**Critical vars** (service won't start without these in production):
- `JWT_SECRET` — must be a 64-char hex string
- `GROQ_API_KEY` — LLM inference
- `SUPABASE_URL` + `SUPABASE_SERVICE_KEY` — database
- `SLACK_SIGNING_SECRET` — webhook signature verification
- `RAZORPAY_KEY_ID` + `RAZORPAY_KEY_SECRET` + `RAZORPAY_WEBHOOK_SECRET` — billing

---

## 6. Common incidents and fixes

### 6a. Slack messages not being detected

1. Check Railway logs for `[pipeline]` entries.
2. If missing: Slack isn't delivering events — check Slack API dashboard,
   Event Subscriptions → verify the request URL is responding.
3. If present but no extraction: LLM returned `is_commitment=false`. Check
   `GROQ_API_KEY` is set and Groq console shows requests.
4. If "ORG NOT FOUND": the workspace hasn't been installed. Have the admin
   re-install via the OAuth link.

### 6b. Calendar blocking not working

1. Check `/health` — scheduler and DB should be ok.
2. Check user has `calendar_connected=true` in Supabase `users` table.
3. Check `composio_entity_id` is not null/empty.
4. Check Railway logs for `[calendar]` entries — look for `Composio returned
   successful=false`.
5. Have user reconnect: `/cc connect` in Slack.
6. If Composio is down: check status.composio.dev.

### 6c. Gmail not being scanned

1. Check `gmail_tokens` table — `is_valid` should be `true`.
2. If `is_valid=false`: token was revoked. User was DM'd — they need to
   reconnect via the link in the Slack DM.
3. Check scheduler is running (`/health`).
4. Check `last_history_id` is updating after each poll.

### 6d. Billing webhook not processing

1. Check Railway logs for `[billing]` entries.
2. Verify `RAZORPAY_WEBHOOK_SECRET` matches the secret in Razorpay dashboard.
3. Verify the webhook URL in Razorpay points to `https://your-app/webhooks/razorpay`.
4. Check Razorpay dashboard → Webhooks → Failed deliveries for error details.
5. To manually activate a plan: update `plan` and `plan_status` directly in
   Supabase `organizations` table.

### 6e. Password reset emails not arriving

1. Check `RESEND_API_KEY` is set and valid.
2. Check Resend dashboard → Logs for delivery failures.
3. Check `password_reset_tokens` table — token should exist with `used_at=null`.
4. The link expires in 1 hour — user must use it before expiry.

### 6f. Scheduler jobs not running

1. Check `/health` — `scheduler` should be `"ok"`.
2. If `"stopped"`: restart the service.
3. Check Railway logs for `Scheduler started` on startup.
4. APScheduler logs each job execution at `INFO` level — check Logfire.

---

## 7. Database operations

All DB work goes through Supabase SQL editor (supabase.com → project → SQL
editor) or via the Supabase dashboard table editor.

### Useful queries

**List all orgs and their plans:**
```sql
SELECT slack_team_name, plan, plan_status, plan_expires_at, created_at
FROM organizations ORDER BY created_at DESC;
```

**Find a user's commitments:**
```sql
SELECT task_summary, confirmed, completed, deadline, created_at
FROM commitments
WHERE user_id = 'U12345678'  -- Slack user ID
ORDER BY created_at DESC LIMIT 20;
```

**Manually activate a plan:**
```sql
UPDATE organizations
SET plan = 'workspace', plan_status = 'active',
    plan_expires_at = now() + interval '30 days'
WHERE slack_team_id = 'T12345678';
```

**Invalidate a bad Gmail token:**
```sql
UPDATE gmail_tokens SET is_valid = false WHERE id = '<uuid>';
```

**Opt a user back in (if stuck opted_out):**
```sql
UPDATE users SET opted_out = false
WHERE slack_user_id = 'U12345678';
```

**Check waitlist:**
```sql
SELECT email, source, created_at FROM waitlist ORDER BY created_at DESC;
```

---

## 8. Run migrations

Migrations are SQL files in `db/migrations/`. Run them manually in Supabase
SQL editor in order (001, 002, 003, …).

```
db/migrations/
  001_initial_schema.sql
  002_gmail_tokens.sql
  003_composio_column_rename.sql   ← skip if column already exists
  004_page_views_and_waitlist.sql
  005_password_reset_tokens.sql
  006_user_optout_gmail_validity.sql
```

All migrations are idempotent (`IF NOT EXISTS`, `DO $ BEGIN … EXCEPTION WHEN
duplicate_object THEN NULL; END $;`) — safe to re-run.

---

## 9. Escalation

| Severity | Threshold                             | Action                                    |
|----------|---------------------------------------|-------------------------------------------|
| P0       | `/health` returns 503 for > 5 min    | Restart immediately; page on-call         |
| P1       | Commitments not extracting for > 1 h | Check Groq + Slack events; investigate    |
| P2       | Calendar blocking broken for > 4 h   | Check Composio; advise users to reconnect |
| P3       | Email delivery failures               | Check Resend; fall back to Slack DM only  |

Set up Railway alerts: Railway dashboard → project → **Alerting** → add
health-check alert on `/health` returning non-2xx.

Set up Logfire alerts: logfire.pydantic.dev → Alerts → trigger on
`level=error count > 10 in 5 minutes`.

---

## 10. Manual setup items (one-time, not automatable via code)

### Railway staging environment
1. Railway dashboard → new project → "Staging"
2. Connect same git repo, set branch to `staging`
3. Add all the same env vars (use **separate** Supabase project + separate Slack dev app)
4. Wire the Slack dev app's Event/Command URLs to the staging Railway URL
5. Test every deploy to staging before promoting to production

### Logfire alerts
logfire.pydantic.dev → your project → Alerts:
- Error rate > 5% in 5 min → PagerDuty / Slack
- `scheduler.running = false` → immediate page (check `/health` returns 503)
- DB error spike → immediate page

### Redis for rate limiting
The in-memory rate limiter in `security.py` resets on every Railway deploy. Under a
brute-force attack the attacker can get a fresh window by waiting for a redeploy.

Fix (when needed):
1. Railway dashboard → Add-Ons → Redis
2. Add `REDIS_URL` env var
3. Replace `_buckets` dict in `security.py` with `redis.from_url(REDIS_URL)`
   using Redis ZADD/ZREMRANGEBYSCORE sliding-window pattern

### Supabase Vault (bot_token + Gmail refresh_token encryption)
Currently `bot_token` and Gmail `refresh_token` are plaintext in Supabase. If the
`service_role` key leaks, every workspace is compromised.

Fix (when ready for the extra complexity):
1. Supabase dashboard → Database → Vault → enable
2. Create a secret key: `SELECT vault.create_secret('bot-token-key', gen_random_bytes(32))`
3. Wrap insert/select with `vault.encrypt_with_key()` / `vault.decrypt_with_key()`
4. Rotate existing values: read plaintext, write encrypted, drop plaintext column

## 11. Local development

```bash
# Install dependencies
pip install -r requirements.txt

# Copy and fill in env
cp .env.example .env

# Run (auto-reloads on file change)
uvicorn main:app --reload --port 8000

# Expose to Slack via ngrok
ngrok http 8000
# Set APP_BASE_URL in .env to the ngrok HTTPS URL
```

Slack webhook URLs to update when ngrok URL changes:
- Slack API dashboard → Event Subscriptions → Request URL
- Slack API dashboard → Interactivity → Request URL
- Slack API dashboard → Slash Commands → `/cc` → Request URL
