# Hacker News + IndieHackers Posts

---

## HACKER NEWS — Show HN

**Title:**
> Show HN: Commitment Crawler – AI productivity bot that surfaces Slack action items and helps teams follow through

**Body (keep under 300 words — HN penalizes walls of text):**

I built this after noticing that our team made 20–35 commitment-style messages per day in Slack ("I'll send by EOD", "let me handle it", "will get back Monday") and less than 40% had natural follow-up.

**How it works:**
Slack bot works in channels it's explicitly invited to. Each message runs through Groq's Llama 3.3 70b to detect if the sender "owns an outcome" (broader than just explicit promises — handles delegations, affirmatives, implicit commitments). If confidence ≥ 75%: private ephemeral popup to the author only. One tap → Google Calendar focus block. Deadline passes without completion → follow-up reminder. Every Sunday → private follow-through score.

**Technical decisions I'd discuss:**
- The LLM prompt went through 3 rewrites. Key insight: framing around "does the sender own this outcome?" instead of "is this a commitment?" is what made delegation detection work.
- Short messages (≤6 words) fetch the last 5 channel messages for context before evaluation — "ok sure" alone has no signal, but in context it's clearly an acceptance of a task.
- Multi-language support (our users mix Hindi+English heavily) requires no special handling — just don't hardcode language patterns and the LLM handles it.
- The silent bug that took longest: `.is_("calendar_event_id", "not.null")` is wrong PostgREST syntax. `.not_.is_("calendar_event_id", "null")` is correct. Broke all accountability loops silently for weeks.

Stack: FastAPI, Groq, Supabase, Composio (Google Calendar OAuth), APScheduler, Railway.

20/20 on our accuracy test set including Hinglish and mixed-language messages.

Early access: https://commitment-crawler-production.up.railway.app

Happy to answer questions on the approach, the prompt engineering, or the architecture.

---

## HACKER NEWS — Ask HN (separate post, different angle)

**Title:**
> Ask HN: How do you handle commitments made in Slack that never make it to a task manager?

**Body:**
Our team runs on Slack. We make 20+ "commitment" messages per day — promises to send things, follow up, handle tasks — scattered across channels. Almost none of them get added to our task manager.

I've tried:
- Asking people to cc a task bot when they make a commitment (compliance dropped to 0% within 2 weeks)
- Manual weekly review of commitments (doesn't scale, burns out the person doing it)
- Requiring everything go through Linear/Jira first (people just bypass it for urgent things)

Curious how teams here handle this. Is passive detection (AI watching the channel) the right UX, or is there a better mental model I'm missing?

---

## INDIEHACKERS — Long-form Building in Public

**Title:**
> Building an AI accountability layer for Slack: 6 months, 20/20 accuracy, lessons learned

**Body:**

### Why I built this

Our team runs on Slack. Every day someone says "I'll send that by EOD", "let me handle it", "will ping you tomorrow." 

After a particularly bad week where three separate things slipped through the cracks, I started tracking how many commitment-style messages we made vs how many had natural follow-up.

Result: ~35 commitments per day, less than 40% followed up on naturally.

The fix I wanted wasn't a task manager (requires behavior change) or a reminder tool (you have to set it yourself). I wanted something passive — something that watched the conversation and handled the accountability layer automatically.

So I built Commitment Crawler.

### What it does

1. Slack bot works in channels it's been explicitly invited to
2. LLM scores each message: "does the sender own an outcome here?"
3. If yes (≥75% confidence): private ephemeral message to the author only
4. One tap → Google Calendar focus block created
5. Deadline passes → accountability DM ("Did you complete this?")
6. Every Sunday → private integrity score

### The hardest part: getting the AI right

**Attempt 1: Regex patterns**
Hardcoded "I'll", "will do", "by EOD"... Works for simple English. Breaks for Hinglish, casual language, delegations. Threw it out in 2 days.

**Attempt 2: "Is this a commitment?" prompt**
Better. But completely failed for delegation — "I need Priya to send the files by Thursday." The LLM correctly identified this as a request, not a promise. But the sender IS accountable if Priya doesn't send it.

**Attempt 3: Reframe around OWNERSHIP**
Prompt now asks: "Does the sender own this outcome if it doesn't happen?"
- "I'll send the report by Friday" → sender owns ✅
- "I need Priya to send the files" → sender owns (they delegated it) ✅
- "Can you send me the report?" → sender doesn't own ✅ (it's a request)
- "haan will do" + context = person accepting a task ✅

