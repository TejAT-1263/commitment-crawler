"""
services/extractor.py — The core intelligence engine.

Uses the OpenAI-compatible client pointed at Groq to parse raw messages
and return structured CommitmentExtraction objects.

Model fallback chain (all on Groq):
  1. llama-3.3-70b-versatile   ← primary (set via GROQ_MODEL env var)
  2. llama-3.1-8b-instant      ← fallback 1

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
  — Asking someone else to do something:  "Can you send me the doc?"
  — Casual chat / reactions:              "nice one", "lol", "👍", "haha sahi hai"
  — Pure questions:                       "what time is the meeting?"
  — Vague interest:                       "we should look into this sometime"

URGENCY:
  high   — today / tomorrow / EOD / ASAP / "aaj" / "kal" / "abhi"
  medium — this week / in a few days / "is hafte" / "parso"
  low    — no deadline or vague future

CONFIDENCE:
  0.85–1.00  sender clearly owns it, deadline stated
  0.70–0.84  ownership clear, some ambiguity
  0.50–0.69  ownership probable but implicit or context-inferred
  0.00–0.49  not ownership — set is_commitment=false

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

DEADLINE: Copy the sender's exact time/date words ONLY — e.g. "9PM", "tomorrow", "EOD",
"Friday 3pm", "aaj sham tak". A deadline MUST be a time or date expression.
NEVER copy conversational filler ("thanks for reminding", "appreciate it", "my bad") as a deadline.
If the message contains a clock time or date, that is the deadline. Return null only if
truly no time or date is mentioned.

--- FEW-SHOT EXAMPLES ---

Input: "Hey man I need Sarthak to give me the update on The Builder's Project by EOD today"
Output: {"is_commitment":true,"task_summary":"Get Builder's Project update from Sarthak","deadline":"EOD today","recipient_identity":"Sarthak","urgency_classification":"high","raw_context_snippet":"I need Sarthak to give me the update on The Builder's Project by EOD today","confidence_score":0.85,"is_meeting":false}

Input: "I need the design files from Priya before the client call"
Output: {"is_commitment":true,"task_summary":"Get design files from Priya before client call","deadline":"before client call","recipient_identity":"Priya","urgency_classification":"high","raw_context_snippet":"I need the design files from Priya before the client call","confidence_score":0.83,"is_meeting":false}

Input: "main Sarthak se update le leta hun by EOD"
Output: {"is_commitment":true,"task_summary":"Get update from Sarthak","deadline":"EOD","recipient_identity":"Sarthak","urgency_classification":"high","raw_context_snippet":"main Sarthak se update le leta hun by EOD","confidence_score":0.88,"is_meeting":false}

Input: "I'll send you the proposal draft by end of week."
Output: {"is_commitment":true,"task_summary":"Send proposal draft","deadline":"end of week","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"I'll send you the proposal draft by end of week.","confidence_score":0.93,"is_meeting":false}

Input: "main kal tak report bhej deta hun"
Output: {"is_commitment":true,"task_summary":"Send report","deadline":"kal tak","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"main kal tak report bhej deta hun","confidence_score":0.92,"is_meeting":false}

Input: "kal subah tak ho jayega, tension mat lo"
Output: {"is_commitment":true,"task_summary":"Complete task","deadline":"kal subah tak","recipient_identity":"message recipient","urgency_classification":"medium","raw_context_snippet":"kal subah tak ho jayega, tension mat lo","confidence_score":0.82,"is_meeting":false}

Input: "I will build out the FastAPI endpoints and push before 5 PM tomorrow."
Output: {"is_commitment":true,"task_summary":"Build and push FastAPI endpoints","deadline":"tomorrow at 5pm","recipient_identity":"project partner","urgency_classification":"high","raw_context_snippet":"I will build out the FastAPI endpoints and push before 5 PM tomorrow.","confidence_score":0.98,"is_meeting":false}

Input: "Let's jump on a quick call tomorrow at 3pm to go over the roadmap."
Output: {"is_commitment":true,"task_summary":"Call to review roadmap","deadline":"tomorrow at 3pm","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's jump on a quick call tomorrow at 3pm to go over the roadmap.","confidence_score":0.95,"is_meeting":true}

Context: "- Can you review the PR before standup?"
Input: "sure"
Output: {"is_commitment":true,"task_summary":"Review PR before standup","deadline":"before standup","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"sure","confidence_score":0.87,"is_meeting":false}

Context: "- yaar client ko email bhejni hai aaj"
Input: "le leta hun main"
Output: {"is_commitment":true,"task_summary":"Send client email","deadline":"aaj","recipient_identity":"client","urgency_classification":"high","raw_context_snippet":"le leta hun main","confidence_score":0.85,"is_meeting":false}

Context: "- can you handle the deployment tonight?"
Input: "haan kar deta hun"
Output: {"is_commitment":true,"task_summary":"Handle deployment tonight","deadline":"tonight","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"haan kar deta hun","confidence_score":0.87,"is_meeting":false}

Context: "- Let's meet tomorrow at 3pm to go over the product roadmap"
Input: "actually make it 5pm, something came up"
Output: {"is_commitment":true,"task_summary":"Meet to go over the product roadmap","deadline":"5pm","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's meet tomorrow at 3pm to go over the product roadmap","confidence_score":0.91,"is_meeting":true}

Context: "- Let's catch up at 10am on Friday to review the Q2 numbers"
Input: "move it to 2pm Friday instead, morning got blocked"
Output: {"is_commitment":true,"task_summary":"Catch up to review the Q2 numbers","deadline":"2pm Friday","recipient_identity":"message recipient","urgency_classification":"high","raw_context_snippet":"Let's catch up at 10am on Friday to review the Q2 numbers","confidence_score":0.93,"is_meeting":true}

Input: "Can you send me the report?"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.05,"is_meeting":false}

Input: "haha nice one yaar"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.03,"is_meeting":false}

Input: "lol yeah totally"
Output: {"is_commitment":false,"task_summary":"","deadline":null,"recipient_identity":"","urgency_classification":"low","raw_context_snippet":"","confidence_score":0.04,"is_meeting":false}

IMPORTANT: Respond with ONLY a valid JSON object. No explanation, no markdown, no code blocks.
""".strip()


