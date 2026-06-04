"""
services/calendar.py — Google Calendar integration via direct Google API.

Each user connects their Google Calendar via OAuth once (/connect-calendar).
We store their refresh token in the google_tokens table and use it directly
with google-api-python-client — no third-party middleware.

The Google API client is synchronous. Every call runs in a thread-pool
executor so it never blocks the async event loop.
"""
import asyncio
import uuid
import logfire
from datetime import datetime, timedelta, timezone
from typing import Optional

from googleapiclient.discovery import build
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request

from config import settings
from db.client import (
    update_commitment_status,
    get_commitment,
    get_google_tokens,
    update_google_token_access,
)
from schemas.commitment import CommitmentRecord, UrgencyTier

# ── Slack workspace member cache (keyed by bot_token, 5-min TTL) ─────────────
_members_cache: dict[str, tuple[float, list]] = {}
_MEMBERS_CACHE_TTL = 300
_MAX_CACHE_ENTRIES = 50


def _estimate_duration_minutes(urgency: UrgencyTier, is_meeting: bool = False) -> int:
    if is_meeting:
        return 30
    return {UrgencyTier.HIGH: 30, UrgencyTier.MEDIUM: 45, UrgencyTier.LOW: 60}.get(urgency, 45)


def _resolve_start_time(record: CommitmentRecord) -> datetime:
    now = datetime.now(timezone.utc)
    is_meeting = getattr(record, "is_meeting", False)
    if record.deadline:
        return record.deadline
    if record.urgency_classification == UrgencyTier.HIGH:
        return now + timedelta(hours=2)
    tomorrow_9am = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    if record.urgency_classification == UrgencyTier.MEDIUM:
        return tomorrow_9am
    return (now + timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)


async def _get_user_timezone(user_id: str, bot_token: str) -> str:
    if not bot_token:
        return "UTC"
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        tz = resp.get("user", {}).get("tz", "")
        if tz:
            return tz
    except Exception as exc:
        print(f"[calendar] timezone lookup failed for {user_id}: {exc}")
    return "UTC"


async def _get_cached_members(bot_token: str) -> list:
    import time as _time
    now = _time.time()
    cached = _members_cache.get(bot_token)
    if cached:
        ts, members = cached
        if now - ts < _MEMBERS_CACHE_TTL:
            return members
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_list()
        members = resp.get("members", [])
        if len(_members_cache) >= _MAX_CACHE_ENTRIES:
            oldest_key = min(_members_cache, key=lambda k: _members_cache[k][0])
            del _members_cache[oldest_key]
        _members_cache[bot_token] = (now, members)
        return members
    except Exception as exc:
        print(f"[calendar] users_list fetch failed: {exc}")
        return []


async def _resolve_recipient_email(recipient_identity: str, bot_token: str) -> Optional[str]:
    if not recipient_identity or not bot_token:
        return None
    try:
        members = await _get_cached_members(bot_token)
        # Strip leading @ and normalise
        name_lower = recipient_identity.lower().strip().lstrip("@")
        for member in members:
            if member.get("deleted") or member.get("is_bot"):
                continue
            profile = member.get("profile", {})
            display = (profile.get("display_name") or "").lower().lstrip("@")
            real    = (profile.get("real_name") or "").lower()
            first   = (profile.get("first_name") or "").lower()
            email   = profile.get("email", "")
            if not email:
                continue
            # Exact or substring match on display name, real name, or first name
            if (name_lower == display or name_lower in display or
                    name_lower == real or name_lower in real or
                    name_lower == first):
                return email
    except Exception as exc:
        print(f"[calendar] recipient email lookup failed: {exc}")
    return None


async def _get_user_email_by_id(user_id: str, bot_token: str) -> Optional[str]:
    """Fetch a user's email directly by their Slack user ID."""
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp    = await client.users_info(user=user_id)
        email   = resp.get("user", {}).get("profile", {}).get("email", "")
        return email or None
    except Exception as exc:
        print(f"[calendar] email lookup by ID failed for {user_id}: {exc}")
    return None


async def _resolve_all_mention_emails(text: str, bot_token: str) -> list[str]:
    """
    Extract all mentions from text and resolve each to a Slack email.
    Handles both raw Slack format <@UXXXXXXXX> and resolved @Name format.
    Used to add all meeting participants as Google Calendar attendees.
    """
    import re
    emails = []

    # Handle raw Slack user IDs: <@U0B8HNJKCJC>
    raw_ids = re.findall(r'<@(U[A-Z0-9]+)>', text)
    if raw_ids:
        results = await asyncio.gather(*[_get_user_email_by_id(uid, bot_token) for uid in raw_ids])
        emails.extend(e for e in results if e)

    # Handle resolved @Name mentions
    names = re.findall(r'@([A-Za-z0-9._\-]+)', text)
    if names:
        results = await asyncio.gather(*[_resolve_recipient_email(n, bot_token) for n in names])
        emails.extend(e for e in results if e)

    # Deduplicate
    return list(dict.fromkeys(emails))


