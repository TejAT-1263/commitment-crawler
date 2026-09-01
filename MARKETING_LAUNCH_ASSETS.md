# Commitment Crawler — Real Launch Assets
*Updated: replaced AI marketing copy with actual platform rules + human drafts*

---

## THE PROBLEM WITH THE PREVIOUS VERSION

Every draft in the old file had these AI tells that get spotted instantly:

- Numbered lists with bold headers inside a Reddit post
- "Here's what I learned building X" as an opener
- Perfect narrative arc (problem → insight → solution → CTA)
- Bullet points for everything
- Em dashes used for dramatic pauses
- Phrases like "here's the honest breakdown" or "the counterintuitive lesson"
- Posts that are clearly pitches disguised as discussions

HN literally has a thread titled "HN is drowning in AI comments" and another
"Don't post generated/AI-edited comments. HN is for conversation between humans."
Reddit mods in tech subreddits have seen 10,000 of these. They know.

---

## PLATFORM RULES (actual, not assumed)

### Hacker News — Show HN
- Must be something people can actually try (not a landing page, not a signup wall)
- You have to be the builder and be there to discuss it
- Short title, short first comment, let the questions drive the thread
- ZERO marketing language in comments. Answer questions like a human.
- If someone asks something critical, say "good point, you're right" if they are
- HN readers hate: launch hype, vague claims, "AI-powered" as a feature
- HN readers like: specific technical decisions, honest tradeoffs, what you got wrong

**Problem for Commitment Crawler:** Slack OAuth is a signup barrier.
Solution: Mention this upfront. "It requires Slack install which I know is a
friction point — happy to answer what it does before you commit to that."

### Reddit r/SideProject
- Explicitly welcomes "I built this" posts
- Needs to be genuine. Real numbers, even bad ones. Real struggles.
- No headers, no bullet points, no structure in the post
- Conversational. Two to four paragraphs max.
- If you don't have users/revenue to share, say that honestly

### Reddit r/slack
- CHECK THE SIDEBAR BEFORE POSTING — rules change
- High likelihood of having strict self-promotion rules
- Safest play: don't post about your own product. Instead find threads
  where people ask "is there a tool that does X" and reply naturally
- If you do post: frame as "has anyone tried tools like this" not "I built X"

### Reddit r/startups
- Saturday is "Feedback and Critique" day — legitimately can post your product
- Rest of the week: only if genuinely asking for strategic advice, not pitching
- Mods are strict. Disclosure is required ("I'm the founder of X")

### Indie Hackers
- Revenue/MRR transparency is expected, not optional
- If you have $0 revenue, say $0. Community respects honesty
- Long posts are fine here unlike other platforms
- Tell your actual story, not the polished version

---

## WHAT TO DO BEFORE ANY OF THIS

Go to each of these communities and spend time as a human first:

r/slack — answer questions about Slack features, integrations, workarounds.
Don't mention your product. Do this for 2-3 weeks.

r/remotework — help people with WFH problems. Don't mention your product.

HN — comment on other Show HNs. Ask genuine questions. Build karma.

This isn't just "the 90/10 rule." It's that you need to understand what
each community actually talks about before you can speak their language.

---

## HUMAN DRAFTS — START POINTS ONLY, NOT FINAL COPY

Tej: These are rough starting shapes. You need to rewrite these in your
actual voice. Add your real numbers. Add the specific thing that frustrated
you before you built this. Remove any sentence that doesn't sound like you.
The goal is something a friend would text you, not something a startup would post.

---

### HACKER NEWS — SHOW HN

Title:
Show HN: Commitment Crawler – catches "I'll follow up" in Slack and privately reminds you

First comment (post this immediately after submitting):

Built this because I kept watching the same thing happen — someone says
something in Slack, everyone hears it, it scrolls away, nobody does it.

The hard part wasn't detection. It was the edge cases. "I'll try to get
to that" is not a commitment. "Someone should follow up" is not (no owner).
"I'll send it before the call" is. The classifier has to distinguish between
those reliably or it becomes noise.