# ── Model fallback chain (all free on Groq) ────────────────────────────────────
FALLBACK_MODELS = [
    "llama-3.1-8b-instant",
    "llama-3.3-70b-versatile",
]

CONFIDENCE_THRESHOLD = 0.75

# ── Circuit breaker (per model) ───────────────────────────────────────────────
# After 3 consecutive failures within 60 seconds, skip a model for 5 minutes.
# Prevents one Groq outage from exhausting all workers with 90-second timeouts.
import time as _time

_CB_FAILURE_THRESHOLD = 3    # failures before opening
_CB_FAILURE_WINDOW    = 60   # seconds in which failures are counted
_CB_COOLDOWN          = 300  # seconds to wait before retrying (circuit open)

# Per-model state: {"model_name": {"failures": [timestamps], "open_until": float}}
_cb_state: dict[str, dict] = {}


def _cb_should_skip(model: str) -> bool:
    """Return True if the circuit is open and the model should be skipped."""
    state = _cb_state.get(model)
    if not state:
        return False
    open_until = state.get("open_until", 0)
    if open_until and _time.time() < open_until:
        return True
    return False


def _cb_record_failure(model: str) -> None:
    """Record a failure. Open the circuit if threshold is crossed."""
    now = _time.time()
    state = _cb_state.setdefault(model, {"failures": [], "open_until": 0})
    # Prune old failures outside the window
    state["failures"] = [t for t in state["failures"] if now - t < _CB_FAILURE_WINDOW]
    state["failures"].append(now)
    if len(state["failures"]) >= _CB_FAILURE_THRESHOLD:
        state["open_until"] = now + _CB_COOLDOWN
        logfire.warn(
            "Circuit breaker opened for Groq model",
            model=model,
            cooldown_secs=_CB_COOLDOWN,
        )
        print(f"[extractor] CIRCUIT OPEN: {model} — skipping for {_CB_COOLDOWN}s")


