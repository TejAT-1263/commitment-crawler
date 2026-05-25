# Commitment Crawler — Explainer Video Script & Shot Plan

**Format:** Screen recording + voiceover (2:30–3:00 min)
**Audience:** Individual contributors + team leads / managers
**Tone:** Calm, confident, slightly witty. Not hype-y.
**Tools needed:** Slack (with Commitment Crawler installed), Google Calendar,
                  the admin dashboard, a screen recorder (Loom / OBS / QuickTime)

---

## Scenes at a glance

| # | Scene | Duration | What's on screen |
|---|-------|----------|-----------------|
| 1 | The Problem | 0:20 | Fast-scrolling Slack messages |
| 2 | Product intro | 0:10 | Commitment Crawler bot in sidebar |
| 3 | Detection | 0:25 | Realistic Slack convo + DM from bot |
| 4 | Calendar block | 0:25 | One tap → Google Calendar event |
| 5 | Accountability DM | 0:25 | Follow-up DM + button taps |
| 6 | Integrity score | 0:25 | Sunday DM with weekly score |
| 7 | Manager view | 0:30 | Admin dashboard + org Sunday digest |
| 8 | Setup & CTA | 0:20 | /cc connect flow, then /cc upgrade |

---

## Full script

---

### SCENE 1 — THE PROBLEM (0:00–0:20)

**On screen:**
Slack desktop. A busy general channel is scrolling. Real-looking messages:
```
Priya:  "I'll get the brief to you by Thursday"
Arjun:  "Sure, I'll review it before our Friday standup"
Priya:  "Also I'll send the revised proposal tonight"
Arjun:  "I'll loop in the client tomorrow morning"
```
Pause. Then jump cut to Priya looking sheepish. Jump cut back to Friday —
all four things still in the thread, nothing done.

**Voiceover:**
> "In Slack, we make promises constantly. Dozens a day.
> And then the channel moves on, the next meeting starts,
> and half of them never happen."

---

### SCENE 2 — PRODUCT INTRO (0:20–0:30)

**On screen:**
Slack sidebar. A new app appears: **Commitment Crawler**. Clean, simple.
Then cut to: the bot installed in a workspace — Slackbot sidebar with CC icon.

**Voiceover:**
> "Commitment Crawler lives in your Slack.
> You don't change how you work. It watches what you say —
> and makes sure things actually get done."

---

### SCENE 3 — DETECTION (0:30–0:55)

**On screen:**
Show a real Slack channel. Type this message live (or show it appearing):
```
User (you):  "I'll send the investor update by tomorrow 6pm"
```
Within a few seconds — a DM notification pings. Open the DM from Commitment Crawler:

```
Commitment Crawler  [DM]

I caught a commitment:

  "Send the investor update"
  📅 Tomorrow, 6:00 PM

  [✅ Confirm]   [📅 Block Calendar]   [✗ Dismiss]
```

**Voiceover:**
> "The moment you make a commitment — any channel, any conversation —
> Commitment Crawler catches it and sends you a private DM.
> No forms. No copy-paste. Just your normal message."

Pause one beat on the DM.

> "You can confirm it, dismiss it, or — tap Block Calendar."

---

### SCENE 4 — CALENDAR BLOCKING (0:55–1:20)

**On screen:**
Tap **Block Calendar** in the DM. Show a brief loading state (1 second).
Cut to Google Calendar — a new event appears:

```
[Commitment] Send the investor update
Tomorrow · 5:30 PM – 6:00 PM
```

Zoom in gently on the event so it's clearly readable.
Then show the calendar for the week — two or three similar commitment blocks visible.

**Voiceover:**
> "One tap and your calendar is blocked.
> The time is protected. The commitment is on your schedule.
> Not buried in a thread."

Brief pause.

> "Connect Google Calendar once with /cc connect — it works automatically after that."

---

### SCENE 5 — ACCOUNTABILITY FOLLOW-UP (1:20–1:45)

**On screen:**
It's now tomorrow, 6:30 PM. The calendar event passed. Show the bot's DM arriving:

```
Commitment Crawler  [DM]

Hey — your commitment
  "Send the investor update" was due at 6:00 PM.
Did you get it done?

  [✅ Yes, done]   [📅 Push to tomorrow]
```