We use [LLM] with a structured prompt extracting: commitment present,
owner (Slack user ID), action string, deadline. Biased toward precision over
recall — a false positive (nudging someone who wasn't committing) kills trust
faster than a miss.

One constraint: Slack OAuth install is required which I know removes the
"try without friction" bar. Happy to explain what it actually does or look
at any questions about the detection approach before you install.

https://www.commitmentcrawler.com

---

### r/SideProject — HONEST BUILD POST

[TEJ: Fill in the real numbers before posting. This post only works if the
numbers are real. If MRR is $0, say $0. People respect that more than vague.]

---

Title idea (don't use if it doesn't match reality):
Built a Slack bot for follow-through. Here's where I actually am.

Body (rough shape — rewrite this completely in your voice):

built commitmentcrawler.com over the past [X] months. it watches slack
channels for commitments people make ("i'll follow up," "i'll send it
by friday") and sends a private message to whoever said it. nothing
public. no manager dashboard. just a quiet thing that goes "hey you said
you'd do this."

current state:
[X] installs
[X] active users
$[X] MRR

what's working: people who try it tend to keep it. the retention is
[describe honestly].

what's not: distribution. i've been building and not marketing. this is
me starting to fix that.

if you're in a client-facing team that keeps dropping balls in slack,
i'd genuinely like you to try it. https://www.commitmentcrawler.com

also happy to answer anything about how the ai detection works, because
that's the interesting bit.

---

### r/slack — DON'T POST ABOUT YOUR OWN PRODUCT

Instead, find threads where someone asks something like:
"is there a way to track when someone commits to something in Slack?"
"anyone else frustrated when things promised in a channel just disappear?"

Then reply genuinely. Something like:

"yeah i've had the same frustration. built something for this actually —
happy to share if that's useful, or just know you're not alone in finding
this annoying"

That's it. No pitch. No links unless they ask. If they ask, send the link.
This converts better than any post.

---

### r/startups — SATURDAY FEEDBACK THREAD

[Only post on Saturdays in the dedicated feedback thread]

[TEJ: Replace placeholders with real answers]

Product: Commitment Crawler (commitmentcrawler.com)
Stage: [launched / pre-revenue / $X MRR]
What it does: Slack bot that detects promises made in conversation and
sends private reminders to whoever made them. No manual entry.
Who it's for: Agency teams, account managers, anyone client-facing who
loses things in Slack.
What feedback I need: Is the value prop clear from the homepage? Does
the pricing make sense? Would you try it?

---

### INDIE HACKERS — POST TEMPLATE

[TEJ: This needs to be your real story. IH readers have seen thousands
of these. The only thing that works is genuine. Replace everything in
brackets with truth.]

Title: [honest version of where you are, e.g. "8 months in, $X MRR, here's what's actually happening"]

Opening — do NOT start with "I built X because I saw a problem." Start with
the thing that is actually true and interesting about your situation right now.
What's the thing that keeps you up? What did you get wrong? What surprised you?

Then: what you built, in two sentences max. Then: real numbers.
Then: what you're trying to figure out. Ask for input on a specific thing.

---

### X / LINKEDIN — BUILD IN PUBLIC

Keep these under 150 words. No headers. No numbered lists.
Write like you're texting a friend who works in tech.

[TEJ: The best build in public posts are specific and slightly uncomfortable
to share. If it doesn't feel a little exposed, it's probably not interesting.]

Rough shapes (rewrite in your voice, add real specifics):

---

"missed a client deliverable last year because it was promised in slack
and nobody tracked it. built a bot to fix that. [X] months later, [real
stat about where you are].

still figuring out: [actual thing you're unsure about]

commitmentcrawler.com if curious"

---

"the thing i got wrong first building the commitment detector:

optimizing for catching more commitments.

the right thing to optimize for: not catching things that aren't commitments.

one false nudge on 'let me know if you need anything' and users stop
trusting it. took me [X] weeks to figure that out."

---

"[real number] people have installed commitment crawler.
[real number] of them are still using it after [X] days.
that [is / isn't] what i expected.

the ones who stick around tend to be [specific type of team/person].
the ones who don't tend to be [honest observation].

still not sure what to do with that."

---

## THE ONE THING

All of this only works if it sounds like you wrote it.

Not like a startup wrote it.
Not like a blog post.
Not like a launch template.

The test: would you say this exact sentence out loud to someone at a
coffee shop? If not, cut it.

