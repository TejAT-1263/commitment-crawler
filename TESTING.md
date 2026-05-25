# Commitment Crawler — End-to-End Testing Playbook

Complete manual test guide. Run top to bottom — later sections depend on earlier ones passing.

**Your current base URL:** `https://feedback-prescription-beam-improvement.trycloudflare.com`  
Replace with your ngrok/Railway URL wherever you see `BASE_URL`.

---

## 0. Pre-flight: Migrations

Run these in Supabase SQL editor **before anything else** or tests will fail silently.

```sql
-- Migration 006 (opt-out + Gmail validity columns)
ALTER TABLE users ADD COLUMN IF NOT EXISTS opted_out boolean NOT NULL DEFAULT false;
ALTER TABLE gmail_tokens ADD COLUMN IF NOT EXISTS is_valid boolean NOT NULL DEFAULT true;
CREATE INDEX IF NOT EXISTS idx_users_opted_out ON users(opted_out) WHERE opted_out = true;
CREATE INDEX IF NOT EXISTS idx_gmail_tokens_valid ON gmail_tokens(is_valid) WHERE is_valid = true;

-- Migration 007 (upsert conflict key for message edits)
CREATE UNIQUE INDEX IF NOT EXISTS idx_commitments_ts_user ON commitments(message_ts, user_id);
```

✅ **Expected:** No errors.  
❌ **If duplicate column error:** Column already exists — skip that `ALTER`, continue.

---

## 1. Server health

### 1a. Start the server (local)
```bash
uvicorn main:app --reload --port 8000
```
Look for:
```
🚀 Commitment Crawler starting  [build: ...]
   Scheduler started (jobs=4)
```

### 1b. Hit the health endpoint
```bash
curl BASE_URL/health
```
✅ **Expected:**
```json
{"status": "healthy", "checks": {"scheduler": "ok", "database": "ok"}}
```
❌ **If `"database": "error: ..."` :** Check `SUPABASE_URL` and `SUPABASE_SERVICE_KEY`.  
❌ **If `"scheduler": "stopped"` :** Server startup failed — check console for errors.

---

## 2. Slack app install (admin flow)