def _format_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    hour = int(dt.strftime("%I"))
    ampm = dt.strftime("%p")
    minute = dt.strftime("%M")
    return dt.strftime(f"{dt.day} %b %Y") + f" at {hour}:{minute} {ampm}"


def _build_event_title(record: CommitmentRecord) -> str:
    task = record.task_summary.strip()
    if not task:
        return "Committed task"
    is_meeting = getattr(record, "is_meeting", False)
    recipient = (record.recipient_identity or "").strip()
    if is_meeting:
        lower = task.lower()
        if recipient and recipient.lower() not in lower:
            if any(w in lower for w in ("call", "sync", "meet", "schedule", "catch", "demo")):
                return task
            return f"{task} with {recipient}" if recipient else task
        return task
    if recipient and recipient.lower() not in task.lower():
        return f"{task} — for {recipient}"
    return task


def _build_event_description(record: CommitmentRecord) -> str:
    parts = []
    if record.recipient_identity:
        parts.append(f"For: {record.recipient_identity}")
    if record.deadline:
        parts.append(f"Deadline: {_format_dt(record.deadline)}")
    if record.raw_context_snippet:
        parts.append(f'\nWhat you committed to:\n"{record.raw_context_snippet}"')
    is_meeting = getattr(record, "is_meeting", False)
    if is_meeting:
        parts.append("\nThis calendar event was created automatically by Commitment Crawler.")
    else:
        parts.append(
            "\nThis focus block was created automatically by Commitment Crawler "
            "to make sure you have time to deliver.\n\n"
            "When you're done, mark it complete in Slack: /cc status"
        )
    return "\n".join(parts)


def _build_google_creds(tokens: dict) -> Credentials:
    expiry = None
    if tokens.get("token_expiry"):
        raw = tokens["token_expiry"]
        if isinstance(raw, str):
            try:
                expiry = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            except ValueError:
                pass
        elif isinstance(raw, datetime):
            expiry = raw
    # google-auth compares expiry with datetime.utcnow() (naive) — strip tzinfo
    if expiry is not None and expiry.tzinfo is not None:
        expiry = expiry.replace(tzinfo=None)

    return Credentials(
        token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        expiry=expiry,
    )


async def schedule_commitment_block(
    record_id: str,
    user_id: str,
    entity_id: str = "",   # kept for backward compat, ignored
    bot_token: str = "",
) -> Optional[str]:
    """
    Creates a Google Calendar event for the confirmed commitment.
    Uses the user's stored Google OAuth tokens — no third-party needed.
    """
    record = await get_commitment(record_id)
    if not record:
        logfire.error("schedule_commitment_block: record not found", record_id=record_id)
        return None

    if getattr(record, "calendar_event_id", None):
        print(f"[calendar] already blocked record={record_id} — skipping duplicate")
        return record.calendar_event_id

    tokens = await get_google_tokens(user_id)
    if not tokens:
        print(f"[calendar] no Google tokens for user={user_id} — calendar not connected")
        return None

    is_meeting  = getattr(record, "is_meeting", False)
    start_time  = _resolve_start_time(record)
    duration    = _estimate_duration_minutes(record.urgency_classification, is_meeting)
    end_time    = start_time + timedelta(minutes=duration)

    event_title       = _build_event_title(record)
    event_description = _build_event_description(record)

    user_tz, recipient_email = await asyncio.gather(
        _get_user_timezone(user_id, bot_token),
        _resolve_recipient_email(record.recipient_identity or "", bot_token),
    )

    # Convert UTC datetimes to the user's local timezone before sending to Google.
    # Google Calendar interprets the "dateTime" string in the accompanying "timeZone"
    # field — so we must pass the local time, not the UTC value.
    import pytz as _pytz
    try:
        _tz_obj = _pytz.timezone(user_tz)
    except Exception:
        _tz_obj = _pytz.utc

    def _dt_str(dt: datetime) -> str:
        local = dt.astimezone(_tz_obj).replace(tzinfo=None)
        return local.strftime("%Y-%m-%dT%H:%M:%S")

    event_body: dict = {
        "summary":     event_title,
        "description": event_description,
        "start":       {"dateTime": _dt_str(start_time), "timeZone": user_tz},
        "end":         {"dateTime": _dt_str(end_time),   "timeZone": user_tz},
    }

    # For meetings: add all @mentioned people as attendees.
    # Search both the raw snippet (may have <@UXXXXXX>) and the task summary.
    if is_meeting:
        search_text = (record.raw_context_snippet or "") + " " + (record.task_summary or "")
        attendee_emails = await _resolve_all_mention_emails(search_text, bot_token)
        if recipient_email and recipient_email not in attendee_emails:
            attendee_emails.append(recipient_email)
        if attendee_emails:
            event_body["attendees"] = [{"email": e} for e in attendee_emails]
            print(f"[calendar] meeting attendees: {attendee_emails}")
    elif recipient_email:
        event_body["attendees"] = [{"email": recipient_email}]
    if is_meeting:
        event_body["conferenceData"] = {
            "createRequest": {"requestId": str(uuid.uuid4())}
        }

    print(
        f"[calendar] creating block record={record_id} user={user_id} "
        f"title={event_title!r} start={start_time.isoformat()} tz={user_tz} "
        f"meeting={is_meeting} attendee={recipient_email or 'none'}"
    )

    creds = _build_google_creds(tokens)

    try:
        loop = asyncio.get_running_loop()

        def _create() -> dict:
            # Refresh access token if expired
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
            conference_version = 1 if is_meeting else 0
            service = build("calendar", "v3", credentials=creds, cache_discovery=False)
            return service.events().insert(
                calendarId="primary",
                body=event_body,
                conferenceDataVersion=conference_version,
                sendUpdates="all",   # always email ALL attendees the invite
            ).execute()

        with logfire.span("create_calendar_event", record_id=record_id, user=user_id):
            result = await asyncio.wait_for(
                loop.run_in_executor(None, _create),
                timeout=30.0,
            )

        event_id = result.get("id")
        if event_id:
            await update_commitment_status(record_id=record_id, calendar_event_id=event_id)
            # Persist refreshed access token if it changed
            if creds.token != tokens["access_token"]:
                await update_google_token_access(user_id, creds.token, creds.expiry)
            print(f"[calendar] event created event_id={event_id}")
            logfire.info("Calendar block created", event_id=event_id, record_id=record_id)
            return event_id

        print(f"[calendar] Google API returned no event id: {result}")
        return None

    except Exception as exc:
        print(f"[calendar] schedule_commitment_block FAILED: {type(exc).__name__}: {exc}")
        logfire.error("Calendar block failed", record_id=record_id, error=str(exc))
        return None


