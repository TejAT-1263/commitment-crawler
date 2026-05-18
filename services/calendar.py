"""
services/calendar.py — Google Calendar integration via Composio.

Composio handles OAuth for us. The user connects their Google account once at
setup via: composio add google-calendar
After that, every call uses their stored entity credentials.

Free tier: 100 executions/month — plenty for an MVP.
"""
import asyncio
import logfire
from datetime import datetime, timedelta, timezone
from typing import Optional

try:
    from composio import Composio as _Composio
    _COMPOSIO_AVAILABLE = True
except ImportError:
    _COMPOSIO_AVAILABLE = False
    _Composio = None  # type: ignore[assignment,misc]

from config import settings
from db.client import update_commitment_status, get_commitment
from schemas.commitment import CommitmentRecord, UrgencyTier

GCAL_CREATE_EVENT = "GOOGLECALENDAR_CREATE_EVENT"


def _get_client():
    """Returns a Composio client using the project API key."""
    return _Composio(api_key=settings.composio_api_key)


def _estimate_duration_minutes(urgency: UrgencyTier) -> int:
    """
    Fallback duration when no explicit deadline-window is available.
    High urgency → shorter focused block; low urgency → bigger thinking block.
    """
    return {
        UrgencyTier.HIGH: 30,
        UrgencyTier.MEDIUM: 45,
        UrgencyTier.LOW: 60,
    }.get(urgency, 45)


def _resolve_start_time(record: CommitmentRecord) -> datetime:
    """
    Determine the calendar block start time.
    - Meetings: start AT the stated time (it IS the event).
    - Tasks/deliverables: block starts 1 hour before deadline to do the work.
    - If urgency is HIGH: block starts in 2 hours from now.
    - If urgency is MEDIUM: block starts tomorrow morning at 9 AM.
    - If urgency is LOW: block starts in 3 days at 9 AM.
    """
    now = datetime.now(timezone.utc)
    is_meeting = getattr(record, "is_meeting", False)

    if record.deadline:
        if is_meeting:
            # The calendar event IS the meeting — start at the stated time
            return record.deadline
        proposed = record.deadline - timedelta(hours=1)
        return proposed if proposed > now else now + timedelta(hours=1)

    if record.urgency_classification == UrgencyTier.HIGH:
        return now + timedelta(hours=2)

    # Tomorrow 9 AM (local — using UTC as fallback)
    tomorrow_9am = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)

    if record.urgency_classification == UrgencyTier.MEDIUM:
        return tomorrow_9am

    # Low urgency: 3 days from now at 9 AM
    return (now + timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)


async def _get_user_timezone(user_id: str, bot_token: str) -> str:
    """
    Fetch the user's IANA timezone from their Slack profile.
    Falls back to 'Asia/Kolkata' (IST) if lookup fails.
    Example return values: 'Asia/Kolkata', 'America/New_York', 'Europe/London'
    """
    if not bot_token:
        return "Asia/Kolkata"
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        tz = resp.get("user", {}).get("tz", "")
        if tz:
            print(f"[calendar] user {user_id} timezone: {tz}")
            return tz
    except Exception as exc:
        print(f"[calendar] timezone lookup failed for {user_id}: {exc}")
    return "UTC"


async def _resolve_recipient_email(
    recipient_identity: str,
    bot_token: str,
) -> Optional[str]:
    """
    Try to find the recipient's email by matching their name against Slack workspace members.
    Returns email string if found, None otherwise.
    """
    if not recipient_identity or not bot_token:
        return None
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_list()
        members = resp.get("members", [])
        name_lower = recipient_identity.lower().strip()
        for member in members:
            if member.get("deleted") or member.get("is_bot"):
                continue
            profile = member.get("profile", {})
            display = (profile.get("display_name") or "").lower()
            real    = (profile.get("real_name") or "").lower()
            first   = (profile.get("first_name") or "").lower()
            email   = profile.get("email", "")
            if email and (name_lower in display or name_lower in real or name_lower == first):
                print(f"[calendar] resolved recipient '{recipient_identity}' → {email}")
                return email
    except Exception as exc:
        print(f"[calendar] recipient email lookup failed: {exc}")
    return None


