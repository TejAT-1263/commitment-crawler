# Twitter / X Thread — Commitment Crawler

**Account to post from:** Your personal founder account (not product account)
**Best time:** 9–10 AM IST on a Tuesday or Wednesday
**Format:** Thread. Tweet 1 must hook cold. Every tweet must be worth reading standalone.

---

## THREAD 1 — The Problem Thread (Lead with insight)

**Tweet 1 (hook):**
> Your team makes commitments in Slack every day.
>
> "I'll handle it." "Sending by EOD." "Will get back by Monday."
>
> Most of them vanish into the feed and nobody ever follows up.
>
> Here's why this happens and what we built to fix it 🧵

**Tweet 2:**
> Open Slack right now.
>
> Search "I'll send" or "by EOD" or "will handle" in any busy channel.
>
> Count how many of those had actual follow-up.
>
> Spoiler: the number is low. This isn't a people problem. It's an architecture problem.

**Tweet 3:**
> Slack is optimized for *communication*, not *accountability*.
>
> Once a message drops off the screen, it's effectively gone.
>
> Nobody goes back to audit a conversation from 3 days ago.
>
> Task managers need you to manually add things. Nobody does it mid-conversation.

**Tweet 4:**
> The teams that handle this well do it through culture + managers who manually follow up.
>
> That doesn't scale.
>
> It burns out the person doing the following-up. And it doesn't create any real visibility.

**Tweet 5:**
> So we built Commitment Crawler.
>
> An AI productivity bot that works alongside your Slack channels.
>
> It identifies action items and asks: "Does this person own an outcome?"
>
> If yes (with ≥75% confidence): sends them a private popup. Only they see it.

**Tweet 6:**
> The popup says: "I caught this — want to block time on your calendar?"
>
> One tap → Google Calendar focus block created.
>
> No new tool for the team. No behavior change. No "please remember to add this to Jira."
>
> The bot just handles it.

**Tweet 7:**
> When the deadline passes without the task being marked done → accountability DM.
>
> "Did you finish this? Yes / Push to tomorrow"
>
> Every Sunday → private integrity score.
>
> "You completed 18 of 19 commitments this week. Your score: 94%."

**Tweet 8:**
> The hardest part was the AI prompt.
>
> "Is this a commitment?" — LLM kept rejecting "I need Sarthak to send the report" (correct: it's a delegation, not a personal promise)
>
> Reframe: "Does the sender *own* the outcome?" — everything started working.
>
> That single word change fixed the accuracy problem.

**Tweet 9:**
> We support Hinglish too.
>
> "kal tak bhej deta hun" = "I'll send it by tomorrow" ✅
> "haan will do" + context = commitment ✅
> "main handle kar leta hun" = "I'll handle it" ✅
>
> No hardcoded language rules. The LLM handles it naturally.

**Tweet 10:**
> We're in early access now.
>
> First 50 workspaces get 3 months of the Workspace plan free.
>
> If your team runs on Slack and things slip through the cracks, this is for you.
>
> https://commitment-crawler-production.up.railway.app
>
> Drop a reply or DM if you want to talk about it.

---

## THREAD 2 — Building in Public Thread (Technical audience)

**Tweet 1:**
> 6 months of building an AI commitment detector for Slack.
>
> Here's everything I got wrong before I got it right 🧵

**Tweet 2:**
> Wrong attempt #1: I tried to detect commitments using regex patterns.
>
> "I'll", "will do", "by EOD", "sending"...
>
> Works for English. Completely breaks for Hinglish, casual speech, and delegations.
>
> Threw it out after 2 days.

**Tweet 3:**
> Wrong attempt #2: LLM prompt asking "is this message a commitment?"
>
> Works great for first-person promises.
>
> Completely fails for: "I need Sarthak to send the report by EOD" — the LLM correctly says "not a commitment by this person."
>
> But that message IS an accountability item for the sender.

**Tweet 4:**
> The fix: reframe the entire prompt around OWNERSHIP, not commitment.
>
> "Does the sender own the outcome if this doesn't happen?"
>
> Now "I need X to do Y by Z" correctly scores as high-confidence.
>
> One concept change. Accuracy went from ~70% to 20/20 on our test set.

**Tweet 5:**
> Short replies are their own problem.
>
> "ok", "sure", "haan will do" — these ARE commitments but have zero signal on their own.
>
> Solution: if message is ≤6 words, fetch last 5 messages for context, then re-evaluate.
>
> Context unlocks the meaning.

**Tweet 6:**
> Deployment lesson:
>
> Railway CLI deploys get blocked when GitHub auto-deploy is enabled.
>
> Spent 2 hours debugging why pushes weren't going live.
>
> Fix: just use the Railway dashboard. Deploy button. Simple.
>
> Always check the simple answer first.

**Tweet 7:**
> Silent bug that took longest to find:
>
> All accountability follow-up DMs were never sending.
>
> Root cause: `.is_("calendar_event_id", "not.null")` is wrong PostgREST syntax.
>
> Correct: `.not_.is_("calendar_event_id", "null")`
>
> Two characters. Broke the entire accountability loop silently for weeks.

**Tweet 8:**
> Current stack:
> - FastAPI + Uvicorn (async, fast)
> - Groq (Llama 3.3 70b) for inference — sub-second
> - Supabase (multi-tenant, RLS)
> - Composio for Google Calendar OAuth
> - APScheduler (no Redis/Celery needed)
> - Railway for hosting
>
> Total monthly infra cost for early users: ~$0

**Tweet 9:**
> What I'd do differently:
>
> 1. Talk to 20 customers before writing a single line of code
> 2. Test the AI prompt on 50 real messages before building around it
> 3. Ephemeral messages from day 1 — channel noise kills adoption immediately
>
> Lesson: distribution thinking before product thinking.

**Tweet 10:**
> We're open for early access now.
>
> If you run a team on Slack and things slip through, try it.
>
> If you're building LLM-based productivity tools, happy to compare notes.
>
> https://commitment-crawler-production.up.railway.app

---

## STANDALONE TWEETS (post these across different days)

**Tweet A (curiosity):**
> There are approximately 12 million daily active Slack users.
>
> Conservative estimate: each team makes 20+ commitment-style messages per day.
>
> Less than half get followed up on naturally.
>
> That's millions of dropped balls. Every. Single. Day.

**Tweet B (insight):**
> The problem with Slack reminders: you have to set them yourself.
>
> The problem with task managers: you have to add things yourself.
>
> The commitment that slips through is always the one you forgot to track.
>
> Passive detection is the only thing that actually works.

**Tweet C (product angle):**
> What if your Slack had an AI that watched every channel and privately told each person "hey, you just made a commitment — want to put it on your calendar?"
>
> No channel noise. No bot spam. Just a quiet tap on the shoulder.
>
> That's what we built. Early access now 👇
> https://commitment-crawler-production.up.railway.app