Scenario A: Tap **Yes, done.** Bot replies: "✅ Nice work. Marked as complete."
Cut to: Scenario B — tap **Push to tomorrow.** The calendar event moves to the next day. Bot replies: "📅 Moved to tomorrow. You've got this."

**Voiceover:**
> "If you miss the deadline, the bot checks in — privately, no pressure.
> You can mark it done or push it to tomorrow. One tap.
> The calendar reschedules automatically."

---

### SCENE 6 — INTEGRITY SCORE (1:45–2:10)

**On screen:**
Sunday evening. A DM arrives from the bot:

```
Commitment Crawler  [DM]

📊 Your commitment integrity this week

Score: 83%  (5 of 6 completed)

✅ Sent investor update
✅ Reviewed the brief
✅ Looped in client
✅ Sent revised proposal
✅ Scheduled team sync
⚠️  Still open: "Prepare Q3 roadmap" (due Tuesday)
```

Linger on the message so the viewer reads it.

**Voiceover:**
> "Every Sunday, you get a private score.
> How many commitments you made this week. How many you kept.
> What's still open."

Pause.

> "It's not a judgement. It's a mirror."

---

### SCENE 7 — MANAGER / TEAM VIEW (2:10–2:40)

**On screen:**
Switch to the admin dashboard (browser). Show a clean table:

```
  Name          Open   Completed   Score
  Priya         1      8           89%
  Arjun         3      5           63%
  Meera         0      7           100%
```

Click into one row — see the individual commitments, deadlines, and status.

Then switch back to Slack. Show the Sunday DM to the admin:

```
Commitment Crawler  [DM to Admin]

📊 Weekly team summary

7 commitments completed across 3 members.
2 still open.
Team integrity score: 78%

Top performer: Meera (100%)
Needs attention: Arjun (63%)
```

**Voiceover:**
> "For team leads and managers — the Workspace plan gives you a full dashboard.
> See every commitment across your team: who's on track, who's falling behind.
> And every Sunday, a team summary arrives right in your Slack."

---

### SCENE 8 — SETUP & CTA (2:40–3:00)

**On screen:**
Slack, type `/cc connect` — show the OAuth flow opening in a browser (Google sign-in page).
Then back to Slack: type `/cc upgrade` — show the upgrade prompt with plan options.

End on a clean shot: the Commitment Crawler bot icon in the Slack sidebar,
with a few commitment events visible in Google Calendar in the background.

**Voiceover:**
> "Setup takes two minutes. Type /cc connect to link Google Calendar.
> Start on Sandbox — free, one user, ten commitments a month.
> Upgrade any time from inside Slack."

Final card (text on screen):
```
Commitment Crawler
Never let a promise slip through Slack again.

/cc connect  to get started
```

---

## Recording checklist

Before you hit record:

- [ ] Clean Slack workspace — hide unrelated channels from the sidebar
- [ ] Pre-type the messages (or use a second account to send them to yourself)
- [ ] Google Calendar should have a few existing events so the new block looks natural
- [ ] Admin dashboard — seed with realistic fake data (3–4 users, varied scores)
- [ ] Use a dark Slack theme — it records better
- [ ] Close all notifications (macOS: Do Not Disturb on)
- [ ] Screen resolution: 1440×900 or higher — zoom in on key moments
- [ ] Record at 2x actual resolution if possible (helps with compression artifacts)
- [ ] Plan for two takes: one raw, one polished re-record of any stumbles

---

## Editing notes

- Background music: lo-fi / calm instrumental, -25dB (barely audible)
- Jump cuts between scenes — don't linger; pace should feel snappy but not rushed
- Use smooth zoom transitions when pulling into key UI elements (Google Calendar event, dashboard table)
- Scene 3: slow the playback of the bot DM appearing — 0.5x speed — so it feels instant but readable
- Scene 6: hold the integrity score message for 4+ seconds — let viewers read it
- Scene 7: quick cut between dashboard and Sunday DM — you want both to land, not choose one
- Captions: add them — many people watch without audio (especially on LinkedIn)
- Final card: hold 3 seconds minimum before fade out

---

## Alternate 60-second cut (for social)

Use scenes 3 → 4 → 5 → 8 only. Cut voiceover to:

> "You make commitments in Slack all day.
> Commitment Crawler catches them, blocks your calendar, and follows up if you miss.
> No app switching. No task manager. Just Slack.
> Type /cc connect to start."

Total: ~55 seconds. Opens on the detection DM — the magic moment — not the problem.
