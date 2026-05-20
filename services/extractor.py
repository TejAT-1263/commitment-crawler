"""
services/extractor.py — The core intelligence engine.

Uses the OpenAI-compatible client pointed at OpenRouter (free-tier LLMs)
to parse raw messages and return structured CommitmentExtraction objects.

Model fallback chain (all free on OpenRouter):
  1. meta-llama/llama-3.1-8b-instruct:free   ← primary
  2. mistralai/mistral-7b-instruct:free       ← fallback 1
  3. google/gemma-2-9b-it:free               ← fallback 2

If all models fail (rate limits, outage), returns a safe default.
"""
import json
import re
import logfire
from datetime import datetime, timezone, timedelta
from openai import AsyncOpenAI
from dateutil import parser as dateutil_parser

from config import settings
from schemas.commitment import CommitmentExtraction, UrgencyTier


# ── System prompt ──────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """
You are a commitment extraction agent for a team accountability tool. Your job is to
read a Slack message and determine whether the SENDER made a commitment to ensure
something gets done.

LANGUAGE: You understand messages in English, Hindi, Hinglish (Hindi+English mixed),
and any other language. Extract commitments regardless of language.
Common Hinglish commitment signals: "kar deta/deti hun" (I'll do it),
"bhej deta hun" (I'll send), "dekh leta hun" (I'll look into it),
"le leta hun" (I'll take care), "ho jayega" (will be done/taken care of),
"kar lunga/lungi" (I will do it), "main le raha hun" (I'm taking it),
"kal tak" (by tomorrow), "aaj tak / aaj EOD" (by today),
"parso tak" (by day after tomorrow), "is hafte" (this week),
"pakka" (definitely), "haan" / "han" (yes), "bilkul" (absolutely).
Hinglish affirmatives that imply commitment when context shows a request:
"haan kar deta hun", "theek hai karunga", "done kar deta hun", "le leta hun yaar".

RULES:
1. DIRECT commitment — sender promises to do something themselves:
   "I'll send the doc", "kar deta hun", "bhej raha hun abhi"

2. INDIRECT ownership — sender takes ownership of an OUTCOME:
   "I need Sarthak to give me the update by EOD" → sender owns getting it.
   "Main Sarthak se update le leta hun" → same, in Hinglish.
   Extract: what the sender is responsible for delivering or ensuring.

3. AFFIRMATIVE REPLIES — if conversation context is provided and the message is short,
   and context shows someone asked the sender to do something — extract the commitment
   from the request. Works in all languages: "sure", "haan", "bilkul", "theek hai",
   "han han", "ok done", "le leta hun".

4. DO NOT flag: casual chat, greetings, vague interest, pure questions, emoji reactions.
   "yaar kya haal hai" (what's up man) = not a commitment.
   "hahaha sahi hai" (haha that's right) = not a commitment.

URGENCY:
- high:   today or tomorrow ("aaj", "kal", "EOD", "ASAP", "abhi")
- medium: this week or in a few days ("is hafte", "parso", "2-3 din mein")
- low:    no deadline, vague, or "kabhi bhi" (whenever)

CONFIDENCE:
- 0.90-1.00: Crystal-clear, sender owns it, deadline present
- 0.70-0.89: Clear commitment, minor ambiguity
- 0.50-0.69: Probable, indirect, or inferred from context
- 0.00-0.49: Unlikely — set is_commitment=false

IS_MEETING:
- true:  synchronous event — call, sync, standup, catch-up, demo, "baat karte hain"
- false: async deliverable — doc, code, file, review, update

DEADLINE: Copy the sender's exact words in whatever language they used. Never convert to ISO.
Examples: "kal tak", "aaj EOD", "by Friday", "end of week", "parso subah tak", "tomorrow at 3pm"
Return null only if no deadline is mentioned at all.

FEW-SHOT EXAMPLES:

Input: "yaar design wild lag raha hai, lunch karte hain kabhi"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.05,"is_meeting":false}

Input: "main kal tak report bhej deta hun"
Output: {"is_commitment":true,"task_summary":"Send report","deadline":"kal tak","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"main kal tak report bhej deta hun","confidence_score":0.93,"is_meeting":false}

Input: "Main Sarthak se update le leta hun by EOD today"
Output: {"is_commitment":true,"task_summary":"Get update from Sarthak","deadline":"EOD today","recipient_identity":"Sarthak","urgency_classification":"high","raw_context_snippet":"Main Sarthak se update le leta hun by EOD today","confidence_score":0.88,"is_meeting":false}

Input: "Hey man I need Sarthak to give me the update on the Builder project by EOD today"
Output: {"is_commitment":true,"task_summary":"Get Builder project update from Sarthak","deadline":"EOD today","recipient_identity":"Sarthak","urgency_classification":"high","raw_context_snippet":"Hey man I need Sarthak to give me the update on the Builder project by EOD today","confidence_score":0.86,"is_meeting":false}

Input: "kal subah tak ho jayega, tension mat lo"
Output: {"is_commitment":true,"task_summary":"Complete the task","deadline":"kal subah tak","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"kal subah tak ho jayega, tension mat lo","confidence_score":0.84,"is_meeting":false}

Context: "- can you review the PR before standup?"
Input: "haan kar deta hun"
Output: {"is_commitment":true,"task_summary":"Review PR before standup","deadline":"before standup","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"haan kar deta hun","confidence_score":0.87,"is_meeting":false}

Context: "- yaar client ko email bhejni hai aaj"
Input: "le leta hun main"
Output: {"is_commitment":true,"task_summary":"Send client email today","deadline":"aaj","recipient_identity":"client","urgency_classification":"high","raw_context_snippet":"le leta hun main","confidence_score":0.85,"is_meeting":false}

Context: "- Can you send me the credentials by today?"
Input: "ok"
Output: {"is_commitment":true,"task_summary":"Send credentials","deadline":"today","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"ok","confidence_score":0.82,"is_meeting":false}

Context: "- Can you ping me once you're done?"
Input: "yep will do"
Output: {"is_commitment":true,"task_summary":"Send update when done","deadline":null,"recipient_identity":"message recipient","urgency_classification":"low","raw_context_snippet":"yep will do","confidence_score":0.80,"is_meeting":false}

Input: "I will build out the FastAPI endpoints and push them before 5 PM tomorrow."
Output: {"is_commitment":true,"task_summary":"Build and push FastAPI endpoints","deadline":"tomorrow at 5pm","recipient_identity":"project partner","urgency_classification":"high","raw_context_snippet":"I will build out the FastAPI endpoints and push them before 5 PM tomorrow.","confidence_score":0.98,"is_meeting":false}

Input: "Sure, I'll send you the proposal draft by end of week."
Output: {"is_commitment":true,"task_summary":"Send proposal draft","deadline":"end of week","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"I'll send you the proposal draft by end of week.","confidence_score":0.92,"is_meeting":false}

Input: "Let's jump on a quick call tomorrow at 3pm to go over the roadmap."
Output: {"is_commitment":true,"task_summary":"Call to review roadmap","deadline":"tomorrow at 3pm","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's jump on a quick call tomorrow at 3pm to go over the roadmap.","confidence_score":0.95,"is_meeting":true}

Input: "I will schedule up a rohan meet on this wednesday at 4:40pm."
Output: {"is_commitment":true,"task_summary":"Schedule Rohan meet","deadline":"this wednesday at 4:40pm","recipient_identity":"Rohan","urgency_classification":"medium","raw_context_snippet":"I will schedule up a rohan meet on this wednesday at 4:40pm.","confidence_score":0.95,"is_meeting":true}

Input: "lol yeah totally"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.05,"is_meeting":false}

IMPORTANT: Respond with ONLY a valid JSON object. No explanation, no markdown, no code blocks.
""".strip()


# ── Model fallback chain (all free on Groq) ────────────────────────────────────
FALLBACK_MODELS = [
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
]

CONFIDENCE_THRESHOLD = 0.75

# ── Minimal skip filter — only skips what is CERTAINLY not a commitment ────────
# Human language is too varied to pre-filter with regex without missing things.
# We skip only: empty messages and messages with zero letter characters
# (pure emoji reactions, single numbers, stickers). Everything else → LLM.

# Matches any letter from Latin, Devanagari (Hindi), Arabic, Bengali, Tamil,
# Telugu, Kannada, Gujarati, Punjabi/Gurmukhi, and other Unicode letter ranges.
_HAS_LETTERS = re.compile(r'\w', re.UNICODE)


def should_skip(text: str) -> bool:
    """
    True only for messages that are provably not human commitments:
    empty strings, whitespace-only, or pure emoji/symbol/number messages.
    Works for English, Hindi (Devanagari), Hinglish, and any Unicode language.
    """
    stripped = text.strip()
    if not stripped or len(stripped) < 2:
        return True
    # No word characters at all → pure emoji, GIF caption, lone number
    return not bool(_HAS_LETTERS.search(stripped))


def _make_client() -> AsyncOpenAI:
    return AsyncOpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=settings.groq_api_key,
    )


def _parse_json(text: str) -> dict:
    """Extract a JSON object from LLM output — handles markdown fences."""
    text = text.strip()

    # Direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Strip markdown code fences
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # Find first {...} block
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            pass

    raise ValueError(f"No JSON found in response: {text[:300]}")


def _resolve_deadline(raw) -> "datetime | None":
    """
    Convert whatever the LLM returned as a deadline into an absolute UTC datetime.

    Handles:
      - None / null          → None
      - ISO strings          → parsed directly
      - Relative day names   → next occurrence ("Friday" → next Friday at 17:00 UTC)
      - Common phrases       → "tomorrow", "end of week", "next week", "eod", "asap"
      - Anything else        → fuzzy dateutil parse; if still past, bump +7 days
    """
    if raw is None:
        return None

    raw_str = str(raw).strip()
    if not raw_str or raw_str.lower() == "null":
        return None

    now = datetime.now(timezone.utc)

    # Map weekday names to Python weekday numbers (Mon=0 … Sun=6)
    WEEKDAYS = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6,
    }

    lower = raw_str.lower()

    # ── Hindi/Hinglish temporal phrases (checked first) ───────────────────────
    # "kal" = tomorrow, "kal tak" = by tomorrow
    if re.search(r'\bkal\b', lower):
        base = (now + timedelta(days=1))
        if re.search(r'\bsubah\b', lower):            # kal subah = tomorrow morning
            return base.replace(hour=9, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
        if re.search(r'\bshaam\b', lower):            # kal shaam = tomorrow evening
            return base.replace(hour=18, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
        # Try to extract a time like "kal 5 baje" or "kal 3pm"
        try:
            p = dateutil_parser.parse(raw_str, fuzzy=True, default=base.replace(hour=17, minute=0, second=0, microsecond=0))
            return base.replace(hour=p.hour, minute=p.minute, second=0, microsecond=0, tzinfo=timezone.utc)
        except Exception:
            return base.replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # "aaj" = today, "aaj tak / aaj EOD" = by today EOD
    if re.search(r'\baaj\b', lower):
        if re.search(r'\bsubah\b', lower):
            return now.replace(hour=9, minute=0, second=0, microsecond=0)
        if re.search(r'\bshaam\b', lower):
            return now.replace(hour=18, minute=0, second=0, microsecond=0)
        return now.replace(hour=17, minute=0, second=0, microsecond=0)

    # "parso" = day after tomorrow
    if re.search(r'\bparso\b', lower):
        return (now + timedelta(days=2)).replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # "is hafte" / "is week mein" = this week (by Friday)
    if re.search(r'\bis\s+(hafte|week)\b', lower):
        days_to_friday = (4 - now.weekday()) % 7 or 7
        return (now + timedelta(days=days_to_friday)).replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # "X din mein / din tak / din ke andar" = in X days
    _days_match = re.search(r'(\d+)\s*din\s*(mein|tak|ke\s+andar)?', lower)
    if _days_match:
        days = int(_days_match.group(1))
        return (now + timedelta(days=days)).replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # ── Named weekdays (bare or prefixed with "this"/"next") ─────────────────
    # Strip "this " or "next " prefix to get the core weekday
    core = lower.removeprefix("this ").removeprefix("next ")

    if core in WEEKDAYS or lower in WEEKDAYS:
        day_key = core if core in WEEKDAYS else lower
        target_wd = WEEKDAYS[day_key]
        days_ahead = (target_wd - now.weekday()) % 7
        if days_ahead == 0:
            days_ahead = 7          # same weekday today → next occurrence
        target = now + timedelta(days=days_ahead)
        # Try to extract a time component from the original string (e.g. "at 4:40pm")
        try:
            parsed_time = dateutil_parser.parse(raw_str, fuzzy=True, default=target.replace(hour=17, minute=0, second=0, microsecond=0))
            return target.replace(hour=parsed_time.hour, minute=parsed_time.minute, second=0, microsecond=0, tzinfo=timezone.utc)
        except Exception:
            return target.replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # ── Common relative phrases ───────────────────────────────────────────────
    if lower in ("today", "eod", "end of day", "by eod", "by end of day"):
        return now.replace(hour=17, minute=0, second=0, microsecond=0)

    if lower in ("tomorrow", "tmrw", "tmr") or lower.startswith(("tomorrow at", "tmrw at", "tmr at")):
        base = (now + timedelta(days=1)).replace(hour=17, minute=0, second=0, microsecond=0)
        try:
            parsed_time = dateutil_parser.parse(raw_str, fuzzy=True, default=base)
            return base.replace(hour=parsed_time.hour, minute=parsed_time.minute, second=0, microsecond=0, tzinfo=timezone.utc)
        except Exception:
            return base.replace(tzinfo=timezone.utc)

    if lower in ("end of week", "eow", "this friday", "by friday", "by end of week"):
        days_ahead = (4 - now.weekday()) % 7 or 7
        return (now + timedelta(days=days_ahead)).replace(hour=17, minute=0, second=0, microsecond=0)

    if lower in ("next week", "beginning of next week", "start of next week"):
        days_ahead = (7 - now.weekday()) % 7 or 7
        return (now + timedelta(days=days_ahead)).replace(hour=9, minute=0, second=0, microsecond=0)

    if lower in ("asap", "immediately", "urgently", "right away"):
        return now + timedelta(hours=2)

    # ── ISO / structured strings — let dateutil handle them ──────────────────
    try:
        parsed = dateutil_parser.parse(raw_str, fuzzy=True, default=now)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        # If dateutil resolved to a past date (e.g. last Friday), push forward one week
        if parsed < now:
            parsed += timedelta(weeks=1)
        return parsed
    except Exception:
        print(f"[extractor] could not resolve deadline {raw_str!r} — setting to None")
        return None


def _build_extraction(data: dict) -> CommitmentExtraction:
    """
    Safely coerce LLM dict into a CommitmentExtraction.

    LLMs frequently return relative deadline strings like "Friday", "end of week",
    or "tomorrow" which Pydantic cannot parse as ISO datetimes. We attempt to build
    with the raw deadline first; if Pydantic raises a ValidationError on it, we
    retry with deadline=None so the rest of the extraction is never discarded.
    """
    urgency_raw = str(data.get("urgency_classification", "low")).lower()
    urgency = urgency_raw if urgency_raw in ("high", "medium", "low") else "low"

    resolved_deadline = _resolve_deadline(data.get("deadline"))
    if data.get("deadline") and resolved_deadline:
        print(f"[extractor] deadline {data['deadline']!r} → {resolved_deadline.isoformat()}")

    kwargs: dict = dict(
        is_commitment=bool(data.get("is_commitment", False)),
        task_summary=str(data.get("task_summary", "")),
        deadline=resolved_deadline,
        recipient_identity=str(data.get("recipient_identity", "")),
        urgency_classification=UrgencyTier(urgency),
        raw_context_snippet=str(data.get("raw_context_snippet", "")),
        confidence_score=float(data.get("confidence_score", 0.0)),
        is_meeting=bool(data.get("is_meeting", False)),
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
) -> CommitmentExtraction:
    """
    Parse a raw message and return a structured CommitmentExtraction.

    When conversation_context is provided (recent prior messages), it is
    prepended so the LLM can understand short affirmative replies like
    "ok", "sure", "on it".

    Tries each model in FALLBACK_MODELS in order. If all fail, returns a
    safe default (is_commitment=False) — never raises.
    """
    if not message_text or not message_text.strip():
        return CommitmentExtraction(is_commitment=False)

    text_for_llm = message_text[:2000] if len(message_text) > 2000 else message_text

    if conversation_context:
        prompt = (
            f"Context (recent messages before this one):\n{conversation_context}\n\n"
            f"Sender: {sender_name}\n"
            f"Message: {text_for_llm}"
        )
    else:
        prompt = f"Sender: {sender_name}\nMessage: {text_for_llm}"

    model_order = [settings.groq_model] + [
        m for m in FALLBACK_MODELS if m != settings.groq_model
    ]

    key_ok = bool(settings.groq_api_key)
    print(f"[extractor] groq_key_loaded={key_ok} key_prefix={settings.groq_api_key[:8]!r} model_order={model_order}")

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
                max_tokens=200,
            )

            raw_text = response.choices[0].message.content or ""
            print(f"[extractor] raw ({len(raw_text)} chars): {raw_text[:200]!r}")
            data = _parse_json(raw_text)
            extraction = _build_extraction(data)
            print(f"[extractor] parsed: is_commitment={extraction.is_commitment} confidence={extraction.confidence_score:.2f}")

            if extraction.is_commitment and extraction.confidence_score < CONFIDENCE_THRESHOLD:
                logfire.warn(
                    "Low-confidence extraction",
                    model=model_name,
                    confidence=extraction.confidence_score,
                )

            return extraction

        except Exception as exc:
            print(f"[extractor] {model_name} FAILED: {type(exc).__name__}: {exc}")
            logfire.warn(
                "Model failed, trying next",
                model=model_name,
                error=str(exc)[:200],
            )
            continue

    print(f"[extractor] ALL models failed — returning safe default")
    logfire.error("All extraction models failed", message_preview=message_text[:80])
    return CommitmentExtraction(
        is_commitment=False,
        confidence_score=0.0,
        raw_context_snippet=message_text[:200],
    )
