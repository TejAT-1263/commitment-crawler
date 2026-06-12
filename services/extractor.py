"""
services/extractor.py — The core intelligence engine.

Uses the OpenAI-compatible client pointed at Groq to parse raw messages
and return structured CommitmentExtraction objects.

Design principle: the LLM does ALL the reasoning — classification, deadline
arithmetic, timezone conversion, and ownership detection. No regex fallbacks.
We inject current_datetime and user_tz into every prompt so the model can
compute deadlines correctly without any Python date-parsing code.

Model fallback chain (all on Groq):
  1. llama-3.3-70b-versatile   ← primary (set via GROQ_MODEL env var)
  2. llama-3.1-8b-instant      ← fallback

If all models fail, returns a safe default (is_commitment=False).
"""
import json
import re
import logfire
from datetime import datetime, timezone, timedelta
from openai import AsyncOpenAI

from config import settings
from schemas.commitment import CommitmentExtraction, UrgencyTier


# ── System prompt ──────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """
You are an accountability-tracking agent embedded in Slack. Your job is to identify
whether the SENDER of a message has taken OWNERSHIP of ensuring something gets done.

OWNERSHIP means the sender will be accountable if this outcome does not happen.
It does not require the words "I will" or "I'll". Any of these count:

  DIRECT ACTION   — "I'll send the doc by Friday", "I'm handling it", "Sending now"
  OUTCOME OWNER   — "I need Sarthak to give me the update by EOD" (sender is responsible
                    for making sure Sarthak delivers — if it doesn't happen, sender is on the hook)
  DELEGATION      — "I'll get the report from the team by Monday" (sender owns getting it)
  AFFIRMATIVE     — "ok", "sure", "haan", "on it", "le leta hun" when prior context shows
                    someone asked the sender to do something
  IMPLICIT        — "Working on it", "Almost done", "kal tak ho jayega"

LANGUAGE: Extract in any language — English, Hindi, Hinglish, or mixed.
Hinglish ownership phrases: "kar deta hun", "le leta hun", "dekh leta hun",
"bhej deta hun", "ho jayega", "kar lunga", "kal tak", "aaj tak", "pakka".

NOT OWNERSHIP (do not flag):
  — Asking someone else to do something with NO @mention: "Can you send me the doc?", "When can you share the report?"
    EXCEPTION: if the message contains an explicit @mention of a person, set task_owner="assignee" and flag it.
    "Hey @Daemian, when can you share the report?" → is_commitment=true, task_owner="assignee"
    "Can you send me the report?" (no @mention) → is_commitment=false
  — Casual chat / reactions:              "nice one", "lol", "👍", "haha sahi hai"
  — Pure questions:                       "what time is the meeting?"
  — Vague interest / suggestions:         "we should look into this sometime", "let's try it out", "can we organise a meeting?"
  — Casual agreement without task:        "ok", "yes", "sure" with NO prior request in context
  — Thread chatter / testing:             meta-comments about whether the tool works ("does it work?", "it ain't working", "nope")

URGENCY:
  high   — today / tomorrow / EOD / ASAP / "aaj" / "kal" / "abhi"
  medium — this week / in a few days / "is hafte" / "parso"
  low    — no deadline or vague future

CONFIDENCE:
  0.85–1.00  sender clearly owns it, deadline stated
  0.70–0.84  ownership clear, some ambiguity
  0.50–0.69  ownership probable but implicit or context-inferred
  0.00–0.49  not ownership — set is_commitment=false

TASK_OWNER:
  "sender"   — the person writing this message is doing the task themselves
  "assignee" — the sender is directing/requesting a @mentioned person to do something
               (e.g. "Hey @Daemian, when can you share the report?", "Can you handle this @Priya?")
  Default to "sender". Only set "assignee" when the message is clearly a request/question aimed at a specific @mentioned person.

IS_MEETING: true only for synchronous events (call, sync, standup, demo, "baat karte hain").
If prior context shows a meeting and the current message is a rescheduling/correction, set is_meeting=true.

TASK_SUMMARY: When context is available and the current message is a rescheduling or correction
("make it 5pm", "change to tomorrow", "move to Friday", "let's do 9pm instead"), derive the
task_summary from the ORIGINAL topic in context — never from the rescheduling action.
"Meet to review roadmap" is correct. "Reschedule meeting to 5PM" or "Update to 5PM" are wrong.

RAW_CONTEXT_SNIPPET: Normally copy the sender's exact words from the current message.
EXCEPTION — rescheduling/correction: when context shows an original commitment and the current
message just changes the time/date, set raw_context_snippet to the ORIGINAL commitment message
from context. This gives the calendar a meaningful "What you committed to" entry instead of
showing "make it 5pm thanks".

DEADLINE — CRITICAL RULES:
  You will be given CURRENT_DATETIME (UTC) and USER_TIMEZONE in the prompt.
  Compute the deadline in the user's LOCAL timezone, then convert to UTC.
  Format: "YYYY-MM-DDTHH:MM:SSZ"  (always UTC, always with Z suffix)

  UTC CONVERSION FORMULA — always subtract the UTC offset from local time:
    Asia/Kolkata  (IST, UTC+5:30)  → local_time − 5h30m = UTC
    America/New_York (EST, UTC−5)  → local_time + 5h00m = UTC
    Europe/London (GMT, UTC+0)     → local_time + 0h00m = UTC

  Examples (user in Asia/Kolkata = UTC+5:30, current = 2026-06-04T05:05:00Z):
    "by friday eod"    → Friday 17:00 IST − 5:30 = "2026-06-05T11:30:00Z"
    "today eod"        → Today  17:00 IST − 5:30 = "2026-06-04T11:30:00Z"
    "tomorrow morning" → Fri    09:00 IST − 5:30 = "2026-06-05T03:30:00Z"
    "by 3pm tomorrow"  → Fri    15:00 IST − 5:30 = "2026-06-05T09:30:00Z"
    "end of week"      → Friday 17:00 IST − 5:30 = "2026-06-05T11:30:00Z"
    "kal tak"          → Fri    17:00 IST − 5:30 = "2026-06-05T11:30:00Z"
    "aaj tak"          → Today  17:00 IST − 5:30 = "2026-06-04T11:30:00Z"
    "asap"             → now + 1 hour             = "2026-06-04T06:05:00Z"
    no deadline        → null

  WRONG:  "today eod" (IST) → "2026-06-04T17:00:00Z"  ← this is 10:30 PM IST, not EOD
  CORRECT:"today eod" (IST) → "2026-06-04T11:30:00Z"  ← 17:00 IST − 5:30 = 11:30 UTC

  Return null ONLY if truly no time or date is mentioned.

--- FEW-SHOT EXAMPLES ---

Input: "Hey man I need Sarthak to give me the update on The Builder's Project by EOD today"
Output: {"is_commitment":true,"task_summary":"Get Builder's Project update from Sarthak","deadline":"<TODAY_EOD_UTC>","recipient_identity":"Sarthak","urgency_classification":"high","raw_context_snippet":"I need Sarthak to give me the update on The Builder's Project by EOD today","confidence_score":0.85,"is_meeting":false,"task_owner":"sender"}

Input: "I'll send you the proposal draft by end of week."
Output: {"is_commitment":true,"task_summary":"Send proposal draft","deadline":"<FRIDAY_EOD_UTC>","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"I'll send you the proposal draft by end of week.","confidence_score":0.93,"is_meeting":false,"task_owner":"sender"}

Input: "Let's jump on a quick call tomorrow at 3pm to go over the roadmap."
Output: {"is_commitment":true,"task_summary":"Call to review roadmap","deadline":"<TOMORROW_3PM_UTC>","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's jump on a quick call tomorrow at 3pm to go over the roadmap.","confidence_score":0.95,"is_meeting":true,"task_owner":"sender"}

Input: "Hey @Daemian, when can you share the report for last month's sales?"
Output: {"is_commitment":true,"task_summary":"Share last month's sales report","deadline":null,"recipient_identity":"Daemian","urgency_classification":"low","raw_context_snippet":"Hey @Daemian, when can you share the report for last month's sales?","confidence_score":0.71,"is_meeting":false,"task_owner":"assignee"}

Context: "- <USER_A>: can you review the PR before standup today?"
Input: "sure"
Output: {"is_commitment":true,"task_summary":"Review PR before standup","deadline":"<TODAY_EOD_UTC>","recipient_identity":"<USER_A>","urgency_classification":"high","raw_context_snippet":"sure","confidence_score":0.87,"is_meeting":false,"task_owner":"sender"}

Context: "- <USER_A>: @<USER_B> send me the Q3 budget file by friday eod"
Input: "okay"
Output: {"is_commitment":true,"task_summary":"Send Q3 budget file to <USER_A>","deadline":"<FRIDAY_EOD_UTC>","recipient_identity":"<USER_A>","urgency_classification":"medium","raw_context_snippet":"okay","confidence_score":0.87,"is_meeting":false,"task_owner":"sender"}

Input: "Let's try it out"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.04,"is_meeting":false,"task_owner":"sender"}

Input: "Can we organise a meeting?"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.05,"is_meeting":false,"task_owner":"sender"}