async def schedule_commitment_block(
    record_id: str,
    user_id: str,
    entity_id: str = "default",
    bot_token: str = "",
) -> Optional[str]:
    """
    Creates a Google Calendar event for the confirmed commitment.
    If the commitment is a meeting, adds a Google Meet link and invites the recipient.
    """
    record = await get_commitment(record_id)
    if not record:
        logfire.error("schedule_commitment_block: record not found", record_id=record_id)
        return None

    start_time = _resolve_start_time(record)
    duration = _estimate_duration_minutes(record.urgency_classification)
    end_time = start_time + timedelta(minutes=duration)

    is_meeting = getattr(record, "is_meeting", False)

    event_title = f"[CC] {record.task_summary}"
    event_description = (
        f"You committed to this in Slack:\n\"{record.raw_context_snippet}\"\n\n"
        f"This time was automatically blocked by Commitment Crawler so you don't forget."
    )

    # Resolve user timezone + recipient email in parallel
    user_tz, recipient_email = await asyncio.gather(
        _get_user_timezone(user_id, bot_token),
        _resolve_recipient_email(record.recipient_identity or "", bot_token),
    )

    # The deadline was parsed from user's words (e.g. "4:40pm") and stored with a UTC
    # tag, but the value itself represents their local time. Strip the timezone so
    # Composio interprets the raw time in the user's actual timezone.
    local_start = start_time.replace(tzinfo=None)

    # Build Composio arguments
    event_args: dict = {
        "summary": event_title,
        "description": event_description,
        "start_datetime": local_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "timezone": user_tz,
        "event_duration_hour": duration // 60,
        "event_duration_minutes": duration % 60,
        "create_meeting_room": is_meeting,
    }
    if recipient_email:
        event_args["attendees"] = [recipient_email]

    print(f"[calendar] creating block for record={record_id} user={user_id} entity={entity_id} "
          f"title={event_title!r} start={start_time} is_meeting={is_meeting} "
          f"attendee={recipient_email or 'none'}")
    try:
        client = _get_client()
        with logfire.span("create_calendar_event", record_id=record_id, user=user_id):
            result = client.tools.execute(
                GCAL_CREATE_EVENT,
                arguments=event_args,
                user_id=entity_id,
                dangerously_skip_version_check=True,
            )

        # Composio wraps: result["data"]["response_data"]["id"]
        outer = result if isinstance(result, dict) else (result.data if hasattr(result, "data") else {})
        response_data = outer.get("data", {}).get("response_data", {})
        event_id = response_data.get("id") or outer.get("data", {}).get("id")

        if event_id:
            await update_commitment_status(record_id=record_id, calendar_event_id=event_id)
            display_url = outer.get("data", {}).get("display_url", "")
            print(f"[calendar] ✅ Block created event_id={event_id} url={display_url}")
            logfire.info("Calendar block created", event_id=event_id, record_id=record_id)
        else:
            print(f"[calendar] ⚠️  Could not extract event_id — successful={outer.get('successful')} outer={outer!r}")
        return event_id

    except Exception as exc:  # noqa: BLE001
        print(f"[calendar] ❌ schedule_commitment_block FAILED: {type(exc).__name__}: {exc}")
        logfire.error("Calendar block failed", record_id=record_id, error=str(exc))
        return None


async def reschedule_to_tomorrow(
    record: CommitmentRecord,
    user_id: str,
    entity_id: str = "default",
) -> Optional[str]:
    """
    Pushes a delayed commitment to the next morning at 9 AM.
    Called when user taps "⏩ Push to tomorrow".
    """
    now = datetime.now(timezone.utc)
    start_time = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    duration = _estimate_duration_minutes(record.urgency_classification)
    end_time = start_time + timedelta(minutes=duration)

    try:
        client = _get_client()
        reschedule_duration = _estimate_duration_minutes(record.urgency_classification)
        result = client.tools.execute(
            GCAL_CREATE_EVENT,
            arguments={
                "summary": f"[CC ↩] {record.task_summary}",
                "description": f"You pushed this to tomorrow.\nOriginal message: \"{record.raw_context_snippet}\"",
                "start_datetime": start_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timezone": "UTC",
                "event_duration_hour": reschedule_duration // 60,
                "event_duration_minutes": reschedule_duration % 60,
                "create_meeting_room": False,
            },
            user_id=entity_id,
            dangerously_skip_version_check=True,
        )
        outer = result if isinstance(result, dict) else (result.data if hasattr(result, "data") else {})
        event_id = outer.get("data", {}).get("response_data", {}).get("id") or outer.get("data", {}).get("id")
        if event_id and record.id:
            await update_commitment_status(record_id=record.id, calendar_event_id=event_id)
        return event_id
    except Exception as exc:  # noqa: BLE001
        print(f"[calendar] reschedule_to_tomorrow failed: {exc}")
        logfire.error("Reschedule failed", record_id=record.id, error=str(exc))
        return None