async def reschedule_to_tomorrow(
    record: CommitmentRecord,
    user_id: str,
    entity_id: str = "",
    bot_token: str = "",
) -> Optional[str]:
    """
    Pushes a commitment to the same time tomorrow in the user's local timezone.
    If the record has a deadline, reuses that time. Otherwise defaults to 9 AM local.
    """
    tokens = await get_google_tokens(user_id)
    if not tokens:
        return None

    import pytz as _pytz
    user_tz    = await _get_user_timezone(user_id, bot_token) if bot_token else "UTC"
    try:
        tz_obj = _pytz.timezone(user_tz)
    except Exception:
        tz_obj = _pytz.utc

    now_local = datetime.now(timezone.utc).astimezone(tz_obj)

    if record.deadline:
        # Same time as the original deadline, just one day later in local tz
        original_local = record.deadline.astimezone(tz_obj)
        start_local    = (now_local + timedelta(days=1)).replace(
            hour=original_local.hour,
            minute=original_local.minute,
            second=0, microsecond=0,
        )
    else:
        # No deadline — default to 9 AM local tomorrow
        start_local = (now_local + timedelta(days=1)).replace(
            hour=9, minute=0, second=0, microsecond=0,
        )

    start_time = start_local.astimezone(timezone.utc)
    duration   = _estimate_duration_minutes(record.urgency_classification)
    end_time   = start_time + timedelta(minutes=duration)

    event_title = _build_event_title(record)
    description = "Rescheduled to tomorrow.\n\n" + _build_event_description(record)

    def _dt_str(dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%S")

    import pytz as _pytz
    try:
        _tz_obj = _pytz.timezone(user_tz)
    except Exception:
        _tz_obj = _pytz.utc

    def _dt_str_local(dt: datetime) -> str:
        return dt.astimezone(_tz_obj).replace(tzinfo=None).strftime("%Y-%m-%dT%H:%M:%S")

    event_body = {
        "summary":     event_title,
        "description": description,
        "start":       {"dateTime": _dt_str_local(start_time), "timeZone": user_tz},
        "end":         {"dateTime": _dt_str_local(end_time),   "timeZone": user_tz},
    }

    creds = _build_google_creds(tokens)

    try:
        loop = asyncio.get_running_loop()

        def _create() -> dict:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
            service = build("calendar", "v3", credentials=creds, cache_discovery=False)
            return service.events().insert(
                calendarId="primary",
                body=event_body,
                sendUpdates="all",
            ).execute()

        result = await asyncio.wait_for(
            loop.run_in_executor(None, _create),
            timeout=30.0,
        )
        event_id = result.get("id")
        if event_id and record.id:
            new_deadline = start_time.replace(hour=9, minute=0, second=0, microsecond=0)
            await update_commitment_status(
                record_id=record.id,
                calendar_event_id=event_id,
                deadline=new_deadline,
            )
            if creds.token != tokens["access_token"]:
                await update_google_token_access(user_id, creds.token, creds.expiry)
        return event_id
    except Exception as exc:
        print(f"[calendar] reschedule_to_tomorrow failed: {exc}")
        logfire.error("Reschedule failed", record_id=record.id, error=str(exc))
        return None