### 2a. Install the app
1. Go to: `BASE_URL/app` → click **"Add to Slack"**  
   (or use the direct Slack install link from your Slack app's OAuth settings)
2. Slack shows the permission screen → click **Allow**
3. You're redirected to `BASE_URL/oauth/callback`

✅ **Expected:** Redirected to your app's success page or `/app`.  
✅ **Check Supabase:** `organizations` table — a new row with your `slack_team_id` should appear.  
✅ **Check Slack:** Bot sends a DM to the installing admin: *"Commitment Crawler is live…"*

❌ **If 400 "Slack OAuth error":** Check `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET`.  
❌ **If no DM:** Check `admin_slack_user_id` column is set in the org row.

---

## 3. Slack message pipeline (core feature)

This is the most important test. Everything flows through here.

### 3a. Test commitment detection
In any Slack channel where the bot is present, send:
```
I'll send the proposal to Rahul by Friday EOD
```

✅ **Expected within ~3 seconds:**  
An ephemeral message appears (visible only to you) with:
- Task summary: *"Send proposal to Rahul"*
- Deadline: *Friday at 5:00 PM* (or similar)
- Priority: *High urgency*
- Two buttons: **Block Calendar** and **Dismiss**

✅ **Check server logs:** `[pipeline] extraction result: is_commitment=True confidence=0.93`  
✅ **Check Supabase:** `commitments` table — new row with `confirmed=false`

### 3b. Test non-commitment (should be ignored)
```
haha yeah nice one
```
✅ **Expected:** No ephemeral message. No DB row.  
✅ **Check logs:** `[pipeline] No commitment ... confidence=0.03`

### 3c. Test Hinglish detection
```
main kal tak report bhej deta hun
```
✅ **Expected:** Commitment detected. Summary: *"Send report"*, Deadline: tomorrow.

### 3d. Test affirmative reply with context
In a thread where someone asked you to do something (e.g., "Can you review the PR?"), reply:
```
sure
```
✅ **Expected:** Detected as commitment (it's a reply to a request). Context from prior messages is used.

### 3e. Test message edit (should NOT re-DM)
1. Send a commitment message → get the ephemeral → click **Block Calendar**  
2. Edit that same message in Slack (click the message → ⋮ → Edit)
3. Change a word (e.g., "by Friday" → "by Monday")

✅ **Expected:** No second ephemeral message. The `deadline` in Supabase updates, but `confirmed=true` is preserved.  
✅ **Check logs:** `[pipeline] message edit on already-confirmed commitment — skipping DM`

### 3f. Test the retry header (duplicate prevention)
This is hard to test manually but you can verify the guard exists:
```bash
# Simulate a Slack retry (header X-Slack-Retry-Num=1)
curl -X POST BASE_URL/webhooks/slack/events \
  -H "X-Slack-Retry-Num: 1" \
  -H "Content-Type: application/json" \
  -d '{"type":"event_callback","event":{"type":"message"}}'
```
✅ **Expected:** `200 OK` immediately with empty body (no processing).

---

## 4. Slash commands

In Slack, type each command and verify the response.

### `/cc help`
✅ Expected: List of all commands including `/cc off`, `/cc on`, `/cc delete`.

### `/cc status`
✅ Expected: Your open commitments, or "Clean slate!" if none.

### `/cc week`
✅ Expected: Your integrity score (% follow-through) for the last 7 days.

### `/cc connect`
- On **sandbox plan:** Should say calendar blocking is paid-only with upgrade link.
- On **paid plan:** Should show a link to connect Google Calendar.

### `/cc upgrade`
✅ Expected: Current plan shown + Professional/Workspace/Self-Hosted options with pricing.

### `/cc privacy`
✅ Expected: Privacy info with link to `BASE_URL/privacy`.

### `/cc off`
✅ Expected: "Monitoring paused" message.  
✅ **Check Supabase:** `users` table → your row → `opted_out = true`.  
✅ **Verify enforcement:** Send a commitment message in Slack → **no ephemeral should appear**.

### `/cc on`
✅ Expected: "Monitoring resumed" message.  
✅ **Check Supabase:** `opted_out = false`.  
✅ **Verify enforcement:** Send a commitment message → ephemeral **does** appear again.

### `/cc delete`
✅ Expected: Warning message asking you to confirm.

### `/cc delete confirm`
✅ Expected: "X commitment record(s) deleted."  
✅ **Check Supabase:** Your `commitments` rows are gone.

---

## 5. Button interactions (Block Kit)

### 5a. Dismiss button
1. Send a commitment message → get the ephemeral
2. Click **Dismiss**

✅ Expected: Ephemeral updates to a simple "dismissed" text or disappears.  
✅ **Check Supabase:** `confirmed=false` stays; no calendar event.

### 5b. Block Calendar (paid plan required)

**Pre-condition:** You're on a paid plan AND have connected Google Calendar.

1. Send: `I'll call Priya tomorrow at 3pm`
2. Click **Block Calendar**

✅ Expected sequence:
1. Buttons replaced by: *"⏳ Blocking your calendar…"*
2. After 3–8 seconds: *"✅ Done — I've blocked time on your calendar."*

✅ **Check Supabase:** `commitments` row → `confirmed=true`, `calendar_event_id` is set (not null).  
✅ **Check Google Calendar:** Event titled *"Call Priya"* (or similar) blocked at 3pm tomorrow.

### 5c. Block Calendar — calendar NOT connected
1. Send a commitment → click **Block Calendar** (without connecting calendar first)

✅ Expected: *"📅 Connect your Google Calendar to block time automatically"* with a link.  
✅ Link should be `BASE_URL/connect-calendar?user=...&org=...&token=...` (signed URL).

### 5d. Accountability follow-up buttons ("Yes, done" / "Push to tomorrow")

These fire from the scheduler after a commitment's calendar block expires. To test manually:

1. Find a `commitments` row in Supabase that has `calendar_event_id` set and `completed=false`
2. Update `deadline` to 2 hours ago: `UPDATE commitments SET deadline = now() - interval '2 hours' WHERE id = '...'`
3. Trigger the accountability job manually or wait for the 30-min scheduler tick
4. You'll receive a DM: *"Did you get this done?"*

**Click "Yes, done":**  
✅ Expected: *"✅ Marked as done"*  
✅ **Check Supabase:** `completed=true`

**Click "Push to tomorrow":**  
✅ Expected: New calendar event created for tomorrow 9am.  
✅ **Check Supabase:** `calendar_event_id` updated + `deadline` updated to tomorrow.

---

## 6. Google Calendar connect flow

### 6a. Get a signed calendar link
In Slack: `/cc connect`  
Copy the `connect-calendar` link shown.

### 6b. Verify link signature
The link contains `?user=...&org=...&token=...`.  
Try modifying the token → should get **403 Invalid or expired token**.

### 6c. Complete the OAuth flow
1. Open the link in a browser
2. Google sign-in → grant calendar access
3. Redirected back to your app

✅ Expected: *"✅ Calendar connected!"* success page.  
✅ **Check Supabase:** `users` → `calendar_connected=true`, `composio_entity_id` is set.  
✅ Slack DM sent: *"Your Google Calendar is connected!"* with list of existing open commitments now blocked.

---

## 7. Gmail integration

### 7a. Get a signed Gmail connect link
In Slack: `/cc connect` (or use onboarding DM link).  
This generates a `connect-gmail?user=...&org=...&token=...` link.

### 7b. Complete Gmail OAuth
1. Open the link → Google consent screen → grant gmail.readonly
2. After callback:

✅ Expected: *"Gmail connected!"* success page showing your email address.  
✅ **Check Supabase:** `gmail_tokens` table → new row with `is_valid=true`.

### 7c. Test Gmail polling (manual trigger)
The scheduler polls every 15 min automatically. To test now:

Option 1 — wait for the scheduler tick (check logs for `[gmail]` entries).  
Option 2 — use Supabase to reset `last_history_id` to null, then wait for the next tick.

✅ **Check logs:** `Gmail poll started accounts=1` → `Gmail commitment extracted`  
✅ **Check Slack DMs:** If a commitment is found in a sent email, you receive a DM with Block/Dismiss buttons.

### 7d. Test invalid_grant handling
(Simulated) Update the `gmail_tokens` row: set `refresh_token='bad_token'`.  
Wait for next poll.

✅ **Check logs:** `Gmail token invalidated (revoked/expired)`  
✅ **Check Supabase:** `is_valid=false` on that row  
✅ **Check Slack:** DM sent to user with reconnect link.

---

## 8. Web auth flow

### 8a. Open the auth page
Go to `BASE_URL/auth`

### 8b. Sign up
1. Click **Sign up**
2. Enter email, name, password
3. Submit

✅ Expected: Logged in, redirected to `/app` dashboard.  
✅ **Check Supabase:** `app_users` table → new row.  
✅ **Check inbox:** Welcome email from Resend (may be in spam).

### 8c. Log out and log back in
1. Log out (or clear cookies)
2. Go to `BASE_URL/auth` → Log in with same credentials

✅ Expected: Successfully logged in, JWT cookie set.

### 8d. Forgot password
1. Click **Forgot password**
2. Enter your email → submit

✅ Expected: *"If an account exists, you'll receive a reset email."* (always — no email enumeration)  
✅ **Check inbox:** Password reset email with a link.  
✅ **Check Supabase:** `password_reset_tokens` table → new row with `used_at=null`.

### 8e. Reset password
1. Click the link in the email → should go to `BASE_URL/auth?token=...&mode=reset`
2. Enter new password → submit

✅ Expected: *"Password updated. Please log in."*  
✅ **Check Supabase:** Token row now has `used_at` set (consumed).  
✅ Verify old password no longer works; new password works.

### 8f. Token expiry / replay
Try using the reset link again:  
✅ Expected: *"Reset link is invalid or has expired."*

Try using a fake token: `BASE_URL/auth?token=fakefakefakefake&mode=reset`  
✅ Expected: Same invalid link error.

---

## 9. Billing (Razorpay)

**Pre-condition:** `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` are set.

### 9a. Create a test order
```bash
curl -X POST BASE_URL/api/billing/create-order \
  -H "Authorization: Bearer YOUR_JWT_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"plan": "workspace"}'
```
✅ Expected: `{"order_id": "order_xxx", "amount": 2900, "currency": "INR", "key_id": "rzp_..."}`

### 9b. Complete payment (Razorpay test mode)
1. Go to `BASE_URL/app` → billing section
2. Click **Upgrade** → Workspace
3. Razorpay checkout opens → use test card: `4111 1111 1111 1111`, any future expiry, any CVV
4. Complete payment

✅ Expected: Plan upgrades to Workspace.  
✅ **Check Supabase:** `organizations` → `plan=workspace`, `plan_status=active`.  
✅ **Check inbox:** Plan upgrade confirmation email.

### 9c. Simulate webhook (subscription activated)
```bash
# Get the org's razorpay_subscription_id from Supabase
# Then simulate the webhook from Razorpay dashboard → Webhooks → Send test event
# Event: subscription.activated
```
✅ Expected: Plan set to active in DB.

### 9d. Cancel subscription
```bash
curl -X POST BASE_URL/api/billing/cancel \
  -H "Authorization: Bearer YOUR_JWT_TOKEN"
```
✅ Expected: `{"ok": true}`  
✅ **Check Supabase:** `plan_status=canceled` (or updated after webhook).

---

## 10. Admin dashboard

### 10a. Superadmin view
```
BASE_URL/admin/dashboard
```
You need the `DASHBOARD_TOKEN`. Enter it when prompted.

✅ Expected: HTML page showing:
- All organisations and their plans
- All Slack users
- Commitment counts per org
- Page view stats

### 10b. Waitlist admin view
```
BASE_URL/admin/waitlist?token=YOUR_DASHBOARD_TOKEN
```
✅ Expected: Table of waitlist signups with email, source, date.

### 10c. Waitlist CSV export
```
BASE_URL/admin/waitlist/csv?token=YOUR_DASHBOARD_TOKEN
```
✅ Expected: CSV file download.

### 10d. Test token protection
```bash
curl BASE_URL/admin/waitlist?token=wrongtoken
```
✅ Expected: `401 Unauthorized`.

### 10e. Waitlist signup (public)
```bash
curl -X POST BASE_URL/waitlist \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "source": "testing"}'
```
✅ Expected: `{"ok": true, "message": "You're on the list!"}`  
✅ **Check Supabase:** `waitlist` table → new row.  
✅ **Check inbox:** Waitlist confirmation email.

### 10f. Duplicate signup
```bash
# Same email again
curl -X POST BASE_URL/waitlist -H "Content-Type: application/json" -d '{"email": "test@example.com"}'
```
✅ Expected: `{"ok": true}` (silent dedup — no error, no second email).

---

## 11. Static pages

Verify these all load without 404:

```bash
for path in /privacy /terms /health; do
  echo -n "$path: "
  curl -s -o /dev/null -w "%{http_code}" BASE_URL$path
  echo
done
```
✅ Expected: `200` for all.

---

## 12. Email delivery verification

Test each email type by triggering the action and checking inbox.

| Email | Trigger | Check |
|-------|---------|-------|
| Welcome | Sign up via `/auth` | Subject: "Welcome to Commitment Crawler" |
| Waitlist confirm | POST `/waitlist` with new email | Subject: "You're on the waitlist" |
| Password reset | POST `/api/auth/forgot-password` | Link works once only |
| Plan upgrade | Complete Razorpay payment | Subject includes plan name |
| Plan expiry | Scheduler: run `_downgrade_expired_plans` | Admin notified |
| Integrity digest | Sunday scheduler or manual trigger | Score + open loops |

**Verify Resend dashboard:** resend.com → Logs → Sent → confirm delivery status.

---

## 13. WhatsApp flow

**Pre-condition:** `WHATSAPP_ACCESS_TOKEN` and `WHATSAPP_PHONE_NUMBER_ID` set.

### 13a. Verify webhook (one-time Meta setup)
Meta dashboard → Your App → WhatsApp → Webhooks → Verify:  
URL: `BASE_URL/webhooks/whatsapp/events`  
Token: value of `WHATSAPP_VERIFY_TOKEN` in your `.env`

✅ Expected: Meta marks webhook as verified.

### 13b. Send a commitment via WhatsApp
Send a message to your WhatsApp test number:
```
I'll send the report to the team by tomorrow noon
```
✅ Expected: Bot replies with interactive buttons: **Got it** / **Dismiss**

### 13c. Confirm via button tap
Tap **Got it**

✅ Expected: Bot replies: *"✅ Commitment confirmed!"*  
✅ **Check Supabase:** `commitments` → `confirmed=true`, `source_platform=whatsapp`

---

## 14. Security checks

### 14a. Slack signature verification
Send a request with a bad signature:
```bash
curl -X POST BASE_URL/webhooks/slack/events \
  -H "X-Slack-Request-Timestamp: $(date +%s)" \
  -H "X-Slack-Signature: v0=invalidsignature" \
  -H "Content-Type: application/json" \
  -d '{"type":"event_callback"}'
```
✅ Expected: `403 Invalid Slack signature`

### 14b. Replay attack prevention (timestamp too old)
```bash
curl -X POST BASE_URL/webhooks/slack/events \
  -H "X-Slack-Request-Timestamp: 1000000" \
  -H "X-Slack-Signature: v0=anything" \
  -d '{}'
```
✅ Expected: `403` (timestamp is too old)

### 14c. Rate limiting on waitlist
```bash
for i in {1..6}; do
  curl -s -o /dev/null -w "Attempt $i: %{http_code}\n" \
    -X POST BASE_URL/waitlist \
    -H "Content-Type: application/json" \
    -d "{\"email\": \"test$i@example.com\"}"
done
```
✅ Expected: First 5 return `200`, 6th returns `429 Too many requests`.

### 14d. JWT protection on API endpoints
```bash
curl BASE_URL/api/me
```
✅ Expected: `401` — no token

```bash
curl BASE_URL/api/me -H "Authorization: Bearer fakejwt.fake.fake"
```
✅ Expected: `401` — invalid token

### 14e. Admin token protection
```bash
curl BASE_URL/admin/waitlist
```
✅ Expected: `401 Unauthorized`

### 14f. Gmail OAuth state forgery
Manually try to call the callback with a made-up state:
```
BASE_URL/connect-gmail/callback?code=anything&state=U12345|T12345
```
✅ Expected: `400 Invalid or expired OAuth state`

### 14g. Calendar link forgery
Try accessing the calendar connect page with a tampered token:
```
BASE_URL/connect-calendar?user=U123&org=T123&token=aaabbbccc
```
✅ Expected: `403 Invalid or expired token`

---

## 15. Scheduler jobs (manual trigger)

Run these in a Python shell with the server running, or add a temporary `/admin/run-job` endpoint for one-time testing.

```python
# In a Python file (test_jobs.py) — run with: python test_jobs.py
import asyncio

async def main():
    # Gmail poll
    from routers.gmail import poll_all_gmail_accounts
    await poll_all_gmail_accounts()
    print("Gmail poll done")

    # Accountability loop
    from services.scheduler import _run_accountability_loops
    await _run_accountability_loops()
    print("Accountability done")

    # Plan expiry
    from services.scheduler import _downgrade_expired_plans
    await _downgrade_expired_plans()
    print("Plan expiry done")

asyncio.run(main())
```

✅ **Gmail poll:** Logs show `Gmail poll started accounts=N`; if tokens exist, sent emails are scanned.  
✅ **Accountability:** For each expired+unresolved commitment, a DM is sent.  
✅ **Plan expiry:** Any orgs with `plan_expires_at < now()` are downgraded; admin gets Slack DM + email.

---

## 16. Org monitoring dashboard (per-workspace)

```
BASE_URL/dashboard/YOUR_SLACK_TEAM_ID?token=YOUR_DASHBOARD_TOKEN
```

✅ Expected: HTML table showing:
- All users in the workspace
- Their open commitments with deadlines
- Calendar connection status
- Plan info

---

## 17. Edge cases

### Message too long (body cap)
```bash
python -c "print('x'*2000000)" | curl -X POST BASE_URL/webhooks/slack/events \
  -H "Content-Type: application/json" \
  -d @-
```
✅ Expected: `413 Request body too large`

### Empty text in Slack event
Send a message with only emoji: `👍`  
✅ Expected: No commitment extracted, no ephemeral.

### Past deadline on a meeting
Send: `Let's sync at 9am yesterday`  
Click Block Calendar  
✅ Expected: *"This meeting was scheduled for a time that's already passed"* — no calendar event created.

### Opted-out user sends a message
1. `/cc off` in Slack
2. Send a commitment message

✅ Expected: No ephemeral. Logs show `SKIPPED: user opted out`.

### Non-DM channel when `monitor_all_channels=false`
In Supabase, set `organizations.monitor_all_channels = false` for your org.  
Send a commitment in a public channel.  
✅ Expected: No ephemeral. Logs show `SKIPPED: monitor_all_channels=false`.  
DM the bot directly → **should** be detected.  
Reset `monitor_all_channels = true` when done.

### Health check under DB outage simulation
In Supabase, temporarily pause the project (Settings → Pause project).  
Hit `/health`:  
✅ Expected: `503` with `"database": "error: ..."`  
Resume the project after.

---

## 18. Checklist summary

Run through this at the end:

```
[ ] Migrations 006 + 007 applied in Supabase
[ ] /health returns 200 with scheduler+db ok
[ ] Slack install flow creates org row
[ ] Commitment message triggers ephemeral in ~3 seconds
[ ] Non-commitment message ignored (no ephemeral)
[ ] Message edit doesn't re-DM already-confirmed commitment
[ ] /cc off pauses monitoring; /cc on resumes it
[ ] /cc delete confirm removes all commitments
[ ] Dismiss button works
[ ] Block Calendar creates Google Calendar event (paid plan)
[ ] Accountability DM fires after calendar block expires
[ ] Gmail connect OAuth works (signed state, verified callback)
[ ] Gmail polling detects sent-email commitments
[ ] invalid_grant handling: token invalidated, DM sent
[ ] Signup → welcome email received
[ ] Forgot password → email received → reset works → link consumed
[ ] Razorpay payment flow upgrades plan
[ ] Admin dashboard loads all orgs/users/commitments
[ ] Waitlist signup + confirmation email
[ ] Privacy and Terms pages load
[ ] Fake Slack signature → 403
[ ] Rate limiter blocks after 5 attempts
[ ] JWT required on /api/me
[ ] Gmail OAuth state forgery → 400
[ ] Calendar link forgery → 403
[ ] WhatsApp commitment detection + button reply
[ ] Groq circuit breaker: check _cb_state after 3 failures in extractor.py
```