def _cb_record_success(model: str) -> None:
    """Reset circuit state after a successful call."""
    if model in _cb_state:
        _cb_state[model] = {"failures": [], "open_until": 0}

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


_groq_client: AsyncOpenAI | None = None

def _get_client() -> AsyncOpenAI:
    global _groq_client
    if _groq_client is None:
        _groq_client = AsyncOpenAI(
            base_url="https://api.groq.com/openai/v1",
            api_key=settings.groq_api_key,
        )
    return _groq_client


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
    if lower in ("now", "right now", "immediately", "asap", "urgently", "right away", "abhi"):
        return now + timedelta(hours=1)

    if lower in ("tonight", "aaj raat", "aaj raat tak"):
        return now.replace(hour=21, minute=0, second=0, microsecond=0)

    # "today" with explicit time: "today at 10:45 AM", "10:45 AM today"
    # Must come before the bare "today" exact-match block to prevent the
    # dateutil fallback from bumping past times +7 days.
    if "today" in lower and re.search(r'\d{1,2}:\d{2}|\d{1,2}\s*(?:am|pm)', lower):
        base = now.replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
        try:
            p = dateutil_parser.parse(raw_str, fuzzy=True, default=base)
            return now.replace(hour=p.hour, minute=p.minute, second=0, microsecond=0, tzinfo=timezone.utc)
        except Exception:
            return now.replace(hour=17, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    if lower in ("today", "eod", "end of day", "by eod", "by end of day",
                  "eod today", "by eod today", "today eod", "end of day today",
                  "by end of day today", "aaj eod", "aaj tak"):
        return now.replace(hour=17, minute=0, second=0, microsecond=0)

    if lower in ("tomorrow morning", "tmrw morning", "tmr morning", "kal subah"):
        return (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    if lower in ("tomorrow evening", "tomorrow night", "kal shaam", "kal raat"):
        return (now + timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)

    # "tomorrow" anywhere in string: "9 PM tomorrow", "tomorrow at 9 PM", bare "tomorrow"
    # Regex word boundary prevents partial matches; fuzzy dateutil extracts the
    # time component while base anchors the DATE to tomorrow.
    if re.search(r'\b(tomorrow|tmrw|tmr)\b', lower):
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

    print(f"[extractor] prompt_len={len(prompt)} context={'yes' if conversation_context else 'no'}")
    for model_name in model_order:
        # Circuit breaker: skip models that have been failing repeatedly
        if _cb_should_skip(model_name):
            print(f"[extractor] CIRCUIT OPEN — skipping {model_name}")
            continue

        try:
            print(f"[extractor] calling model={model_name}")
            client = _get_client()
            response = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=200,
                response_format={"type": "json_object"},
            )

            raw_text = response.choices[0].message.content or ""
            print(f"[extractor] raw ({len(raw_text)} chars): {raw_text[:200]!r}")
            data = _parse_json(raw_text)
            extraction = _build_extraction(data)
            print(f"[extractor] parsed: is_commitment={extraction.is_commitment} confidence={extraction.confidence_score:.2f}")

            _cb_record_success(model_name)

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
            _cb_record_failure(model_name)
            continue

    print(f"[extractor] ALL models failed — returning safe default")
    logfire.error("All extraction models failed", message_preview=message_text[:80])
    return CommitmentExtraction(
        is_commitment=False,
        confidence_score=0.0,
        raw_context_snippet=message_text[:200],
    )