This reframe took accuracy from ~70% to 20/20 on our real-message test set.

### Short messages need context

"ok", "sure", "haan", "will do" — these are often commitments but have zero signal in isolation.

Solution: if the message is ≤6 words, fetch the last 5 channel messages via conversations.history, prepend them as context, re-evaluate.

Context unlocks meaning.

### Multi-language support

Our users mix Hindi + English constantly in the same sentence ("kal subah tak bhej deta hun" = "I'll send it by tomorrow morning").

Key learning: don't hardcode any language patterns. If you hardcode Hinglish words, you'll also hardcode the ceiling. Let the LLM handle it — Llama 3.3 70b handles Hinglish natively.

### The silent bug that nearly broke accountability

All follow-up DMs were silently never sending. No errors, no crashes. Just silence.

Root cause: `.is_("calendar_event_id", "not.null")` is wrong PostgREST syntax for "is not null". The correct form is `.not_.is_("calendar_event_id", "null")`.

This ran silently for weeks because the query returned 0 results, which looked exactly like "no commitments to follow up on."

### Current status

- Live on Railway
- 20/20 on accuracy test
- Early access: first 50 workspaces get 3 months Workspace plan free
- Site: https://commitment-crawler-production.up.railway.app

### What I'd do differently

1. Customer discovery first — I should have done 20 interviews before writing a line of code
2. Test the LLM prompt on 50 real messages before building any infrastructure around it
3. Ephemeral messages from day 1 — channel noise kills adoption

### What I'm figuring out now

The data/privacy pitch to enterprise buyers. Groq processes raw messages (they don't train on customer data, but customers don't know that). We're working on making this story explicit and simple.

Happy to answer questions on anything above.

---

## PRODUCT HUNT — Listing Copy

**Name:** Commitment Crawler

**Tagline:** AI that catches every "I'll handle it" in Slack before it falls through the cracks

**Description (250 words):**
Every day your team makes 20–40 commitment-style messages in Slack. "I'll send by EOD." "Let me handle it." "Will follow up by Monday." Most of them vanish into the feed.

Commitment Crawler is a Slack bot that fixes this without requiring any behavior change from your team.

**How it works:**
1. Invite the bot to any channel
2. It silently reads messages using an AI (Groq's Llama 3.3 70b)
3. When it detects a commitment, it sends a private popup — only the person who made it can see it
4. One tap → Google Calendar focus block created for the deadline
5. Deadline passes? Accountability DM sent automatically
6. Every Sunday: each person receives a private integrity score

**What makes it different:**
- Passive detection — no manual entry, no task manager, no behavior change
- Ephemeral popups — zero channel noise, completely private
- Handles Hinglish and mixed-language messages natively
- Team integrity scores — the accountability layer your task manager can't build
- Multi-tenant, privacy-first: data isolated per workspace, users can delete with /cc delete

**Who it's for:**
Teams that run on Slack and need more accountability than Slack's built-in reminders offer. Especially useful for fast-moving startups, ops teams, and any manager tired of manually following up.

Free to start. First 50 workspaces get 3 months of the Workspace plan free.

**Maker comment (post on PH day):**
I built this because I was tired of chasing people on things they'd said they'd handle. Not because they didn't want to — just because the commitment got buried.

I'd genuinely love honest feedback. What would make this something you'd install today?
