# Commitment Crawler — Plan Overview

> Clean, benefit-focused copy. Use this as the source for marketing pages,
> onboarding emails, and the `/cc upgrade` in-Slack prompt.

---

## What Commitment Crawler does

Commitment Crawler lives in your Slack. It watches what you say, spots the
commitments you make ("I'll send that by Friday", "I'll review the doc tonight"),
and quietly turns them into Google Calendar blocks and accountability check-ins
— so nothing slips through the cracks.

No forms. No task manager. Just your normal Slack conversations.

---

## Plans at a glance

|                          | **Sandbox** | **Professional** | **Workspace** | **Self-Hosted** |
|--------------------------|:-----------:|:----------------:|:-------------:|:---------------:|
| **Price**                | Free        | $4.99/user/mo    | $29/mo flat   | $19/mo          |
| **Users**                | 1           | 1                | Unlimited     | Unlimited       |
| **Commitments tracked**  | 10/mo       | Unlimited        | Unlimited     | Unlimited       |
| **Calendar blocking**    | —           | ✓                | ✓             | ✓               |
| **Accountability DMs**   | —           | ✓                | ✓             | ✓               |
| **Weekly integrity score**| —          | ✓                | ✓             | ✓               |
| **Admin dashboard**      | —           | —                | ✓             | ✓               |
| **Hosting**              | Cloud       | Cloud            | Cloud         | You host it     |

---

## What each plan includes

### Sandbox — Free

Try the core experience. Commitment Crawler spots commitments in your messages,
confirms them with you, and remembers them. You get up to **10 commitments per
month** for **1 user** — enough to feel the magic before you commit (pun intended).

Commitments are saved and you can review them, but calendar blocking and
follow-up nudges are not included.

**Best for:** solo users evaluating the tool.

---

### Professional — $4.99 / user / month

Everything in Sandbox, plus the features that actually close the loop:

**Calendar blocking** — After you confirm a commitment, tap "Block Calendar" and
Commitment Crawler instantly creates a Google Calendar event at the right time.
Your calendar becomes your commitment tracker.

**Accountability follow-ups** — Every 30 minutes the bot checks for commitments
that are past due and unresolved. If you haven't marked something done, it DMs
you: "Did you get this done?" You can confirm completion or push it to tomorrow
in one tap — no context-switching required.

**Weekly integrity score** — Every Sunday evening you get a personal DM with your
commitment score for the week: how many you made, how many you kept, and which
ones are still open. It's a weekly reflection, delivered automatically.

**Best for:** individual contributors, freelancers, or founders who want full
accountability for themselves.

---

### Workspace — $29 / month

Everything in Professional for your **entire team** at a flat rate. No per-seat
math — install for everyone and let the bot do the rest.

**Plus:**

**Admin dashboard** — A web dashboard showing all commitments across your workspace:
who committed to what, what's been completed, what's overdue. Filter by person,
channel, or date range.

**Sunday org digest** — Every Sunday the workspace admin receives a summary of
team-wide commitment completion for the week. See how accountable your team is
trending over time.

**Best for:** startups and teams of 5+ where accountability is a shared priority.
The flat rate pays for itself when you have 6+ users.

---

### Self-Hosted — $19 / month

Identical features to Workspace, but you run the code on your own infrastructure.
Your Slack messages and commitment data never leave your servers.

Includes:
- Same features as Workspace (unlimited users, calendar blocking, follow-ups,
  integrity scores, admin dashboard)
- Full source code access
- Railway-ready deployment config (one-command deploy)

**Best for:** companies with data residency requirements or teams that prefer to
own their stack.

---

## How calendar blocking works

1. Commitment Crawler detects: *"I'll send the proposal by Thursday 5pm"*
2. It sends you a DM: "I caught a commitment — want me to block your calendar?"
3. You tap **Block Calendar** (one tap, in Slack)
4. A Google Calendar event appears: *"[Commitment] Send the proposal"* — Thursday, 5pm

The event is created via your connected Google account. You connect once with
`/cc connect` and it works automatically from then on.

---

## How accountability follow-ups work

If a commitment's deadline passes and you haven't marked it done, you get a
private DM:

> "Hey — your commitment *'Send the proposal'* was due Thursday. Did you get it done?"

Two buttons: **✅ Yes, done** or **📅 Push to tomorrow**. That's the full
interaction. If you push to tomorrow, the calendar event reschedules and the
commitment stays alive.

---

## How integrity scores work

Every Sunday at 6pm UTC you receive a private Slack DM:

> **Your commitment integrity score this week: 83%**
> ✅ 5 of 6 commitments completed
> ⚠️ Still open: *"Review the doc"* (due last Tuesday)

The score is `completed / total` for commitments with deadlines in the past 7 days.
It's a personal metric — teammates can't see each other's scores. On Workspace,
the admin also receives an org-wide summary (aggregate score + breakdown by person).

---

## Upgrading

Type `/cc upgrade` in any Slack channel to see your options and a payment link.

Plans are monthly. Cancel any time — your data stays in Supabase and you drop
to Sandbox limits at the end of the billing period.

---

## FAQ

**Does it read all my messages?**
Yes — that's how it catches commitments. It only *acts* on messages that
contain a commitment (deadline + task). Everything else is read and discarded.

**What counts as a commitment?**
A message with a clear task and a deadline. "I'll send it soon" is not a
commitment (no deadline). "I'll send it by Friday" is. The LLM uses this
definition to decide what to track.

**What if I don't want to be tracked?**
Type `/cc off` to pause monitoring for yourself. Your teammates aren't affected.
Type `/cc on` to resume.

**Can I remove a commitment?**
Yes — tap **Dismiss** on any confirmation DM to remove the commitment before
it's confirmed. Once confirmed, delete it via the admin dashboard (Workspace)
or contact support.

**What languages are supported?**
English and Hinglish (Hindi-English mix) are explicitly supported. Other languages
may work depending on the underlying LLM.

**Is my data secure?**
All data is stored in Supabase with row-level security. Slack event payloads are
signature-verified before processing. Calendar tokens are HMAC-signed with a 24-hour
expiry. See RUNBOOK.md for details on encryption-at-rest plans.
