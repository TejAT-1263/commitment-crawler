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
You are a forensic operational compliance agent. Your job is to read a message
and extract whether the SENDER made a commitment to do something.

RULES:
1. Only flag actions the SENDER has taken ownership of completing.
   Do NOT flag requests or tasks assigned TO the sender by others.
2. Discard casual, low-intent phrases: "Yeah, let's look into that eventually!"
3. Flag explicit professional intent: "I'll ping you the link", "I'm on it",
   "Let me check and update the thread".
4. Return is_commitment=false for greetings, questions, reactions, vague interest.

URGENCY:
- high:   deadline is today or tomorrow (explicit or implied)
- medium: deadline is this week or within a few days
- low:    no deadline, vague, or "eventually"

CONFIDENCE:
- 0.90-1.00: Crystal-clear commitment with named recipient and deadline
- 0.70-0.89: Clear commitment, minor ambiguity
- 0.50-0.69: Probable but indirect phrasing
- 0.00-0.49: Unlikely — return is_commitment=false

IS_MEETING:
- true:  synchronous real-time interaction — calls, syncs, standups, catch-ups, demos, 1:1s
- false: async deliverable — sending files, reviewing docs, pushing code, completing tasks

DEADLINE RULES — very important:
- Copy the deadline EXACTLY as the sender said it. Do NOT convert to ISO.
- Examples: "this wednesday at 4:40pm", "tomorrow at 3pm", "friday", "end of week", "next monday morning"
- Only return null if there is genuinely no deadline mentioned at all.

FEW-SHOT EXAMPLES:

Input: "That design looks wild! Let's grab lunch sometime next month."
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.12,"is_meeting":false}

Input: "I will build out the FastAPI webhook endpoints and push them before 5 PM tomorrow."
Output: {"is_commitment":true,"task_summary":"Build and push FastAPI webhooks","deadline":"tomorrow at 5pm","recipient_identity":"project partner","urgency_classification":"high","raw_context_snippet":"I will build out the FastAPI webhook endpoints and push them before 5 PM tomorrow.","confidence_score":0.98,"is_meeting":false}

Input: "Sure, I'll send you the proposal draft by end of week."
Output: {"is_commitment":true,"task_summary":"Send proposal draft","deadline":"end of week","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"I'll send you the proposal draft by end of week.","confidence_score":0.92,"is_meeting":false}

Input: "Let's jump on a quick call tomorrow at 3pm to go over the roadmap."
Output: {"is_commitment":true,"task_summary":"Call to review roadmap","deadline":"tomorrow at 3pm","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's jump on a quick call tomorrow at 3pm to go over the roadmap.","confidence_score":0.95,"is_meeting":true}

Input: "I will schedule up a rohan meet on this wednesday at 4:40pm."
Output: {"is_commitment":true,"task_summary":"Schedule Rohan meet","deadline":"this wednesday at 4:40pm","recipient_identity":"Rohan","urgency_classification":"medium","raw_context_snippet":"I will schedule up a rohan meet on this wednesday at 4:40pm.","confidence_score":0.95,"is_meeting":true}

Input: "Can we sync on Friday? I'll set up the meeting invite."
Output: {"is_commitment":true,"task_summary":"Set up meeting invite for Friday","deadline":null,"recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"Can we sync on Friday? I'll set up the meeting invite.","confidence_score":0.93,"is_meeting":true}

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
) -> CommitmentExtraction:
    """
    Parse a raw message and return a structured CommitmentExtraction.

    Tries each model in FALLBACK_MODELS in order. If all fail, returns a
    safe default (is_commitment=False) — never raises.
    """
    if not message_text or not message_text.strip():
        return CommitmentExtraction(is_commitment=False)

    # Truncate very long messages to prevent token overflow while keeping key content
    text_for_llm = message_text[:2000] if len(message_text) > 2000 else message_text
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
                max_tokens=450,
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