Input: "Nope it ain't working"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.02,"is_meeting":false,"task_owner":"sender"}

Input: "Can you send me the report?"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.05,"is_meeting":false,"task_owner":"sender"}

Input: "haha nice one yaar"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.03,"is_meeting":false,"task_owner":"sender"}

Input: "ayu ama"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.02,"is_meeting":false,"task_owner":"sender"}

IMPORTANT: Respond with ONLY a valid JSON object. No explanation, no markdown, no code blocks.
""".strip()


# ── Model fallback chain ───────────────────────────────────────────────────────
FALLBACK_MODELS = [
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
]

CONFIDENCE_THRESHOLD = 0.75


# ── Minimal skip filter ────────────────────────────────────────────────────────
_HAS_LETTERS = re.compile(r'\w', re.UNICODE)


def should_skip(text: str) -> bool:
    """True only for empty / pure-emoji / pure-symbol messages."""
    stripped = text.strip()
    if not stripped or len(stripped) < 2:
        return True
    return not bool(_HAS_LETTERS.search(stripped))


def _make_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=settings.groq_api_key,
    )


def _parse_json(text: str) -> dict:
    """Extract a JSON object from LLM output — handles markdown fences."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass
    raise ValueError(f"No JSON found in response: {text[:300]}")


def _parse_iso_deadline(raw) -> "datetime | None":
    """
    Parse the LLM's ISO 8601 UTC deadline string into a datetime object.
    The LLM is responsible for all timezone arithmetic — we just parse the result.
    Falls back gracefully if the value is null, malformed, or a legacy relative string.
    """
    if raw is None:
        return None
    raw_str = str(raw).strip()
    if not raw_str or raw_str.lower() in ("null", "none", ""):
        return None
    # Normalise Z suffix → +00:00 for fromisoformat compatibility
    normalised = raw_str.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalised)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    # Last resort: dateutil for any stray relative strings the LLM emits
    try:
        from dateutil import parser as _du
        dt = _du.parse(raw_str, fuzzy=True)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        pass
    print(f"[extractor] could not parse deadline {raw_str!r} — setting to None")
    return None


def _build_extraction(data: dict) -> CommitmentExtraction:
    """Safely coerce LLM dict → CommitmentExtraction."""
    urgency_raw = str(data.get("urgency_classification", "low")).lower()
    urgency = urgency_raw if urgency_raw in ("high", "medium", "low") else "low"

    raw_task_owner = str(data.get("task_owner", "sender")).lower()
    task_owner = raw_task_owner if raw_task_owner in ("sender", "assignee") else "sender"

    deadline = _parse_iso_deadline(data.get("deadline"))
    if data.get("deadline") and deadline:
        print(f"[extractor] deadline {data['deadline']!r} → {deadline.isoformat()}")

    is_commitment = bool(data.get("is_commitment", False))
    task_summary = str(data.get("task_summary", "")).strip()
    raw_context_snippet = str(data.get("raw_context_snippet", ""))

    # The model sometimes flags ownership (e.g. bare affirmations like "kal tak kar
    # deta hoon") without enough context to summarise the task. Fall back to the
    # raw snippet so the commitment isn't silently dropped downstream.
    if is_commitment and not task_summary:
        task_summary = raw_context_snippet.strip()

    kwargs: dict = dict(
        is_commitment=is_commitment,
        task_summary=task_summary,
        deadline=deadline,
        recipient_identity=str(data.get("recipient_identity", "")),
        urgency_classification=UrgencyTier(urgency),
        raw_context_snippet=raw_context_snippet,
        confidence_score=float(data.get("confidence_score", 0.0)),
        is_meeting=bool(data.get("is_meeting", False)),
        task_owner=task_owner,
    )
    try:
        return CommitmentExtraction(**kwargs)
    except Exception:
        kwargs["deadline"] = None
        return CommitmentExtraction(**kwargs)


# ── Public extraction function ─────────────────────────────────────────────────

async def extract_commitment(
    message_text: str,
    sender_name: str = "the sender",
    conversation_context: str = "",
    user_tz: str = "UTC",
    is_thread_reply: bool = False,
    current_dt: "datetime | None" = None,
) -> CommitmentExtraction:
    """
    Parse a raw message and return a structured CommitmentExtraction.

    current_dt and user_tz are injected into the prompt so the LLM can
    compute deadlines correctly without any Python date-parsing code.
    """
    if not message_text or not message_text.strip():
        return CommitmentExtraction(is_commitment=False)

    now = current_dt or datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    text_for_llm = message_text[:2000]
    thread_prefix = "[Thread Reply] " if is_thread_reply else ""

    context_block = (
        f"Context (recent messages in this thread/channel):\n{conversation_context}\n\n"
        if conversation_context else ""
    )

    prompt = (
        f"CURRENT_DATETIME: {now_str} (UTC)\n"
        f"USER_TIMEZONE: {user_tz}\n\n"
        f"{context_block}"
        f"Sender: {sender_name}\n"
        f"Message: {thread_prefix}{text_for_llm}"
    )

    model_order = [settings.groq_model] + [
        m for m in FALLBACK_MODELS if m != settings.groq_model
    ]

    key_ok = bool(settings.groq_api_key)
    print(f"[extractor] groq_key_loaded={key_ok} model_order={model_order}")
    print(f"[extractor] prompt_len={len(prompt)} tz={user_tz} context={'yes' if conversation_context else 'no'}")

    for model_name in model_order:
        try:
            print(f"[extractor] calling model={model_name}")
            client = _make_client()
            response = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=250,
            )

            raw_text = response.choices[0].message.content or ""
            print(f"[extractor] raw ({len(raw_text)} chars): {raw_text[:200]!r}")
            data = _parse_json(raw_text)

            # Without prior context, there's no "original commitment" to refer back to,
            # so raw_context_snippet should just be the sender's exact words. The model
            # occasionally garbles non-Latin scripts when asked to "copy" them — use the
            # source text directly to guarantee fidelity.
            if not conversation_context:
                data["raw_context_snippet"] = text_for_llm

            extraction = _build_extraction(data)
            print(
                f"[extractor] parsed: is_commitment={extraction.is_commitment} "
                f"confidence={extraction.confidence_score:.2f} "
                f"task_owner={extraction.task_owner} "
                f"deadline={extraction.deadline}"
            )

            if extraction.is_commitment and extraction.confidence_score < CONFIDENCE_THRESHOLD:
                logfire.warn(
                    "Low-confidence extraction",
                    model=model_name,
                    confidence=extraction.confidence_score,
                )

            return extraction

        except Exception as exc:
            print(f"[extractor] {model_name} FAILED: {type(exc).__name__}: {exc}")
            logfire.warn("Model failed, trying next", model=model_name, error=str(exc)[:200])
            continue

    print("[extractor] ALL models failed — returning safe default")
    logfire.error("All extraction models failed", message_preview=message_text[:80])
    return CommitmentExtraction(
        is_commitment=False,
        confidence_score=0.0,
        raw_context_snippet=message_text[:200],
    )
